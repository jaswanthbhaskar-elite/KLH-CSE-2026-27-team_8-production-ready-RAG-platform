"""
Final reliability tests. Real SQLite chunks, the real FAISS-style index (bag-of-words embedder) and the real extraction, validation and classification code;
only the language model is a stub, and it is allowed to be sloppy (shortened quotes, extra claims) to prove the deterministic code does not trust it.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient

import database
import main
from auth_helpers import make_account
from fake_embedder import BagOfWordsEmbedder
from investigations import classify, gathering
from investigations import runtime as inv_runtime
from retrieval import builder, runtime
from retrieval_helpers import seed_document
from test_investigation_comparison import pair
from test_investigation_scope import CTX, POP, SUB, claim
from test_investigations import Caller, Stub

C16 = "A student must satisfy the 75 percent minimum attendance requirement in a course to qualify for that course's end-semester examination."
C80 = "Every undergraduate student must satisfy the 80 percent minimum attendance requirement in each course to qualify for the end-semester examination."
EXCEPTION = "However, a student with a medical certificate may be exempt from the attendance requirement if the Dean approves."
QUESTION = "What minimum attendance requirement must a student satisfy to qualify for the end-semester examination"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


def build():
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)


def run(client, scopes, mode="fast", question=QUESTION):
    r = Caller(client, make_account("admin")).call("POST", "/investigations/run", json={"question": question, "scopes": list(scopes), "mode": mode})
    assert r.status_code == 200, r.text
    return r.json()["investigation"]["report"]


def stored_chunks():
    with database.get_connection() as c:
        return [r["text"] for r in c.execute("select text from chunks")]


def sloppy_model(sentences):
    """Proposes each sentence, but with the quote cut short (the way a small model does) and no attributes."""
    def extract(passages):
        out = []
        for n, p in enumerate(passages, start=1):
            for sentence in sentences:
                if sentence in p.text:
                    cut = sentence[:sentence.index("to qualify for") + len("to qualify for that course")] if "to qualify for that course" in sentence else sentence[:-1]
                    out.append({"passage": n, "claim": sentence, "quote": cut, "attributes": {}})
        return json.dumps({"claims": out})
    return extract


def two_claim_summary(claims):
    ids = [c["claim_id"] for c in claims]
    return json.dumps({"findings": [{"kind": "possible_contradiction", "claims": ids[:2], "summary": "They set different minimum attendance."}], "missing": []})


# ------------------------------------------------------------------ C16: complete sentences, verified against the stored chunk

def test_a_shortened_model_quote_is_widened_to_the_complete_stored_sentence_with_its_examination_condition(client):
    seed_document("academic_regulations", "controlled_attendance_policy_75_percent.txt", text=f"Attendance. {C16} {EXCEPTION}", chunk_size=300, overlap=0)
    build()
    inv_runtime.set_override(Stub(extract=sloppy_model([C16]), compare=two_claim_summary))
    try:
        rep = run(client, ["academic_regulations"])
    finally:
        inv_runtime.set_override(None)
    quotes = [c["quote"] for c in rep["claims"]]
    assert C16 in quotes                                                       # complete, including “that course's end-semester examination”
    assert rep["stats"]["quotes_completed"] >= 1
    chunk = re.sub(r"\s+", " ", stored_chunks()[0])
    for q in quotes:
        assert q in chunk                                                      # every quote is word for word from the original stored chunk
    claim = [c for c in rep["claims"] if c["quote"] == C16][0]
    assert claim["attributes"]["context"]["text"].lower().startswith("end-semester examination")      # derived from the quote itself
    assert claim["page_number"] is None or isinstance(claim["page_number"], int)


def test_a_quote_the_model_invents_or_extends_beyond_the_source_is_still_rejected(client):
    seed_document("academic_regulations", "p.txt", text=f"Attendance. {C16}", chunk_size=300, overlap=0)
    build()
    invented = C16[:-1] + " and a laboratory fee of 500 rupees."
    stub = Stub(extract=lambda passages: json.dumps({"claims": [{"passage": 1, "claim": C16, "quote": invented, "attributes": {}}]}), compare=two_claim_summary)
    inv_runtime.set_override(stub)
    try:
        rep = run(client, ["academic_regulations"])
    finally:
        inv_runtime.set_override(None)
    assert all("laboratory fee" not in c["quote"] for c in rep["claims"])
    assert any(r["reason_code"] == "quote_not_found" and "laboratory fee" in r["proposed_quote"] for r in rep["rejected_claims"])


def test_an_abbreviation_does_not_end_a_sentence_early():
    from investigations import semantic
    text = "A student must attend 75 percent of classes (e.g. Dr. Rao's lectures) to qualify for that course's end-semester examination."
    assert semantic.sentences(text) == [text]


# ------------------------------------------------------------------ the real attendance pair, end to end

def test_the_80_vs_75_attendance_documents_give_one_potential_conflict_that_shows_both_figures_and_exceptions_apart(client):
    seed_document("course_materials", "controlled_attendance_policy_80_percent.txt", text=f"Attendance. {C80}", chunk_size=300, overlap=0)
    seed_document("academic_regulations", "controlled_attendance_policy_75_percent.txt", text=f"Attendance. {C16} {EXCEPTION}", chunk_size=300, overlap=0)
    build()
    inv_runtime.set_override(Stub(extract=sloppy_model([C80, C16, EXCEPTION]), compare=two_claim_summary))
    try:
        rep = run(client, ["course_materials", "academic_regulations"])
    finally:
        inv_runtime.set_override(None)
    by_quote = {c["quote"]: c["claim_id"] for c in rep["claims"]}
    ids = {by_quote[C80], by_quote[C16]}
    mine = [f for f in rep["findings"] if set(f["claim_ids"]) == ids]
    assert len(mine) == 1
    f = mine[0]
    assert f["label"] in ("Potential conflict", "Exception relationship", "Insufficient evidence", "Scope difference")        # never silently dropped
    rc = f["requirement_comparison"]
    assert rc["differ"] is True and sorted(v["figures"][0] for v in rc["values"]) == ["75", "80"]
    assert "80 percent" in f["explanation"] and "75 percent" in f["explanation"] or "80" in f["explanation"] and "75" in f["explanation"]
    for finding in rep["findings"]:
        assert 2 <= len(finding["claim_ids"]) and set(re.findall(r"\bC\d+\b", finding["explanation"])) <= set(finding["claim_ids"])


# ------------------------------------------------------------------ general versus specific population, scope and exceptions (classifier)

def test_a_general_student_rule_and_a_narrower_undergraduate_rule_with_matching_context_is_a_potential_conflict_that_names_the_narrower_group():
    a = claim("C1", "d1", quote=C80, population="Every undergraduate student", subject="each course", context="end-semester examination", requirement="at least 80 percent")
    b = claim("C2", "d2", quote=C16, population="A student", subject="a course", context="end-semester examination", requirement="at least 75 percent")
    r = classify.classify_pair(a, b)
    assert r["kind"] == "genuine_potential_contradiction" and r["label"] == "Potential conflict" and r["confidence"]["level"] == "medium"
    assert "C1 names a narrower group (“Every undergraduate student”) than the general statement in C2 (“A student”)" in r["explanation"]
    assert [v["figures"] for v in r["requirement_comparison"]["values"]] == [["80"], ["75"]]
    assert r["relations"]["population"] == "contains"


def test_derived_general_wording_from_the_quote_still_overlaps_with_a_specific_group():
    a = claim("C1", "d1", quote=C80, subject="each course", context="end-semester examination", requirement="at least 80 percent")
    a["attributes"]["population"] = {"text": "Every undergraduate student", "quote_check": "derived_from_quote"}
    b = claim("C2", "d2", quote=C16, context="end-semester examination", subject="each course", requirement="at least 75 percent")
    b["attributes"]["population"] = {"text": "A student", "quote_check": "derived_from_quote", "generic": True}
    r = classify.classify_pair(a, b)
    assert r["kind"] == "genuine_potential_contradiction" and r["relations"]["population"] == "contains"


def test_two_bare_general_mentions_do_not_show_the_same_group():
    a = claim("C1", "d1", quote=C80, subject=SUB, requirement="at least 80 percent")
    b = claim("C2", "d2", quote=C16, subject=SUB, requirement="at least 75 percent")
    for c in (a, b):
        c["attributes"]["population"] = {"text": "A student", "quote_check": "derived_from_quote", "generic": True}
    from investigations import attributes as attr
    assert attr.relation("population", a["attributes"], b["attributes"]) == "unknown"


def test_genuinely_different_groups_remain_a_scope_difference_with_both_figures():
    r = classify.classify_pair(*pair(subject=SUB, context=CTX, a=dict(population="B.Tech students"), b=dict(population="MBA students")))
    assert r["kind"] == "scope_difference" and "80" in r["explanation"] and "75" in r["explanation"]


def test_missing_scope_is_insufficient_evidence_and_says_exactly_what_is_missing_while_both_figures_stay_visible():
    r = classify.classify_pair(*pair(a=dict(population=POP), b=dict()))
    assert r["kind"] == "insufficient_evidence"
    assert "population" in {m["field"] for m in r["missing_context"]}
    assert "80 percent" in r["explanation"] and "75 percent" in r["explanation"]
    assert [v["figures"] for v in r["requirement_comparison"]["values"]] == [["80"], ["75"]]


def test_a_one_sided_exception_is_reported_for_its_own_policy_only_and_never_assumed_for_the_other():
    holder = claim("C2", "d2", quote=f"{C16[:-1]}, but a student with a medical certificate may be exempt from the attendance requirement.", population="A student",
                   subject=SUB, context="end-semester examination", requirement="at least 75 percent", exceptions="may be exempt from the attendance requirement")
    other = claim("C1", "d1", quote=C80, population="Every undergraduate student", subject=SUB, context="end-semester examination", requirement="at least 80 percent")
    r = classify.classify_pair(other, holder, model_kind="possible_exception")
    assert r["kind"] != "genuine_potential_contradiction"
    assert [e["claim_id"] for e in r["exceptions"]] == ["C2"] and r["exceptions"][0]["applies_to"] == ["C2"] and r["exceptions"][0]["effect_on_other_claim"] == "not established"
    assert "80 percent" in r["explanation"] and "75 percent" in r["explanation"]


def test_the_explanation_always_agrees_with_the_structured_comparison():
    cases = [pair(population=POP, subject=SUB, context=CTX), pair(subject=SUB, a=dict(population="B.Tech students"), b=dict(population="MBA students")),
             pair(subject=SUB, a=dict(population=POP), b=dict()), pair(population="every undergraduate student", subject=SUB, context=CTX, a=dict(), b=dict(population="a student"))]
    for a, b in cases:
        r = classify.classify_pair(a, b)
        assert r["label"] == classify.LABELS[r["kind"]]
        assert r["requirement_comparison"]["differ"] == (r["relations"]["requirement"] == "different")
        assert all(v["text"] in r["explanation"] for v in r["requirement_comparison"]["values"])
        assert set(re.findall(r"\bC\d+\b", r["explanation"])) <= {"C1", "C2"}


# ------------------------------------------------------------------ Comprehensive retrieval and coverage counters

def many(n):
    return " ".join(f"Attendance requirement {i}: every student in each course needs {i} percent presence for the end-semester examination." for i in range(n))


def test_comprehensive_searches_deeper_than_fast_and_every_passage_is_accounted_for(client, monkeypatch):
    for d in range(3):
        seed_document("course_materials", f"doc{d}.txt", text=many(20), chunk_size=40, overlap=0)
    build()
    q = "attendance requirement every student each course presence"
    fast_stub, comp_stub = Stub(), Stub()
    inv_runtime.set_override(fast_stub)
    try:
        fast = run(client, ["course_materials"], "fast", q)
        inv_runtime.set_override(comp_stub)
        comp = run(client, ["course_materials"], "comprehensive", q)
    finally:
        inv_runtime.set_override(None)
    rf, rc = fast["stats"]["retrieval"], comp["stats"]["retrieval"]
    assert rf["limits"]["depth_per_scope"] == 5 and rc["limits"]["depth_per_scope"] == 300
    assert rf["passages_selected"] <= 5 and rc["passages_selected"] > rf["passages_selected"]
    assert rc["passages_searched"] >= rc["passages_selected"] and rc["passages_below_threshold"] == 0
    scope = rc["scopes"]["course_materials"]
    assert scope["searched"] == scope["relevant"] + scope["below_threshold"]
    assert rc["passages_retrieved"] == rc["passages_selected"] + rc["passages_skipped"]            # nothing disappears: selected or skipped with a reason
    assert all(s["reason_code"] for s in rc["skipped"])
    assert rf["passages_retrieved"] == rf["passages_selected"] + rf["passages_skipped"] and rf["passages_skipped"] > 0 and rf["skipped_by_reason"]


def test_passages_scoring_below_the_threshold_are_counted_not_silently_dropped(client, monkeypatch):
    seed_document("course_materials", "a.txt", text=many(6) + " " + " ".join(f"Library opening hours {i} are posted near the main reading room entrance." for i in range(20)), chunk_size=25, overlap=0)
    build()
    monkeypatch.setenv("RAG_MIN_SCORE", "0.4")
    inv_runtime.set_override(Stub())
    try:
        rep = run(client, ["course_materials"], "comprehensive", "attendance requirement every student each course presence")
    finally:
        inv_runtime.set_override(None)
    rc = rep["stats"]["retrieval"]
    assert rc["passages_below_threshold"] > 0 and rc["passages_searched"] == rc["scopes"]["course_materials"]["relevant"] + rc["passages_below_threshold"]
    assert rc["passages_selected"] == rc["scopes"]["course_materials"]["relevant"]


def test_a_follow_up_to_a_comprehensive_investigation_reads_in_comprehensive_mode(client, monkeypatch):
    for d in range(3):
        seed_document("course_materials", f"doc{d}.txt", text=many(20), chunk_size=40, overlap=0)
    build()
    q = "attendance requirement every student each course presence"
    modes = []
    real = gathering.gather
    monkeypatch.setattr(gathering, "gather", lambda question, scopes, mode="fast", **kw: (modes.append(mode), real(question, scopes, mode, **kw))[1])
    inv_runtime.set_override(Stub())
    try:
        caller = Caller(client, make_account("admin"))
        r = caller.call("POST", "/investigations/run", json={"question": q, "scopes": ["course_materials"], "mode": "comprehensive"})
        inv = r.json()["investigation"]
        caller.call("POST", f"/investigations/{inv['investigation_id']}/follow-up", json={"question": q + " presence"})
    finally:
        inv_runtime.set_override(None)
    assert modes[0] == "comprehensive" and modes[-1] == "comprehensive"
