"""
Comparison reliability: a numerical difference is kept apart from a conflict, scope decides the classification, exceptions are evaluated on their
own, equivalent wording matches without inventing context, and every finding mentions only its own two claims.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient

import main
from auth_helpers import make_account
from fake_embedder import BagOfWordsEmbedder
from investigations import analysis, classify
from investigations import attributes as attr
from investigations import runtime as inv_runtime
from retrieval import builder, runtime
from retrieval_helpers import seed_document
from test_investigation_scope import CTX, POP, SUB, claim
from test_investigations import Caller, Stub

Q80 = "Students need at least 80 percent attendance."
Q75 = "Students need at least 75 percent attendance."


def pair(**fields):
    """Two claims, 80 vs 75 percent, whose other attributes are given per side as dict(a=..., b=...) or for both."""
    a_fields, b_fields = fields.get("a", {}), fields.get("b", {})
    both = {k: v for k, v in fields.items() if k not in ("a", "b")}
    a = claim("C1", "d1", quote=Q80, requirement="at least 80 percent", **{**both, **a_fields})
    b = claim("C2", "d2", quote=Q75, requirement="at least 75 percent", **{**both, **b_fields})
    return a, b


def figures_visible(result):
    text = result["explanation"]
    rc = result["requirement_comparison"]
    assert rc["differ"] is True and rc["relation"] == "different"
    assert [v["text"] for v in rc["values"]] == ["at least 80 percent", "at least 75 percent"]
    assert [v["figures"] for v in rc["values"]] == [["80"], ["75"]]
    assert "80 percent" in text and "75 percent" in text
    row = [r for r in result["matrix"]["rows"] if r["field"] == "requirement"][0]
    assert row["relation"] == "different" and [c["text"] for c in row["cells"]] == ["at least 80 percent", "at least 75 percent"]


# ------------------------------------------------------------------ the three classes

def test_80_vs_75_with_matching_scope_is_a_potential_conflict():
    r = classify.classify_pair(*pair(population=POP, subject=SUB, context=CTX), model_kind="possible_contradiction")
    assert r["kind"] == "genuine_potential_contradiction" and r["label"] == "Potential conflict"
    assert r["confidence"]["level"] == "medium"                       # no matching effective dates: conservative
    assert "appear to govern the same context" in r["explanation"]
    figures_visible(r)


def test_different_populations_are_a_scope_difference_and_the_figures_stay_visible():
    r = classify.classify_pair(*pair(subject=SUB, a=dict(population="undergraduate students"), b=dict(population="MBA candidates")), model_kind="possible_contradiction")
    assert r["kind"] == "scope_difference" and r["label"] == "Scope difference"
    figures_visible(r)
    assert "may not govern the same group" in r["explanation"]


def test_a_missing_population_is_insufficient_evidence_but_the_difference_in_figures_is_shown():
    for a_fields, b_fields in ((dict(), dict()), (dict(population=POP), dict()), (dict(), dict(population=POP))):
        r = classify.classify_pair(*pair(subject=SUB, context=CTX, a=a_fields, b=b_fields), model_kind="possible_contradiction")
        assert r["kind"] == "insufficient_evidence" and r["confidence"]["level"] == "low", (a_fields, b_fields)
        assert "who the requirement applies to is not stated" in r["explanation"]
        figures_visible(r)
        assert "population" in {m["field"] for m in r["missing_context"]}
        assert "Different figures alone do not show a conflict." in r["confidence"]["basis"]


def test_a_population_found_only_in_another_passage_cannot_create_a_conflict():
    a, b = pair(subject=SUB, context=CTX, a=dict(population=POP), b=dict())
    donors = {"C2": {"population": {"text": POP, "claim_id": "C9"}}}
    r = classify.classify_pair(a, b, supplements=donors)
    assert r["kind"] == "insufficient_evidence"
    figures_visible(r)


def test_a_general_mention_of_students_in_both_counts_as_stating_who_it_is_for():
    a, b = pair(subject=SUB, context=CTX, population="students")
    assert classify.classify_pair(a, b)["kind"] == "genuine_potential_contradiction"


# ------------------------------------------------------------------ exceptions are evaluated on their own

EXC = "exempt from the attendance requirement if they submit a medical certificate"


def test_75_percent_with_an_exception_keeps_the_normal_threshold_and_the_exception_separate():
    holder = claim("C1", "d1", quote=f"Students need at least 75 percent attendance, but may be {EXC}.", requirement="at least 75 percent", exceptions=EXC, population="students", subject=SUB)
    other = claim("C2", "d2", quote=Q80, requirement="at least 80 percent", population="students", subject=SUB)
    r = classify.classify_pair(holder, other, model_kind="possible_exception")
    assert r["kind"] != "genuine_potential_contradiction"             # a one-sided exception is never turned into a conflict
    rc = r["requirement_comparison"]
    assert [v["text"] for v in rc["values"]] == ["at least 75 percent", "at least 80 percent"] and rc["relation"] == "different"      # the normal thresholds are compared on their own
    (exc,) = r["exceptions"]
    assert exc["claim_id"] == "C1" and exc["text"] == EXC and exc["applies_to"] == ["C1"] and exc["in_own_quote"] and exc["effect_on_other_claim"] == "not established"
    assert "It is not shown to apply to the rule C2 states" in r["explanation"]
    cells = [x for x in r["matrix"]["rows"] if x["field"] == "exceptions"][0]["cells"]
    assert cells[0]["text"] == EXC and cells[1] is None                # shown against the claim that states it, and nowhere else


def test_an_exception_unrelated_to_the_rule_is_reported_apart_and_does_not_decide_the_finding():
    fee = "exempt from the laboratory fee if they submit a medical certificate"
    holder = claim("C1", "d1", quote=f"Students {fee}. Hostel residents need at least 75 percent attendance.", requirement="at least 75 percent", exceptions=fee, population="students", subject=SUB)
    other = claim("C2", "d2", quote=Q80, requirement="at least 80 percent", population="students", subject=SUB)
    r = classify.classify_pair(holder, other)
    assert r["kind"] == "insufficient_evidence" and "nothing shows that it applies to the other rule" in r["explanation"]
    assert r["exceptions"][0]["tied_to_requirement"] is False and r["exceptions"][0]["applies_to"] == ["C1"]
    assert "75 percent" in r["explanation"] and "80 percent" in r["explanation"]           # the numbers are still shown


def test_no_exception_means_an_empty_exceptions_list():
    assert classify.classify_pair(*pair(population=POP, subject=SUB, context=CTX))["exceptions"] == []


# ------------------------------------------------------------------ equivalent wording, without invention

@pytest.mark.parametrize("field,a,b,expected", [
    ("population", "students", "all students", "same"), ("population", "every student", "students", "same"), ("population", "a student", "each student", "same"),
    ("subject", "each course", "every course", "same"), ("subject", "a course", "all courses", "same"),
    ("context", "end semester exams", "end-semester examination", "same"), ("context", "eligibility for the end semester examination", "end-semester examination", "same"),
    ("population", "students", "postgraduate students", "contains"), ("population", "Every undergraduate student", "A student", "contains"), ("population", "B.Tech students", "MBA students", "different"),
    ("subject", "Mathematics", "Physics laboratory", "different"), ("context", "mid-semester examination", "end-semester examination", "different"),
])
def test_scope_wording_that_only_varies_the_phrasing_matches_and_real_differences_do_not(field, a, b, expected):
    mk = lambda text: {field: {"text": text, "quote_check": "exact_match"}}
    assert attr.relation(field, mk(a), mk(b)) == expected


def test_nothing_is_invented_for_a_field_that_is_not_stated():
    mk = lambda text: {"population": {"text": text, "quote_check": "exact_match"}} if text else {"population": None}
    assert attr.relation("population", mk("students"), mk(None)) == "unknown"
    assert attr.relation("population", mk(None), mk(None)) == "unknown"
    assert attr.scope_tokens("population", "all of the") == frozenset()
    a, b = pair(a=dict(population="every student"), b=dict(population="all students"), subject="each course")
    assert [m["field"] for m in classify.classify_pair(a, b)["missing_context"]].count("population") == 0


def test_equivalent_wording_turns_a_scope_difference_into_a_potential_conflict_only_when_everything_else_agrees():
    a, b = pair(a=dict(population="every student", subject="each course"), b=dict(population="all students", subject="every course"), context="end semester exams")
    assert classify.classify_pair(a, b)["kind"] == "genuine_potential_contradiction"
    a, b = pair(a=dict(population="all B.Tech students", subject="each course"), b=dict(population="all MBA students", subject="every course"))
    assert classify.classify_pair(a, b)["kind"] == "scope_difference"


# ------------------------------------------------------------------ a finding mentions only its own claims

def test_model_wording_naming_other_claims_is_withheld_with_a_reason():
    text, why = analysis.own_model_summary("C1 and C2 differ, and C3 is about fees.", ["C1", "C2"], 3)
    assert text == "" and "not part of this comparison" in why
    assert analysis.own_model_summary("C1 and C2 state different thresholds.", ["C1", "C2"], 3) == ("C1 and C2 state different thresholds.", None)
    assert analysis.own_model_summary("They state different thresholds.", ["C1", "C2"], 2) == ("They state different thresholds.", None)
    text, why = analysis.own_model_summary("They state different thresholds.", ["C1", "C2"], 3)
    assert text == "" and "larger group" in why
    assert analysis.own_model_summary("", ["C1", "C2"], 3) == ("", None)


@pytest.fixture
def client():
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


def test_unrelated_claims_are_never_combined_in_one_finding(client, monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    attendance80 = "Every student must maintain at least 80 percent attendance in each course."
    attendance75 = "Every student must maintain at least 75 percent attendance in each course."
    fee = "The annual laboratory fee is 500 rupees for every student."
    for scope, name, text in (("course_materials", "a80.txt", attendance80), ("academic_regulations", "a75.txt", attendance75), ("course_materials", "fees.txt", fee)):
        seed_document(scope, name, text=text, chunk_size=40, overlap=0)
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)

    def extract(passages):
        out = []
        for n, p in enumerate(passages, start=1):
            for sentence, attrs in ((attendance80, {"population": "Every student", "subject": "each course", "requirement": "at least 80 percent attendance"}),
                                    (attendance75, {"population": "Every student", "subject": "each course", "requirement": "at least 75 percent attendance"}),
                                    (fee, {"population": "every student"})):
                if sentence in p.text:
                    out.append({"passage": n, "claim": sentence, "quote": sentence, "attributes": attrs})
        return json.dumps({"claims": out})

    def compare(claims):
        ids = [c["claim_id"] for c in claims]
        assert not any("fee" in c["claim"] for c in claims)            # a fee is not a rule that can conflict, so it is never offered for comparison
        return json.dumps({"findings": [{"kind": "possible_contradiction", "claims": ids[:2], "summary": f"{ids[0]}, {ids[1]} and C99 disagree about what every student must pay or attend."}], "missing": []})
    inv_runtime.set_override(Stub(extract=extract, compare=compare))
    try:
        r = Caller(client, make_account("admin")).run(scopes=("course_materials", "academic_regulations"),
                                                      question="What attendance requirement and fee apply to every student in each course")
    finally:
        inv_runtime.set_override(None)
    assert r.status_code == 200, r.text
    report = r.json()["investigation"]["report"]
    by_text = {c["claim"]: c["claim_id"] for c in report["claims"]}
    fee_id = by_text[fee]
    assert len(report["findings"]) >= 1 and fee_id in {x["claim_id"] for x in report["stats"]["claims_not_compared"]}
    for f in report["findings"]:
        assert fee_id not in f["claim_ids"] and len(f["claim_ids"]) == 2
        own = set(f["claim_ids"])
        for text in (f["explanation"], f["summary"], f.get("model_summary", "")):
            assert set(re.findall(r"\bC\d+\b", text)) <= own, text            # every claim named in a finding is one of its own two
        assert fee_id not in json.dumps(f["evidence"]) and "laboratory fee" not in json.dumps(f["evidence"])
    assert all(f.get("model_summary", "") == "" and f.get("model_summary_note") for f in report["findings"])      # the model's group sentence named the fee claim, so none of it is attached
    comparable = [f for f in report["findings"] if {by_text[attendance80], by_text[attendance75]} == set(f["claim_ids"])]
    assert len(comparable) == 1 and comparable[0]["requirement_comparison"]["differ"] is True


def test_the_two_claims_of_each_finding_are_the_only_ones_in_its_requirement_comparison_and_exceptions():
    a, b = pair(population=POP, subject=SUB, context=CTX)
    r = classify.classify_pair(a, b)
    assert {v["claim_id"] for v in r["requirement_comparison"]["values"]} == {"C1", "C2"}
    assert {c["claim_id"] for c in r["matrix"]["columns"]} == {"C1", "C2"}
