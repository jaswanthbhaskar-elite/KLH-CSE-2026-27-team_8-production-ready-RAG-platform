"""
Regression for finding F3 (live): "A student must satisfy the 80 percent ..." against "... 75 percent ...", both naming a student, a course and the
end-semester examination in their own sentence, was reported as "neither passage states who or which course".
"""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
from auth_helpers import make_account
from fake_embedder import BagOfWordsEmbedder
from investigations import analysis, classify, evidence, semantic
from investigations import attributes as attr
from investigations import runtime as inv_runtime
from retrieval import builder, runtime
from retrieval_helpers import seed_document
from test_investigations import Caller, Stub

S80 = "A student must satisfy the 80 percent minimum attendance requirement in a course to qualify for that course's end-semester examination."
S75 = "A student must satisfy the 75 percent minimum attendance requirement in a course to qualify for that course's end-semester examination."
T75 = "A student must satisfy the 75 percent minimum attendance requirement in a course to qualify for that course"          # cut off at a chunk boundary
QUESTION = "attendance requirement to qualify for the end-semester examination"


def claim(cid, doc, sentence, **extra):
    return {"claim_id": cid, "document_id": doc, "filename": f"{doc}.txt", "knowledge_scope": "course_materials", "chunk_id": cid, "claim": sentence, "quote": sentence,
            "attributes": attr.validate({"requirement": semantic.requirement_phrase(sentence)}, sentence, sentence), **extra}


# ------------------------------------------------------------------ extraction

def test_a_heading_before_a_one_letter_article_is_not_glued_to_the_claim():
    got = semantic.sentences("EXAMINATION ELIGIBILITY A student must satisfy the 80 percent minimum attendance requirement in a course.")
    assert got == ["A student must satisfy the 80 percent minimum attendance requirement in a course."]


def test_scope_is_read_from_the_claims_own_quote_word_for_word():
    a = attr.validate({}, S80, S80)
    assert (a["population"]["text"], a["subject"]["text"], a["context"]["text"]) == ("A student", "a course", "end-semester examination")
    assert all(a[f]["quote_check"] == "derived_from_quote" and a[f]["text"] in S80 for f in ("population", "subject", "context"))
    assert a["population"].get("generic") and a["subject"].get("generic") and not a["context"].get("generic")        # "a student" names no particular group; the examination is specific


def test_a_sentence_naming_no_scope_gets_none_and_a_named_group_is_specific():
    plain = attr.validate({}, "Attendance of 75 percent is needed.", "Attendance of 75 percent is needed.")
    assert plain["population"] is None and plain["subject"] is None and plain["context"] is None
    named = attr.validate({}, "Each undergraduate student needs 75 percent.", "Each undergraduate student needs 75 percent.")
    assert named["population"]["text"] == "Each undergraduate student" and not named["population"].get("generic")


def test_the_models_own_attributes_are_kept_and_never_overwritten_by_the_derived_ones():
    a = attr.validate({"population": "A student", "context": "end-semester examination"}, S80, S80)
    assert a["population"] == {"text": "A student", "quote_check": "exact_match"} and a["context"]["quote_check"] == "exact_match"
    assert a["subject"]["quote_check"] == "derived_from_quote"                                      # only the fields the model left empty are derived


def test_typographic_apostrophes_and_dashes_do_not_hide_a_quote():
    source = "to qualify for that course’s end‑semester examination."
    assert analysis.find_quote("that course's end-semester examination", source) == "that course’s end‑semester examination"
    start, end = evidence.locate("that course's end-semester examination", source)
    assert source[start:end] == "that course’s end‑semester examination"
    assert analysis.find_quote("that course's end-semester exams", source) is None            # still exact apart from punctuation


# ------------------------------------------------------------------ cut-off sentences

def test_a_sentence_cut_by_a_chunk_boundary_is_recognised_only_at_the_end_of_the_passage():
    chunk = f"Students must attend. {T75}"
    assert semantic.is_cut_off(T75, chunk)
    assert not semantic.is_cut_off(S75, f"Students must attend. {S75}")                            # ends with a full stop
    assert not semantic.is_cut_off(T75, f"{T75}. More text follows here.")                         # not the end of the passage


def extract_none(passages):
    return json.dumps({"claims": []})


def hit(text, chunk_id, doc="d1"):
    return SimpleNamespace(chunk_id=chunk_id, document_id=doc, filename=f"{doc}.txt", knowledge_scope="course_materials", page_number=None, score=0.9, text=text)


def test_a_fragment_at_the_end_of_a_chunk_never_becomes_a_claim_and_the_report_says_so(monkeypatch):
    monkeypatch.setenv("INVESTIGATION_SENTENCE_CLAIMS", "on")
    stub = Stub(extract=extract_none)
    claims, stats, gaps = analysis.extract_claims(QUESTION, [hit(f"Intro. {T75}", "k1"), hit(f"{S75} Next sentence follows here.", "k2", "d2")], stub)
    quotes = [c["quote"] for c in claims]
    assert T75 not in quotes and S75 in quotes                                                     # the whole sentence from the overlapping chunk is used
    assert any("end in the middle of a sentence" in g["text"] for g in gaps)
    assert stats["sentences_cut_off"] == ["k1"]


# ------------------------------------------------------------------ comparison

def test_f3_two_full_sentences_are_compared_on_the_exam_context_they_both_state():
    result = classify.classify_pair(claim("C15", "d1", S80), claim("C20", "d2", S75), model_kind="possible_contradiction")
    assert result["kind"] == "genuine_potential_contradiction" and result["confidence"]["level"] == "medium"
    assert result["relations"]["context"] == "same" and result["relations"]["requirement"] == "different"
    assert "neither passage" not in result["explanation"].lower()
    rows = {r["field"]: r for r in result["matrix"]["rows"]}
    assert rows["context"]["cells"][0]["text"] == rows["context"]["cells"][1]["text"] == "end-semester examination"
    assert rows["population"]["cells"][0]["text"] == "A student" and rows["population"]["cells"][0]["generic"]       # shown, and marked as general
    detail = {m["field"]: m["detail"] for m in result["missing_context"]}
    assert "general mention" in detail["population"] and "A student" in detail["population"]       # no longer "Not stated"
    assert "Not stated" not in detail["population"]
    assert "effective" in detail and "authority" in detail                                          # unknowns that are really unknown are still listed


def test_a_general_mention_alone_cannot_make_two_claims_the_same_group():
    a, b = attr.validate({}, S80, S80), attr.validate({}, S75, S75)
    assert attr.relation("population", a, b) == "unknown" and attr.relation("subject", a, b) == "unknown"
    assert attr.relation("context", a, b) == "same"


def test_a_truncated_claim_gets_an_accurate_reason_naming_each_side():
    result = classify.classify_pair(claim("C15", "d1", S80), claim("C20", "d2", T75), model_kind="possible_contradiction")
    assert result["kind"] == "insufficient_evidence"
    text = result["explanation"]
    assert "neither passage states" not in text and "C20 does not name a specific" in text and "general student or course" in text


def test_a_passage_that_states_nothing_still_gets_the_original_wording():
    bare = lambda cid, doc, n: claim(cid, doc, f"Attendance of at least {n} percent is needed for all of this.")
    assert "neither passage states who or which course" in classify.classify_pair(bare("C1", "d1", 80), bare("C2", "d2", 75), model_kind="possible_contradiction")["explanation"]


def test_equivalent_examination_wording_is_the_same_context_and_a_wider_one_is_not_a_different_one():
    a = {"context": {"text": "eligibility for the end semester examination", "quote_check": "exact_match"}}
    b = {"context": {"text": "end-semester examination", "quote_check": "exact_match"}}
    c = {"context": {"text": "mid-semester examination", "quote_check": "exact_match"}}
    wider = {"context": {"text": "supplementary end semester examination", "quote_check": "exact_match"}}
    assert attr.relation("context", a, b) == "same"                      # "eligibility for" only varies the phrasing: the same examination
    assert attr.relation("context", b, wider) == "unknown"               # a genuinely wider or narrower description cannot be called the same or different
    assert attr.relation("context", b, c) == "different"


def test_a_follow_up_can_still_supply_the_specific_group_when_only_a_general_one_was_stated():
    a = attr.validate({}, S80, S80)
    assert attr.field_missing(a, "population") and attr.has_text(a, "population")
    donor = {"claim_id": "C9", "text": "postgraduate scholars", "quote_check": "exact_match"}
    result = classify.classify_pair(claim("C15", "d1", S80), claim("C20", "d2", S75), model_kind="possible_contradiction", supplements={"C15": {"population": donor}})
    assert {m["field"] for m in result["missing_context"]} >= {"population"}                        # still missing for C20


# ------------------------------------------------------------------ end to end

@pytest.fixture
def client():
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


def test_the_live_80_vs_75_case_reaches_a_qualified_finding_not_insufficient_evidence(client, monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    seed_document("course_materials", "attendance-regulation-80.txt", text=f"EXAMINATION ELIGIBILITY {S80}", chunk_size=60, overlap=0)
    seed_document("academic_regulations", "attendance-policy-test.txt", text=f"Attendance policy. {S75}", chunk_size=60, overlap=0)
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)

    def compare(claims):
        ids = [c["claim_id"] for c in claims if "percent" in c["claim"]]
        return json.dumps({"findings": [{"kind": "possible_contradiction", "claims": ids[:2], "summary": "Different thresholds."}] if len(ids) >= 2 else [], "missing": []})
    stub = Stub(extract=extract_none, compare=compare)
    inv_runtime.set_override(stub)
    try:
        r = Caller(client, make_account("admin")).run(scopes=("course_materials", "academic_regulations"), question=QUESTION)
    finally:
        inv_runtime.set_override(None)
    assert r.status_code == 200, r.text
    report = r.json()["investigation"]["report"]
    findings = report["findings"]
    assert len(findings) == 1
    f = findings[0]
    assert f["kind"] == "genuine_potential_contradiction" and f["confidence"]["level"] == "medium" and "neither passage" not in f["explanation"].lower()
    quotes = {c["quote"] for c in report["claims"]}
    assert S80 in quotes and S75 in quotes                                                         # complete sentences, no heading glued on
    cells = {row["field"]: row["cells"] for row in f["matrix"]["rows"]}
    assert sorted(c["text"] for c in cells["requirement"]) == ["75 percent", "80 percent"] and all(c["text"] == "end-semester examination" for c in cells["context"])
    assert f["review_status"] == "needs_human_review"
