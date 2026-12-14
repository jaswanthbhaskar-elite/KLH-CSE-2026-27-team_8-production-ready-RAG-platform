"""
Semantic evidence validation and type-aware comparison.

An exact quote only proves that the model copied real text. These tests check that an accepted claim is also supported by the
sentence it quotes, that vague, negated-without-basis and irrelevant claims are rejected with a reason, that only claims about the
same kind of rule on the same subject are compared, and that nothing is dropped silently.

C3 AND C4 ARE THE REAL CASES from the 75% vs 80% attendance investigation, copied exactly (claim and quote):
  C3  claim "There is no attendance requirement mentioned in this document."  quote "The fictional administrative verification code is BLUE-7429."
  C4  claim "Examination eligibility conditions"  quote "Students can access academic regulations and course materials."
The surrounding passages (the 75 and 80 percent attendance rules and the fee rule) are rebuilt for the tests, not copied from the real documents.
"""

import json
import os
import re

import pytest
from fastapi.testclient import TestClient
from types import SimpleNamespace

import main
from fake_embedder import BagOfWordsEmbedder
from investigations import analysis, comparison, semantic, view
from investigations import runtime as inv_runtime
from retrieval import builder, runtime
from retrieval_helpers import seed_document
from test_investigations import Caller, Stub, admin, rows
from auth_helpers import make_account

Q75 = "Every student must maintain at least 75 percent attendance in each course."
Q80 = "Every student must maintain at least 80 percent attendance in each course."
FEES80 = "Students must pay at least 80 percent of the tuition fees before the first examination."
QUESTION = "What is the minimum attendance requirement for students"


# C3 (real): an absence claim about attendance whose quote is an unrelated sentence.
C3 = {"claim": "There is no attendance requirement mentioned in this document.", "quote": "The fictional administrative verification code is BLUE-7429."}
# C4 (real): a heading-like label about eligibility whose quote only says what students can access.
C4 = {"claim": "Examination eligibility conditions", "quote": "Students can access academic regulations and course materials."}
POLICY_A = f"Attendance policy. {Q75} {C3['quote']} The library is open until 9 pm."
RULES_B = f"Attendance rules. {Q80} {C4['quote']} {FEES80}"
HANDBOOK = "Handbook. The canteen serves lunch from noon. The library is open until 9 pm on weekdays."
# A fee claim that shares only the word "students" with the attendance question (rebuilt; not one of the two real cases).
FEE_CLAIM = {"claim": FEES80, "quote": FEES80}


def attr_(requirement):
    return {"population": "student", "subject": "each course", "requirement": requirement}


def proposals(passages):
    out = []
    for n, p in enumerate(passages, start=1):
        for q, req in ((Q75, "at least 75 percent attendance"), (Q80, "at least 80 percent attendance")):
            if q in p.text:
                out.append({"passage": n, "claim": q.replace("Every student must", "Students must"), "quote": q, "attributes": attr_(req)})
        if C3["quote"] in p.text:
            out.append({"passage": n, **C3})
        if C4["quote"] in p.text:
            out.append({"passage": n, **C4})
        if FEES80 in p.text:
            out.append({"passage": n, **FEE_CLAIM, "attributes": attr_("at least 80 percent of the tuition fees")})
    return json.dumps({"claims": out})


def group_all(claims):
    ids = [c["claim_id"] for c in claims]
    return json.dumps({"findings": [{"kind": "possible_contradiction", "claims": ids, "summary": "Different figures."}] if len(ids) >= 2 else [], "missing": []})


@pytest.fixture
def stub():
    s = Stub(extract=proposals, compare=group_all)
    inv_runtime.set_override(s)
    yield s
    inv_runtime.set_override(None)


@pytest.fixture
def world(monkeypatch, stub):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as client:
        seed_document("course_materials", "policy-a.txt", text=POLICY_A, chunk_size=1500, overlap=10)
        seed_document("academic_regulations", "rules-b.txt", text=RULES_B, chunk_size=1500, overlap=10)
        seed_document("research_documents", "handbook.txt", text=HANDBOOK, chunk_size=1500, overlap=10)
        e = BagOfWordsEmbedder()
        builder.build_indexes(e)
        runtime.set_embedder_override(e)
        yield client


def run(world, scopes=("course_materials", "academic_regulations")):
    r = Caller(world, make_account("admin")).run(scopes=scopes, question=QUESTION)
    assert r.status_code == 200, r.text
    return r.json()["investigation"]["report"]


# ------------------------------------------------------------------ rule checks

@pytest.mark.parametrize("claim,quote,code", [
    ("Attendance is not required for laboratory courses.", "Laboratory courses follow the same policy.", "unsupported_negative"),
    ("Students must maintain 80 percent attendance.", Q75, "figure_not_in_quote"),
    ("Attendance is important.", "Attendance is important for learning.", "vague_claim"),
    ("The library is open until 9 pm.", "The library is open until 9 pm.", "irrelevant_to_question"),
    ("Attendance is required for laboratory courses.", "Attendance is not required for laboratory courses.", "polarity_mismatch"),
])
def test_rule_checks_reject_unsupported_vague_and_irrelevant_claims(claim, quote, code):
    passage = f"Intro. {quote} Closing words."
    got, _ = semantic.check_claim(claim, quote, passage, QUESTION)
    assert got == code


def test_a_faithful_paraphrase_passes_and_records_what_was_checked():
    code, details = semantic.check_claim("Students must maintain at least 75 percent attendance in each course.", Q75, f"Policy. {Q75} Other text.", QUESTION)
    assert code is None and details["coverage"] >= 0.5 and "sentence" in details["checked_against"]


def test_a_negative_claim_is_fine_when_the_quote_is_negative():
    code, _ = semantic.check_claim("Students below 75 percent attendance are not allowed to sit the examination.",
                                   "Students below 75 percent attendance are not allowed to sit the examination.",
                                   "Students below 75 percent attendance are not allowed to sit the examination.", "attendance examination")
    assert code is None


def test_every_rejection_code_has_a_plain_reason():
    assert all(len(text) > 20 for text in semantic.REASONS.values())
    assert set(semantic.MODEL_VERDICT_CODES.values()) <= set(semantic.REASONS)


# ------------------------------------------------------------------ claim typing and comparability

def claim(cid, text, chunk="c1", doc="d1", **extra):
    return {"claim_id": cid, "claim": text, "quote": text, "chunk_id": chunk, "document_id": doc, "attributes": extra.get("attributes", {}), **{k: v for k, v in extra.items() if k != "attributes"}}


def test_claims_are_typed_and_given_a_topic():
    d = comparison.describe(claim("C1", "Students must maintain at least 75 percent attendance."))
    assert d["type"] == "threshold" and d["topic"] == "attendance"
    assert comparison.describe(claim("C2", "Students may be exempted from attendance with a medical certificate."))["type"] == "exception"
    assert comparison.describe(claim("C3", "These rules apply to postgraduate scholars only."))["type"] == "applicability"
    assert comparison.describe(claim("C4", "Students must pay at least 80 percent of the tuition fees."))["topic"] == "fees"


def test_attendance_and_fees_are_not_comparable_even_with_the_same_number():
    ok, code, why = comparison.comparable(claim("C1", "Students must maintain at least 80 percent attendance."), claim("C2", FEES80, chunk="c2", doc="d2"))
    assert not ok and code == "different_topics" and "attendance" in why and "fees" in why


def test_same_topic_thresholds_are_comparable_and_applicability_never_is():
    a, b = claim("C1", Q75), claim("C2", Q80, chunk="c2", doc="d2")
    assert comparison.comparable(a, b)[0]
    ok, code, _ = comparison.comparable(a, claim("C3", "These rules apply to postgraduate scholars only.", chunk="c3", doc="d3"))
    assert not ok and code == "not_a_comparable_rule"


def test_a_claim_with_no_known_subject_is_not_compared():
    ok, code, _ = comparison.comparable(claim("C1", Q75), claim("C2", "Students must submit at least 3 forms.", chunk="c2", doc="d2"))
    assert not ok and code in ("topic_unknown", "different_kinds")


def test_claims_saved_by_an_earlier_version_still_describe_without_new_fields():
    old = {"claim_id": "C1", "claim": Q75, "quote": Q75, "attributes": {}}
    assert comparison.describe(old)["topic"] == "attendance"


def test_equivalent_claims_share_a_key_and_different_figures_do_not():
    a, b, c = claim("C1", Q75), claim("C2", "Students must maintain a minimum of 75 percent attendance in each course.", chunk="c2"), claim("C3", Q80, chunk="c3")
    assert comparison.equivalence_key(a) == comparison.equivalence_key(b) != comparison.equivalence_key(c)


# ------------------------------------------------------------------ extraction with the model's second opinion

def hits_for(*texts):
    return [SimpleNamespace(chunk_id=f"k{i}", document_id=f"d{i}", filename=f"f{i}.txt", knowledge_scope="course_materials", page_number=None, score=0.9, text=t)
            for i, t in enumerate(texts, start=1)]


def extract(stub, *texts, proposals_=None, sentences=False, question=QUESTION):
    """The model's own proposals only, unless sentences=True (then the passage sentences are offered as claims too)."""
    stub.extract_fn = (lambda passages: json.dumps({"claims": proposals_})) if proposals_ is not None else proposals
    previous = os.environ.get("INVESTIGATION_SENTENCE_CLAIMS")
    os.environ["INVESTIGATION_SENTENCE_CLAIMS"] = "on" if sentences else "off"
    try:
        return analysis.extract_claims(question, hits_for(*texts), stub)
    finally:
        os.environ.pop("INVESTIGATION_SENTENCE_CLAIMS") if previous is None else os.environ.update(INVESTIGATION_SENTENCE_CLAIMS=previous)


GOOD = {"passage": 1, "claim": "Students must maintain at least 75 percent attendance in each course.", "quote": Q75, "attributes": attr_("at least 75 percent attendance")}


def test_a_supported_claim_is_accepted_with_its_type_topic_and_checks(stub):
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    c = claims[0]
    assert c["claim_type"] == "threshold" and c["topic"] == "attendance" and c["support"]["rules"] == "passed" and c["support"]["model"] == "supported"
    assert c["support"]["coverage"] >= 0.5 and stub.verify_calls and stats["passage_status"]["k1"] == "claims_confirmed"


def verdicts_of(verdict, reason="The sentence says the opposite: it states a maximum, the claim a minimum."):
    return lambda items: json.dumps({"verdicts": [{"n": i["n"], "verdict": verdict, "reason": reason} for i in items]})


def test_a_concrete_contradiction_from_the_model_rejects_the_claim_and_explains_why(stub):
    stub.verify_fn = verdicts_of("contradicted")
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    r = stats["rejected_claims"][0]
    assert not claims and r["reason_code"] == "model_contradicted" and r["stage"] == "model_check" and "opposite" in r["model_reason"]
    assert r["proposed_quote"] == Q75 and r["filename"] == "f1.txt" and r["chunk_id"] == "k1"


@pytest.mark.parametrize("verdict", ["not_supported", "vague", "irrelevant"])
def test_a_model_disagreement_alone_does_not_remove_a_claim_the_rules_confirmed(stub, verdict):
    stub.verify_fn = verdicts_of(verdict, "Different percentage.")
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    assert len(claims) == 1 and not stats["rejected_claims"]
    assert claims[0]["support"]["rules"] == "passed" and claims[0]["support"]["model"] == "disagreed"
    assert claims[0]["support"]["model_verdict"] == verdict and claims[0]["support"]["model_reason"] == "Different percentage."


def test_a_contradiction_without_a_reason_is_not_concrete_and_does_not_reject(stub):
    stub.verify_fn = verdicts_of("contradicted", "")
    claims, _, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    assert len(claims) == 1 and claims[0]["support"]["model"] == "disagreed"


def test_a_failed_second_check_accepts_nothing_and_leaves_the_passage_to_be_retried(stub):
    from llm.errors import LLMUnavailable
    stub.verify_boom = LLMUnavailable()
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    assert not claims and stats["rejected_claims"][0]["reason_code"] == "support_unchecked"
    assert stats["passage_status"]["k1"] == "not_analysed_model_failed"


def test_an_unreadable_second_check_is_tried_twice_then_fails_closed(stub):
    stub.verify_fn = lambda items: "not json at all"
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    assert len(stub.verify_calls) == 2 and not claims and stats["rejected_claims"][0]["reason_code"] == "support_unchecked"


def test_a_second_check_that_skips_a_claim_does_not_accept_it(stub):
    stub.verify_fn = lambda items: json.dumps({"verdicts": []})
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    assert not claims and stats["rejected_claims"][0]["reason_code"] == "support_unchecked"


def test_the_model_check_can_be_switched_off_but_the_rule_checks_still_run(stub, monkeypatch):
    monkeypatch.setenv("INVESTIGATION_MODEL_VERIFY", "off")
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD, {"passage": 1, **C3}])
    assert [c["claim"] for c in claims] == [GOOD["claim"]] and not stub.verify_calls and claims[0]["support"]["model"] == "not_run"
    assert stats["rejected_claims"][0]["reason_code"] == "unsupported_negative"


def _agree_with_everything(stub):
    stub.verify_fn = lambda items: json.dumps({"verdicts": [{"n": i["n"], "verdict": "supported", "reason": "Fine."} for i in items]})


def test_c3_real_case_is_rejected_by_the_rules_before_the_model_is_asked(stub):
    _agree_with_everything(stub)                                     # even a model that agrees with everything cannot rescue it
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[{"passage": 1, **C3}, GOOD])
    rejected = stats["rejected_claims"]
    assert [c["claim"] for c in claims] == [GOOD["claim"]]
    assert len(rejected) == 1 and rejected[0]["reason_code"] == "unsupported_negative" and rejected[0]["stage"] == "rule_check"
    assert rejected[0]["claim"] == C3["claim"] and rejected[0]["proposed_quote"] == C3["quote"]
    assert rejected[0]["filename"] == "f1.txt" and rejected[0]["chunk_id"] == "k1"                  # original source evidence kept
    assert all(i["claim"] != C3["claim"] for call in stub.verify_calls for i in call)              # never reached the model


def test_c4_real_case_is_rejected_by_the_rules_before_the_model_is_asked(stub):
    _agree_with_everything(stub)
    claims, stats, _ = extract(stub, RULES_B, proposals_=[{"passage": 1, **C4}])
    rejected = stats["rejected_claims"]
    assert claims == [] and len(rejected) == 1 and rejected[0]["reason_code"] == "irrelevant_to_question" and rejected[0]["stage"] == "rule_check"
    assert rejected[0]["claim"] == C4["claim"] and rejected[0]["proposed_quote"] == C4["quote"] and rejected[0]["filename"] == "f1.txt" and rejected[0]["chunk_id"] == "k1"
    assert not stub.verify_calls


def test_c3_and_c4_unit_codes():
    assert semantic.check_claim(C3["claim"], C3["quote"], POLICY_A, QUESTION)[0] == "unsupported_negative"
    assert semantic.check_claim(C4["claim"], C4["quote"], RULES_B, QUESTION)[0] == "irrelevant_to_question"


def test_sharing_a_broad_word_like_students_is_not_relevance():
    q = "What is the minimum attendance requirement for students"
    assert semantic.check_claim(FEES80, FEES80, FEES80, q)[0] == "irrelevant_to_question"
    assert semantic.check_claim("Students can borrow ten books.", "Students can borrow ten books.", "Students can borrow ten books.", q)[0] == "irrelevant_to_question"
    assert semantic.check_claim(Q75, Q75, Q75, q)[0] is None
    assert semantic.check_claim("Students below 75 percent attendance are detained.", "Students below 75 percent attendance are detained.", "Students below 75 percent attendance are detained.", q)[0] is None
    assert semantic.check_claim(FEES80, FEES80, FEES80, "What fees must students pay")[0] is None          # same claim IS relevant to a fee question


def test_a_fee_claim_is_rejected_for_an_attendance_question_and_never_compared(stub):
    claims, stats, _ = extract(stub, RULES_B, proposals_=[{"passage": 1, **FEE_CLAIM}])
    assert claims == [] and stats["rejected_claims"][0]["reason_code"] == "irrelevant_to_question"


def test_the_model_cannot_rescue_what_the_rules_rejected_but_can_still_reject_what_the_rules_accepted(stub):
    _agree_with_everything(stub)
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[{"passage": 1, **C3}])
    assert claims == []
    stub.verify_fn = verdicts_of("contradicted")
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[GOOD])
    assert claims == [] and stats["rejected_claims"][0]["stage"] == "model_check"


def test_figure_not_in_quote_is_rejected(stub):
    claims, stats, _ = extract(stub, RULES_B, proposals_=[{"passage": 1, "claim": "Students must maintain at least 75 percent attendance.", "quote": FEES80}])
    assert not claims and stats["rejected_claims"][0]["reason_code"] == "figure_not_in_quote"


def test_vague_and_irrelevant_claims_are_rejected_with_codes(stub):
    claims, stats, _ = extract(stub, POLICY_A, proposals_=[
        {"passage": 1, "claim": "The library is open until 9 pm.", "quote": "The library is open until 9 pm."},
        {"passage": 1, "claim": "Attendance is important.", "quote": "Attendance policy."}])
    assert not claims
    assert [r["reason_code"] for r in stats["rejected_claims"]] == ["irrelevant_to_question", "vague_claim"]


# ------------------------------------------------------------------ pairing

def made(text, chunk, doc, number, req=None):
    return {"claim_id": f"C{number}", "claim": text, "quote": text, "chunk_id": chunk, "document_id": doc, "filename": f"{doc}.txt", "page_number": None, "knowledge_scope": "course_materials",
            "attributes": {k: {"text": v, "quote_check": "exact_match"} for k, v in {"population": "student", "subject": "each course", "requirement": req}.items()} if req else {}, "origin": "original"}


def pair(claims, ids=None):
    by_id = {c["claim_id"]: c for c in claims}
    groups = [{"claim_ids": ids or list(by_id), "kind": "possible_contradiction", "summary": "x"}]
    return analysis.pair_findings(groups, by_id, {}, next_number=1, origin="original")


def test_attendance_75_and_80_across_documents_make_one_finding():
    findings, stats = pair([made(Q75, "a", "A", 1, "at least 75 percent attendance"), made(Q80, "b", "B", 2, "at least 80 percent attendance")])
    assert len(findings) == 1 and findings[0]["kind"] == "genuine_potential_contradiction" and not stats["comparisons_skipped"]


def test_an_attendance_figure_is_never_compared_with_a_fee_figure():
    findings, stats = pair([made(Q75, "a", "A", 1, "at least 75 percent attendance"), made(FEES80, "b", "B", 2, "at least 80 percent of the tuition fees")])
    assert findings == [] and stats["comparisons_skipped"][0]["reason_code"] == "different_topics"
    assert stats["comparisons_skipped"][0]["claim_ids"] == ["C1", "C2"]


def test_repeated_statements_in_one_document_are_compared_once_and_listed_as_corroborating():
    repeat = "Students must maintain a minimum of 75 percent attendance in each course."
    findings, stats = pair([made(Q75, "a1", "A", 1, "at least 75 percent attendance"), made(repeat, "a2", "A", 2, "minimum of 75 percent attendance"),
                            made(Q80, "b", "B", 3, "at least 80 percent attendance")])
    assert len(findings) == 1 and findings[0]["claim_ids"] == ["C1", "C3"] and findings[0]["corroborating_claim_ids"] == ["C2"]
    assert stats["pairs_rejected"] >= 1


def test_an_applicability_claim_is_kept_out_of_comparisons_and_recorded():
    applicability = made("These rules apply to postgraduate scholars only.", "b", "B", 2)
    findings, stats = pair([made(Q75, "a", "A", 1, "at least 75 percent attendance"), applicability])
    assert findings == [] and stats["comparisons_skipped"][0]["reason_code"] == "not_a_comparable_rule"


def test_group_claims_lists_claims_that_cannot_be_compared(stub):
    claims = [made(Q75, "a", "A", 1, "at least 75 percent attendance"), made("These rules apply to postgraduate scholars only.", "b", "B", 2), made(Q80, "c", "C", 3, "at least 80 percent attendance")]
    claims[1]["claim_type"] = "applicability"
    _, _, stats, _ = analysis.group_claims(QUESTION, claims, stub)
    assert [x["claim_id"] for x in stats["claims_not_compared"]] == ["C2"] and "applicability" in stats["claims_not_compared"][0]["reason"].lower()


# ------------------------------------------------------------------ the whole 75% vs 80% investigation (reconstructed)

def test_75_vs_80_attendance_yields_one_finding_and_rejects_c3_c4_and_the_fee_claim(world):
    rep = run(world, scopes=("course_materials", "academic_regulations"))
    texts = [c["claim"] for c in rep["claims"]]
    assert sorted(c["topic"] for c in rep["claims"]) == ["attendance", "attendance"]
    assert any("75 percent attendance" in t for t in texts) and any("80 percent attendance" in t for t in texts)
    assert C3["claim"] not in texts and C4["claim"] not in texts and FEES80 not in texts
    by_claim = {r["claim"]: r for r in rep["rejected_claims"]}
    assert by_claim[C3["claim"]]["reason_code"] == "unsupported_negative" and by_claim[C3["claim"]]["filename"] == "policy-a.txt"
    assert by_claim[C4["claim"]]["reason_code"] == "irrelevant_to_question" and by_claim[C4["claim"]]["filename"] == "rules-b.txt"
    assert by_claim[FEES80]["reason_code"] == "irrelevant_to_question"
    for rejected in (C3, C4):                                                                     # the original evidence is retained
        r = by_claim[rejected["claim"]]
        assert r["proposed_quote"] == rejected["quote"] and r["chunk_id"] and r["stage"] == "rule_check"
        assert rejected["quote"] in next(p["text"] for p in rep["passages"] if p["chunk_id"] == r["chunk_id"])
    assert len(rep["findings"]) == 1 and rep["findings"][0]["kind"] == "genuine_potential_contradiction"
    assert all(c["quote"] in next(p["text"] for p in rep["passages"] if p["chunk_id"] == c["chunk_id"]) for c in rep["claims"])


def test_an_unrelated_document_creates_no_finding_and_keeps_its_passage_visible(world):
    rep = run(world, scopes=("course_materials", "research_documents"))
    assert rep["findings"] == [] and any(p["filename"] == "handbook.txt" for p in rep["passages"])
    handbook = [r for r in rep["rejected_claims"] if r["filename"] == "handbook.txt"]
    assert all(r["reason"] and r["stage"] for r in handbook)


def test_every_rejected_claim_keeps_its_source_and_reason(world):
    rep = run(world)
    assert rep["rejected_claims"]
    for r in rep["rejected_claims"]:
        assert r["reason_code"] in analysis.REJECT_REASONS and r["reason"] and r["stage"] in ("quote_check", "rule_check", "model_check") and r["filename"] and r["chunk_id"]


def test_a_model_that_rejects_everything_leaves_passages_but_no_findings(world, stub):
    stub.verify_fn = verdicts_of("contradicted")
    rep = run(world)
    assert rep["claims"] == [] and rep["findings"] == [] and len(rep["passages"]) >= 2
    assert {r["reason_code"] for r in rep["rejected_claims"]} >= {"model_contradicted"}


def test_nothing_in_the_report_claims_entailment_or_verification(world):
    text = json.dumps(run(world)).lower()
    assert "verified" not in text.replace("unverified", "") and "entail" not in text


def test_the_database_gains_no_new_table_for_this_feature(world):
    tables = {r["name"] for r in rows("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "investigations" in tables and not any("semantic" in t or "claim" in t for t in tables)


# ------------------------------------------------------------------ follow-ups and merged view

def test_the_merged_view_collects_skipped_comparisons_from_every_round():
    report = {"claims": [], "findings": [], "stats": {"comparisons_skipped": [{"claim_ids": ["C1", "C2"], "reason_code": "different_topics", "reason": "x"}],
                                                      "claims_not_compared": [{"claim_id": "C3", "reason": "y"}]}}
    rounds = [{"round_no": 1, "claims": [], "new_findings": [], "reevaluations": [], "gaps": [],
               "stats": {"comparisons_skipped": [{"claim_ids": ["C4", "C5"], "reason_code": "topic_unknown", "reason": "z"}]}}]
    merged = view.merge(report, rounds)
    assert [(s["origin"], s["claim_ids"]) for s in merged["comparisons_skipped"]] == [("original", ["C1", "C2"]), ("round-1", ["C4", "C5"])]
    assert merged["claims_not_compared"][0]["origin"] == "original"


def test_a_follow_up_checks_new_claims_the_same_way_and_stores_skipped_comparisons(world, stub):
    a = Caller(world, make_account("admin"))
    first = a.run(scopes=("course_materials",), question=QUESTION).json()["investigation"]
    r = a.call("POST", f"/investigations/{first['investigation_id']}/follow-up",
               json={"question": "Students must maintain attendance tuition fees", "scopes": ["course_materials", "academic_regulations"]})
    assert r.status_code == 200, r.text
    rnd = r.json()["investigation"]["rounds"][0]
    assert rnd["claims"] and all("claim_type" in c and c["support"]["rules"] == "passed" for c in rnd["claims"])
    assert C3["claim"] not in [c["claim"] for c in rnd["claims"]]
    assert stub.verify_calls
    current = r.json()["investigation"]["current"]
    assert "comparisons_skipped" in current and "claims_not_compared" in current


# ------------------------------------------------------------------ live failures: atomic claims, figures, exceptions, irrelevant documents
#
# Seen with a real Ollama model:
#   * a correct 80 percent claim was rejected by the wording check (its sentence sits under an "ATTENDANCE" heading and never says "attendance");
#   * the 75 percent passage came back as one claim that compared it with the other document, which can never be checked against one quote;
#   * the medical exemption, the certificate and the approval were not extracted (a cap of two claims per passage, and exception sentences that do not
#     say "attendance" were judged irrelevant);
#   * an unrelated administrative document was read as evidence.
# The passages below are rebuilt to have those shapes; they are not copies of the real documents.

S75 = "Students shall maintain a minimum of 75% in each course to be eligible for the end semester examination."
S80 = "Students shall have a minimum of 80 per cent in each course to be eligible for the end semester examination."
EXC = "A student who falls short of the requirement may be granted condonation on medical grounds."
DOC = "A medical certificate from a registered practitioner must be submitted within 7 days."
APP = "The condonation shall be approved by the Dean of Academics."
ADMIN_TEXT = "Office timings. The administrative office is open from 9 am to 5 pm. Visitors must sign the register. The fictional administrative verification code is BLUE-7429."
LIVE_A = f"3. ATTENDANCE REQUIREMENTS\n\n{S75}\n\n{EXC} {DOC} {APP}"
LIVE_B = f"4. ATTENDANCE\n\n{S80}"
LIVE_Q = "What is the minimum attendance requirement for examination eligibility?"


def test_a_correct_80_percent_claim_under_a_heading_is_accepted(stub):
    claims, stats, _ = extract(stub, LIVE_B, question=LIVE_Q, proposals_=[
        {"passage": 1, "claim": "Students must have at least 80% attendance to be eligible for the examination.", "quote": S80, "attributes": attr_("minimum of 80 per cent")}])
    assert len(claims) == 1 and claims[0]["topic"] == "attendance" and claims[0]["claim_type"] == "threshold" and not stats["rejected_claims"]


@pytest.mark.parametrize("claim,quote", [
    ("Students must maintain 80% attendance.", "Students must maintain 80 % attendance in each course."),
    ("Students must maintain 80 percent attendance.", "Students must maintain 80.0 per cent attendance in each course."),
    ("Students must maintain 80 percent attendance.", "Students must maintain eighty percent attendance in each course."),
    ("Students must maintain 75 percent attendance.", "Students must maintain seventy-five percent attendance in each course."),
])
def test_the_same_figure_written_differently_is_still_the_same_figure(claim, quote):
    assert semantic.check_claim(claim, quote, quote, LIVE_Q)[0] is None


@pytest.mark.parametrize("claim,quote", [
    ("Students must maintain 85 percent attendance.", "Students must maintain 80 percent attendance in each course."),
    ("Students must maintain 75 percent attendance.", "Students must maintain eighty percent attendance in each course."),
    ("Students must maintain 8 percent attendance.", "Students must maintain 80 percent attendance in each course."),
])
def test_an_unsupported_figure_is_still_rejected(claim, quote):
    assert semantic.check_claim(claim, quote, quote, LIVE_Q)[0] == "figure_not_in_quote"


@pytest.mark.parametrize("claim", [
    "The 75% attendance requirement conflicts with the 80% requirement in the other document.",
    "Students need 75% attendance, which is lower than the other policy.",
    "This policy differs from the regulations on the attendance percentage of 75%.",
    "Both documents set an attendance minimum of 75% but whereas one says 80%.",
])
def test_a_claim_that_compares_documents_is_not_a_claim(claim):
    assert semantic.check_claim(claim, S75, LIVE_A, LIVE_Q)[0] == "not_atomic_claim"


def test_the_75_percent_claim_is_recovered_from_its_own_sentence_when_the_model_proposes_a_comparison(stub):
    comparison_claim = {"passage": 1, "claim": "The 75% attendance requirement conflicts with the 80% requirement in the other document.", "quote": S75}
    claims, stats, _ = extract(stub, LIVE_A, proposals_=[comparison_claim], sentences=True, question=LIVE_Q)
    assert stats["rejected_claims"][0]["reason_code"] == "not_atomic_claim" and stats["rejected_claims"][0]["proposed_quote"] == S75
    got = {c["claim"]: c for c in claims}
    assert S75 in got and got[S75]["quote"] == S75 and got[S75]["support"]["extraction"] == "passage_sentence"
    assert got[S75]["topic"] == "attendance" and got[S75]["claim_type"] == "threshold" and got[S75]["attributes"].get("requirement")


def test_eligibility_exception_documentation_and_approval_are_separate_claims(stub):
    merged = {"passage": 1, "claim": "Students need 75% and may get medical condonation with a certificate approved by the Dean.", "quote": S75}
    claims, stats, _ = extract(stub, LIVE_A, proposals_=[merged], sentences=True, question=LIVE_Q)
    quotes = [c["quote"] for c in claims]
    assert S75 in quotes and EXC in quotes and DOC in quotes and APP in quotes
    assert {c["quote"]: c["claim_type"] for c in claims}[EXC] == "exception"
    assert all(c["topic"] == "attendance" for c in claims)
    assert all(c["quote"] in LIVE_A for c in claims)                                             # every quote is real text of the passage


def test_the_model_can_return_all_four_atomic_claims_without_hitting_the_limit(stub):
    four = [{"passage": 1, "claim": t, "quote": t} for t in (S75, EXC, DOC, APP)]
    claims, stats, _ = extract(stub, LIVE_A, proposals_=four, question=LIVE_Q)
    assert len(claims) == 4 and not stats["rejected_claims"]


def test_an_unrelated_document_is_not_read_and_cannot_create_claims(stub):
    claims, stats, _ = extract(stub, ADMIN_TEXT, LIVE_B, question=LIVE_Q, sentences=True)
    assert stats["passage_status"]["k1"] == "not_relevant" and stats["passages_excluded"] == 1
    assert all("BLUE-7429" not in c["quote"] for c in claims) and all(c["chunk_id"] == "k2" for c in claims)
    assert all("BLUE-7429" not in p.text for call in stub.extract_calls for p in call)           # never sent to the model


def test_sentence_claims_never_rescue_c3_or_c4(stub):
    passage = f"ATTENDANCE REQUIREMENTS\n\n{S80}\n\n{C3['quote']} {C4['quote']}"
    claims, stats, _ = extract(stub, passage, question=QUESTION, sentences=True, proposals_=[{"passage": 1, **C3}, {"passage": 1, **C4}])
    assert {r["claim"]: r["reason_code"] for r in stats["rejected_claims"]} == {C3["claim"]: "unsupported_negative", C4["claim"]: "irrelevant_to_question"}
    assert all(C3["quote"] not in c["quote"] and C4["quote"] not in c["quote"] for c in claims)
    assert [c["quote"] for c in claims] == [S80]


def test_sentence_claims_are_checked_by_the_model_too_and_can_be_switched_off(stub, monkeypatch):
    stub.verify_fn = verdicts_of("contradicted")
    claims, stats, _ = extract(stub, LIVE_A, proposals_=[], sentences=True, question=LIVE_Q)
    assert claims == [] and stub.verify_calls and stats["claims_from_sentences"] >= 4
    monkeypatch.setenv("INVESTIGATION_SENTENCE_CLAIMS", "off")
    stub.verify_calls.clear()
    claims, stats, _ = analysis.extract_claims(LIVE_Q, hits_for(LIVE_A), stub)
    assert claims == [] and "claims_from_sentences" not in stats and not stub.verify_calls


def test_the_extraction_prompt_asks_for_atomic_claims_and_no_comparisons():
    from investigations import prompts
    text = prompts.EXTRACT_SYSTEM.lower()
    assert "atomic" in text and "never compare" in text and "medical exemption" in text and "at most 6 claims" in text


def test_the_comparison_stage_receives_valid_claims_from_both_attendance_documents(stub):
    claims_a, _, _ = extract(stub, LIVE_A, proposals_=[{"passage": 1, "claim": "Compared with the other document this is 75%.", "quote": S75}], sentences=True, question=LIVE_Q)
    claims_b, _, _ = extract(stub, LIVE_B, proposals_=[{"passage": 1, "claim": "Students must have at least 80% attendance to be eligible for the examination.", "quote": S80}], question=LIVE_Q)
    a = next(c for c in claims_a if c["quote"] == S75)
    b = claims_b[0]
    a.update(claim_id="C1", chunk_id="ka", document_id="A", filename="a.txt", knowledge_scope="course_materials")
    b.update(claim_id="C2", chunk_id="kb", document_id="B", filename="b.txt", knowledge_scope="academic_regulations")
    findings, stats = pair([a, b])
    assert len(findings) == 1 and findings[0]["claim_ids"] == ["C1", "C2"] and not stats["comparisons_skipped"]


@pytest.fixture
def live_world(monkeypatch, stub):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as client:
        seed_document("course_materials", "policy-a.txt", text=LIVE_A, chunk_size=1500, overlap=10)
        seed_document("academic_regulations", "rules-b.txt", text=LIVE_B, chunk_size=1500, overlap=10)
        seed_document("research_documents", "office.txt", text=ADMIN_TEXT, chunk_size=1500, overlap=10)
        e = BagOfWordsEmbedder()
        builder.build_indexes(e)
        runtime.set_embedder_override(e)
        yield client


def test_the_whole_75_vs_80_investigation_with_live_style_documents(live_world, stub):
    # the model proposes ONE comparison claim for A and a correct claim for B; nothing for the administrative office
    def propose(passages):
        out = []
        for n, p in enumerate(passages, start=1):
            if S75 in p.text:
                out.append({"passage": n, "claim": "The 75% attendance requirement conflicts with the 80% requirement in the other document.", "quote": S75})
            if S80 in p.text:
                out.append({"passage": n, "claim": "Students must have at least 80% attendance to be eligible for the examination.", "quote": S80, "attributes": attr_("minimum of 80 per cent")})
        return json.dumps({"claims": out})
    stub.extract_fn = propose
    r = Caller(live_world, make_account("admin")).run(scopes=("course_materials", "academic_regulations", "research_documents"), question=LIVE_Q)
    assert r.status_code == 200, r.text
    rep = r.json()["investigation"]["report"]
    quotes = {c["quote"] for c in rep["claims"]}
    assert {S75, S80, EXC, DOC, APP} <= quotes
    assert not any("BLUE-7429" in c["quote"] for c in rep["claims"])
    office = [p for p in rep["passages"] if p["filename"] == "office.txt"]
    assert office and office[0]["analysis_status"] == "not_relevant" and "BLUE-7429" in office[0]["text"]           # still visible
    assert any(x["reason_code"] == "not_atomic_claim" and x["proposed_quote"] == S75 for x in rep["rejected_claims"])
    pairs = [f for f in rep["findings"] if {S75, S80} <= {c["quote"] for c in rep["claims"] if c["claim_id"] in f["claim_ids"]}]
    assert len(pairs) == 1
    assert all(c["quote"] in next(p["text"] for p in rep["passages"] if p["chunk_id"] == c["chunk_id"]) for c in rep["claims"])


def test_a_rule_under_a_heading_that_was_flattened_into_the_passage_text_is_still_relevant():
    # stored chunks lose their line breaks: "4. ATTENDANCE Students shall have a minimum of 80 per cent ..."
    flat = "Preamble text here. 4. ATTENDANCE Students shall have a minimum of 80 per cent in each course. Other text."
    assert semantic.check_claim("Students must have at least 80 percent attendance.", "Students shall have a minimum of 80 per cent in each course.", flat, LIVE_Q)[0] is None
    separate = "Preamble text here.\n\nATTENDANCE\n\nStudents shall have a minimum of 80 per cent in each course.\n\nOther text."
    assert semantic.check_claim("Students must have at least 80 percent attendance.", "Students shall have a minimum of 80 per cent in each course.", separate, LIVE_Q)[0] is None


def test_a_heading_never_makes_a_different_subject_relevant():
    fee = "ATTENDANCE\n\nStudents must pay at least 80 percent of the tuition fees before the first examination."
    assert semantic.check_claim(FEES80, FEES80, fee, LIVE_Q)[0] == "irrelevant_to_question"
    plain = f"Attendance rules. {Q80} {C4['quote']}"
    assert semantic.check_claim(C4["claim"], C4["quote"], plain, QUESTION)[0] == "irrelevant_to_question"


def test_a_sentence_before_an_exception_or_approval_counts_only_when_they_are_attached():
    text = f"{EXC} {APP} Visitors may park in the north lot."
    assert semantic.check_claim("The condonation must be approved by the Dean.", APP, text, LIVE_Q)[0] is None
    assert semantic.check_claim("Visitors may park in the north lot.", "Visitors may park in the north lot.", text, LIVE_Q)[0] == "irrelevant_to_question"


# ------------------------------------------------------------------ live failures after v7
#
# attendance-policy-test.txt: the 80 percent claim, the medical leave exception, the documentation and the approval were accepted, but the examination
# eligibility claim was rejected as "too vague" although its quote says 80 percent attendance is required to qualify for the end-semester examination.
# rag-test-document.txt: the exact sentence below was retrieved, but its 75 percent claim was rejected by the second model check as a "different percentage".
# The passages are rebuilt around the sentences quoted in the report; they are not copies of the files.

APT_80 = "Students must maintain a minimum of 80% attendance in each course."
APT_MED = "Students absent due to illness may be granted medical leave."
APT_DOC = "Supporting documentation such as a medical certificate must be submitted to the department."
APT_APP = "Administrative approval from the Dean is required before any medical leave is granted."
APT_ELIG = "A minimum of 80% attendance is required to qualify for the end-semester examination."
APT_TEXT = f"Attendance Policy Test Document. {APT_80} {APT_MED} {APT_DOC} {APT_APP} {APT_ELIG}"
RAG_75 = "The minimum attendance requirement for this test document is 75 percent."
RAG_TEXT = f"RAG Test Document. This file is used to test retrieval. {RAG_75} It has no other rules."
VAGUE_ELIGIBILITY = {"passage": 1, "claim": "Examination eligibility", "quote": APT_ELIG}


def test_the_eligibility_condition_becomes_an_atomic_claim_with_its_complete_sentence(stub):
    claims, stats, _ = extract(stub, APT_TEXT, question=LIVE_Q, sentences=True, proposals_=[
        {"passage": 1, "claim": "Students must have 80% attendance.", "quote": APT_80, "attributes": attr_("minimum of 80%")}, VAGUE_ELIGIBILITY])
    assert [r["reason_code"] for r in stats["rejected_claims"]] == ["vague_claim"]                # the label itself is still rejected, with its quote kept
    assert stats["rejected_claims"][0]["proposed_quote"] == APT_ELIG
    eligibility = [c for c in claims if c["quote"] == APT_ELIG]
    assert len(eligibility) == 1 and eligibility[0]["claim"] == APT_ELIG and eligibility[0]["support"]["extraction"] == "passage_sentence"
    assert eligibility[0]["topic"] == "attendance" and eligibility[0]["claim_type"] in ("eligibility", "threshold") and eligibility[0]["quote"] in APT_TEXT
    assert {APT_80, APT_MED, APT_DOC, APT_APP} <= {c["quote"] for c in claims}                    # medical leave, documentation and approval are still extracted
    assert len({c["quote"] for c in claims}) == len(claims)                                       # no duplicates


def test_a_numerically_matching_75_percent_claim_survives_a_wrong_model_objection(stub):
    claim = {"passage": 1, "claim": "The minimum attendance requirement is 75 percent.", "quote": RAG_75, "attributes": attr_("75 percent")}
    for verdict in ("not_supported", "vague", "irrelevant", "contradicted"):
        stub.verify_fn = verdicts_of(verdict, "Different percentage.")                              # the live reason, whatever verdict it came with
        claims, stats, _ = extract(stub, RAG_TEXT, proposals_=[claim], question=LIVE_Q)
        assert len(claims) == 1 and claims[0]["quote"] == RAG_75 and not stats["rejected_claims"], verdict
        assert claims[0]["support"]["rules"] == "passed" and claims[0]["support"]["model_reason"] == "Different percentage."


def test_a_complaint_about_a_figure_cannot_override_matching_figures_but_a_real_contradiction_can(stub):
    claim = {"passage": 1, "claim": "Students must maintain at least 75 percent attendance.", "quote": RAG_75}
    stub.verify_fn = verdicts_of("contradicted", "The percentage in the claim is different from the sentence.")
    assert len(extract(stub, RAG_TEXT, proposals_=[claim], question=LIVE_Q)[0]) == 1
    maximum = "The attendance requirement for this test document is at most 75 percent."
    claim = {"passage": 1, "claim": "Students must maintain at least 75 percent attendance.", "quote": maximum}
    stub.verify_fn = verdicts_of("contradicted", "The sentence states a maximum, the claim a minimum.")
    claims, stats, _ = extract(stub, f"Doc. {maximum}", proposals_=[claim], question=LIVE_Q)
    assert claims == [] and stats["rejected_claims"][0]["reason_code"] == "model_contradicted"


def test_each_claim_is_checked_alone_so_figures_from_other_claims_cannot_leak_in(stub):
    claims, _, _ = extract(stub, APT_TEXT, RAG_TEXT, question=LIVE_Q, proposals_=[
        {"passage": 1, "claim": "Students must have 80% attendance.", "quote": APT_80, "attributes": attr_("minimum of 80%")},
        {"passage": 2, "claim": "The minimum attendance requirement is 75 percent.", "quote": RAG_75, "attributes": attr_("75 percent")}])
    assert len(claims) == 2 and len(stub.verify_calls) == 2 and all(len(call) == 1 for call in stub.verify_calls)
    from investigations import prompts
    for call in stub.verify_calls:
        messages = prompts.verify_messages(LIVE_Q, call)
        user = messages[1]["content"]
        assert (("80%" in user) != ("75 percent" in user)) and "examination eligibility" not in user                          # one pair, and not the question
        assert "75" not in messages[0]["content"] and "80" not in messages[0]["content"]                                      # the instructions use no figure that a real claim could share


def test_the_model_cannot_rescue_what_the_rules_reject_even_when_it_agrees(stub):
    stub.verify_fn = verdicts_of("supported", "Fine.")
    claims, stats, _ = extract(stub, POLICY_A, RULES_B, question=QUESTION, proposals_=[{"passage": 1, **C3}, {"passage": 2, **C4}])
    assert {r["claim"]: r["reason_code"] for r in stats["rejected_claims"]} == {C3["claim"]: "unsupported_negative", C4["claim"]: "irrelevant_to_question"}
    assert claims == [] and not stub.verify_calls


@pytest.fixture
def two_policy_world(monkeypatch, stub):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as client:
        seed_document("course_materials", "attendance-policy-test.txt", text=APT_TEXT, chunk_size=1500, overlap=10)
        seed_document("research_documents", "rag-test-document.txt", text=RAG_TEXT, chunk_size=1500, overlap=10)
        e = BagOfWordsEmbedder()
        builder.build_indexes(e)
        runtime.set_embedder_override(e)
        yield client


def test_the_75_and_80_claims_reach_the_comparison_and_the_finding_is_qualified(two_policy_world, stub):
    def propose(passages):
        out = []
        for n, p in enumerate(passages, start=1):
            if APT_TEXT in p.text:
                out += [{"passage": n, "claim": "Students must have 80% attendance.", "quote": APT_80, "attributes": attr_("minimum of 80%")}, {"passage": n, **VAGUE_ELIGIBILITY}]
            if RAG_75 in p.text:
                out.append({"passage": n, "claim": "The minimum attendance requirement is 75 percent.", "quote": RAG_75, "attributes": attr_("75 percent")})
        return json.dumps({"claims": out})
    stub.extract_fn = propose
    stub.verify_fn = lambda items: json.dumps({"verdicts": [{"n": i["n"], "verdict": "not_supported", "reason": "Different percentage."} for i in items]})   # the live false objection
    rep = Caller(two_policy_world, make_account("admin")).run(scopes=("course_materials", "research_documents"), question=LIVE_Q).json()["investigation"]["report"]
    by_quote = {c["quote"]: c for c in rep["claims"]}
    assert {APT_80, APT_MED, APT_DOC, APT_APP, APT_ELIG, RAG_75} <= set(by_quote)
    assert not any(r["reason_code"] in ("model_not_supported", "model_contradicted") for r in rep["rejected_claims"])
    ids = {by_quote[APT_80]["claim_id"], by_quote[RAG_75]["claim_id"]}
    found = [f for f in rep["findings"] if ids <= set(f["claim_ids"])]
    assert len(found) == 1
    finding = found[0]
    text = json.dumps({k: finding[k] for k in ("label", "explanation", "summary") if k in finding}).lower()
    assert "verified" not in text and not re.search(r"(?<!not )(?<!no )\b(?:overrides|supersedes|takes precedence|prevails)\b", text)
    assert finding["kind"] in ("genuine_potential_contradiction", "scope_difference", "insufficient_evidence")
    if finding["kind"] == "genuine_potential_contradiction":
        assert "potential" in finding["label"].lower() or "possible" in text or "may" in text
