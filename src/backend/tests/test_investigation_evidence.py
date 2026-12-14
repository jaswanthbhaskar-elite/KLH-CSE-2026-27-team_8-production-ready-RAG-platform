"""
Phase 1 - evidence preparation: sentence-aware splitting of long passages, provenance, quotation validation against the ORIGINAL chunk,
token-budget batching, and explicit reporting of what could not be analysed.
"""

import json
from types import SimpleNamespace

import pytest

from investigations import analysis, evidence
from investigations import runtime as inv_runtime
from llm.tokens import estimate_tokens
from test_investigations import Stub

RULE = "Every student must maintain at least 75 percent attendance in each course."
EXCEPTION = "However, students with an approved medical certificate may be exempted from this requirement."
FILLER = [f"Notice {i} states that the hostel office number {i} stays open for visitors on weekday afternoons only." for i in range(1, 31)]
QUESTION = "What is the minimum attendance requirement for students"


def long_text():
    """A long passage: filler, then the rule and its exception, then more filler."""
    return " ".join(FILLER[:15] + [RULE, EXCEPTION] + FILLER[15:])


def hit(text, chunk_id="c1", document_id="d1", page=None, filename="policy.txt", scope="course_materials"):
    return SimpleNamespace(chunk_id=chunk_id, document_id=document_id, filename=filename, knowledge_scope=scope, page_number=page, score=0.9, text=text)


def count(text):
    return estimate_tokens(text)


# ------------------------------------------------------------------ splitting

def test_a_chunk_that_fits_is_not_cut():
    units = evidence.split_passage(hit(RULE), 500)
    assert len(units) == 1 and units[0].text == RULE and not units[0].split and units[0].complete and (units[0].start, units[0].end) == (0, len(RULE))


def test_a_long_text_passage_is_split_into_units_that_are_exact_slices_of_the_original():
    text = long_text()
    units = evidence.split_passage(hit(text), 120)
    assert len(units) > 3
    for u in units:
        assert u.text == text[u.start:u.end] and u.source_text == text and u.split and not u.complete
        assert count(u.text) <= 120
    assert units[0].start == 0 and units[-1].end == len(text)                       # nothing is dropped at either end
    covered = set()
    for u in units:
        covered.update(range(u.start, u.end))
    assert covered == set(range(len(text)))                                          # every character belongs to at least one unit
    assert [u.unit_index for u in units] == list(range(1, len(units) + 1)) and {u.unit_count for u in units} == {len(units)}


def test_units_break_at_sentence_boundaries():
    text = long_text()
    for u in evidence.split_passage(hit(text), 120):
        assert text[u.start].isupper() or text[u.start].isdigit()                    # a unit starts at the start of a sentence
        assert text[u.end - 1] in ".!?"                                              # and ends at the end of one


def test_the_exception_stays_with_the_rule_it_qualifies():
    units = evidence.split_passage(hit(long_text()), 120)
    holders = [u for u in units if RULE in u.text]
    assert holders and any(EXCEPTION in u.text for u in holders)                     # "However, ..." is never separated from its rule


def test_neighbouring_units_overlap_so_context_is_not_lost():
    units = evidence.split_passage(hit(long_text()), 120)
    later = units[1:]
    assert later and all(u.context_chars > 0 for u in later)
    for a, b in zip(units, units[1:]):
        assert b.start < a.end                                                       # the next unit repeats the end of the previous one
        assert b.context_chars == a.end - b.start


def test_page_and_source_metadata_are_kept_on_every_unit_of_a_multi_page_document():
    chunks = [hit(long_text(), chunk_id=f"p{n}", page=n, filename="regs.pdf") for n in (3, 4, 5)]
    units, failures = evidence.prepare(chunks, 120)
    assert not failures
    for n in (3, 4, 5):
        mine = [u for u in units if u.chunk_id == f"p{n}"]
        assert len(mine) > 3 and {u.page_number for u in mine} == {n}
        assert {(u.document_id, u.filename, u.knowledge_scope) for u in mine} == {("d1", "regs.pdf", "course_materials")}


def test_a_sentence_longer_than_the_limit_is_cut_but_still_covers_the_whole_text():
    text = "word " * 400
    units = evidence.split_passage(hit(text.strip()), 100)
    assert len(units) > 3 and all(count(u.text) <= 100 for u in units) and units[0].start == 0 and units[-1].end == len(text.strip())


# ------------------------------------------------------------------ quotation location

def test_locate_gives_offsets_in_the_original_text():
    text = long_text()
    start, end = evidence.locate(RULE.lower(), text)
    assert text[start:end] == RULE
    assert evidence.locate("this sentence is not there", text) is None


# ------------------------------------------------------------------ preparation failures

class Record(SimpleNamespace):
    pass


def test_a_chunk_missing_from_the_database_is_recorded_not_skipped_silently():
    h = hit(RULE)
    units, failures = evidence.prepare([h], 500, sources={})
    assert units == [] and [f.reason_code for f in failures] == ["source_missing"] and failures[0].chunk_id == "c1"


def test_a_chunk_changed_since_retrieval_is_recorded():
    h = hit(RULE)
    units, failures = evidence.prepare([h], 500, sources={"c1": Record(text=RULE + " Edited.", document_id="d1")})
    assert units == [] and [f.reason_code for f in failures] == ["source_changed"]


def test_units_are_cut_from_the_database_copy_and_marked_verified():
    h = hit(long_text())
    units, failures = evidence.prepare([h], 120, sources={"c1": Record(text=h.text, document_id="d1")})
    assert not failures and all(u.source_verified for u in units)


def test_a_context_window_too_small_for_any_text_is_a_recorded_failure():
    units, failures = evidence.prepare([hit(long_text())], 10)
    assert units == [] and failures[0].reason_code == "context_too_small" and failures[0].reason


# ------------------------------------------------------------------ batching

def unit(n, tokens):
    return SimpleNamespace(chunk_id=f"c{n}", tokens=tokens)


def fits_in(limit):
    return lambda us: sum(u.tokens for u in us) <= limit


def test_batches_are_made_by_token_budget_not_by_a_fixed_count():
    small = [unit(n, 50) for n in range(10)]
    big = [unit(n, 400) for n in range(10)]
    a, _ = evidence.plan_batches(small, fits_in(1000), max_units=50, output_tokens_per_unit=10, output_budget=10_000)
    b, _ = evidence.plan_batches(big, fits_in(1000), max_units=50, output_tokens_per_unit=10, output_budget=10_000)
    assert [len(x) for x in a] == [10] and [len(x) for x in b] == [2] * 5
    assert all(fits_in(1000)(batch) for batch in a + b)


def test_the_reply_budget_also_limits_a_batch():
    batches, _ = evidence.plan_batches([unit(n, 10) for n in range(9)], fits_in(10_000), max_units=50, output_tokens_per_unit=200, output_budget=600)
    assert [len(x) for x in batches] == [3, 3, 3]


def test_a_unit_that_cannot_fit_alone_is_returned_not_dropped():
    units = [unit(1, 50), unit(2, 5000), unit(3, 50)]
    batches, rejected = evidence.plan_batches(units, fits_in(1000), max_units=8, output_tokens_per_unit=10, output_budget=1000)
    assert [u.chunk_id for u in rejected] == ["c2"] and [u.chunk_id for b in batches for u in b] == ["c1", "c3"]


# ------------------------------------------------------------------ extraction over units

def propose(quote, claim="Students must maintain at least 75 percent attendance in each course.", passage=None):
    def fn(passages):
        out = []
        for n, p in enumerate(passages, start=1):
            if quote in p.text and (passage is None or n == passage):
                out.append({"passage": n, "claim": claim, "quote": quote, "attributes": {"requirement": "at least 75 percent attendance"}})
        return json.dumps({"claims": out})
    return fn


def run_extract(stub, text, monkeypatch, unit_tokens=120, **kw):
    monkeypatch.setenv("INVESTIGATION_UNIT_TOKENS", str(unit_tokens))
    monkeypatch.setenv("INVESTIGATION_SENTENCE_CLAIMS", "off")
    return analysis.extract_claims(QUESTION, [hit(text, **kw.pop("hit", {}))], stub, **kw)


def test_a_quote_in_a_later_part_of_a_long_passage_is_accepted_and_located_in_the_original(monkeypatch):
    stub = Stub(extract=propose(RULE))
    text = long_text()
    claims, stats, gaps = run_extract(stub, text, monkeypatch)
    assert len(claims) == 1 and stats["passages_split"] == 1 and stats["evidence_units"] > 3
    c = claims[0]
    span = c["source_span"]
    assert text[span["start"]:span["end"]] == RULE                                    # offsets point into the ORIGINAL chunk text, not into the split part
    assert c["evidence_unit"]["of"] == stats["evidence_units"] and c["evidence_unit"]["index"] > 1
    assert c["page_number"] is None and c["document_id"] == "d1" and c["chunk_id"] == "c1"


def test_the_model_only_ever_sees_parts_marked_as_partial(monkeypatch):
    stub = Stub(extract=propose(RULE))
    run_extract(stub, long_text(), monkeypatch)
    seen = [p for call in stub.extract_calls for p in call]
    assert seen and all(not p.complete for p in seen) and all(count(p.text) <= 120 for p in seen)


def test_a_quote_that_is_not_in_the_original_text_is_rejected_even_if_it_is_in_the_unit_prompt(monkeypatch):
    forged = "Every student must maintain at least 90 percent attendance in each course."
    stub = Stub(extract=lambda passages: json.dumps({"claims": [{"passage": 1, "claim": "Students need 90 percent attendance.", "quote": forged, "attributes": {}}]}))
    claims, stats, _ = run_extract(stub, long_text(), monkeypatch)
    assert claims == [] and stats["claims_rejected"] >= 1
    assert any(r.get("proposed_quote") == forged for r in stats["rejected_claims"])


def test_a_quote_stitched_across_two_separate_places_is_rejected(monkeypatch):
    stitched = FILLER[0] + " " + RULE                                                 # the two sentences are not adjacent in the source
    stub = Stub(extract=lambda passages: json.dumps({"claims": [{"passage": 1, "claim": "Students must maintain 75 percent attendance.", "quote": stitched, "attributes": {}}]}))
    claims, stats, _ = run_extract(stub, long_text(), monkeypatch)
    assert claims == [] and stats["claims_rejected"] >= 1


def test_a_chunk_changed_in_the_database_is_reported_and_not_analysed(monkeypatch):
    stub = Stub(extract=propose(RULE))
    h = hit(long_text())
    monkeypatch.setenv("INVESTIGATION_UNIT_TOKENS", "120")
    monkeypatch.setattr(analysis.retrieval_repository, "fetch_chunks", lambda ids: {})
    claims, stats, gaps = analysis.extract_claims(QUESTION, [h], stub, verify_sources=True)
    assert claims == [] and stats["passage_status"]["c1"] == "not_analysed_source_unavailable"
    assert stats["evidence_failures"][0]["reason_code"] == "source_missing" and any("no longer exists" in g["text"] for g in gaps)


def test_a_context_window_too_small_for_the_passage_is_reported_explicitly(monkeypatch):
    stub = Stub(extract=propose(RULE))
    monkeypatch.setenv("OLLAMA_NUM_CTX", "512")
    claims, stats, gaps = analysis.extract_claims(QUESTION, [hit(long_text())], stub)
    assert claims == [] and stats["passage_status"]["c1"] == "not_analysed_too_long"
    assert stats["evidence_failures"] and stats["evidence_failures"][0]["chunk_id"] == "c1" and gaps and not stub.extract_calls


def test_every_unit_is_read_so_a_rule_near_the_end_of_a_long_passage_is_found(monkeypatch):
    late = " ".join(FILLER + [RULE, EXCEPTION])
    stub = Stub(extract=propose(RULE))
    claims, stats, _ = run_extract(stub, late, monkeypatch)
    assert len(claims) == 1 and stats["passage_status"]["c1"] == "claims_confirmed"
    assert stats["passage_units"]["c1"]                                              # per-part statuses are recorded


def test_a_passage_where_only_some_parts_could_be_read_is_not_reported_as_fully_analysed():
    units = [SimpleNamespace(chunk_id="c1", unit_index=n, unit_count=2, split=True, start=n, end=n + 1) for n in (1, 2)]
    status, per_unit = analysis._chunk_status(units, {("c1", 1): "claims_confirmed", ("c1", 2): "not_analysed_model_failed"})
    assert status["c1"] == "partly_analysed" and [u["status"] for u in per_unit["c1"]] == ["claims_confirmed", "not_analysed_model_failed"]
    assert analysis._chunk_status(units, {("c1", 1): "no_claims_confirmed", ("c1", 2): "no_claims_confirmed"})[0]["c1"] == "no_claims_confirmed"
