"""
Task 1 regression tests: a bare value ("75 percent") inherits its relation from the resolved question.

Narrow by design: the question must resolve to exactly one relation, the answer must be one bare value, and exactly one
distinct evidence sentence must support it. Every ordinary check (scope, unit, comparator, negation, conditions,
exceptions, citations, conflicts) still applies. Rule-based structural consistency, not verification of truth.
"""

import pytest

from grounding.lexicon import get_lexicon
from test_grounding_answer_gate import GOOD, Generator, api, ask, ctx, setup  # noqa: F401  (fixtures and helpers)
from test_grounding_validate import ENG, check

Q = "What is the minimum attendance requirement?"
EV = "The minimum attendance requirement for this test document is 75 percent."
ENG_Q = "What is the minimum attendance requirement for engineering students?"


def rejected(answer, reason, detail=None, **kw):
    v = check(answer, **kw)
    assert v.outcome == "rejected", (answer, v.outcome)
    assert v.reason == reason, (v.reason, v.detail)
    if detail:
        assert v.detail == detail, v.detail
    return v


# ---------------------------------------------------------------- the reported case

@pytest.mark.parametrize("answer", ["75 percent", "75 percent.", "75%", "At least 75 percent.", "75 percent [1]"])
def test_a_correct_bare_value_is_accepted(answer):
    v = check(answer, evidence=EV, question=Q)
    assert v.accepted, (v.reason, v.detail)
    assert v.level == "slot_consistent" and v.counts["value_only"] == 1 and v.counts["claims_ok"] == 1
    (i, a, b), = v.supports
    assert EV[a:b] == EV                                   # supported by the exact evidence sentence


def test_a_wrong_bare_value_is_rejected():
    rejected("80 percent", "claim_unsupported", "number_not_in_evidence", evidence=EV, question=Q)


def test_a_value_present_in_the_evidence_for_another_relation_is_rejected():
    ev = EV + " The pass mark is 40 percent."
    rejected("40 percent", "claim_unsupported", "value_mismatch", evidence=ev, question=Q)


def test_the_passing_score_question_with_an_attendance_value_is_rejected():
    rejected("75 percent", "claim_unsupported", "relation_mismatch", evidence=EV,
             question="What is the minimum passing score?")


# ---------------------------------------------------------------- the relation must come from an unambiguous question

def test_nothing_is_inherited_when_the_question_names_no_relation():
    rejected("75 percent", "claim_unresolved", "relation_not_identified", evidence=EV, question="What is the minimum requirement?")


def test_nothing_is_inherited_for_non_value_questions():
    rejected("75 percent", "claim_unresolved", evidence=EV, question="Explain the attendance policy")


def test_only_a_bare_value_inherits():
    rejected("Defaulters 75 percent", "claim_unresolved", evidence=EV, question=Q)
    rejected("75 percent in labs", "claim_unresolved", evidence=EV, question=Q)


def test_two_values_in_one_answer_do_not_inherit():
    rejected("75 percent or 80 percent", "claim_unsupported", evidence=EV, question=Q)


def test_a_value_of_the_wrong_type_is_rejected():
    rejected("75 days", "claim_unsupported", evidence=EV, question=Q)
    rejected("Rs. 75", "claim_unsupported", evidence=EV, question=Q)


def test_a_value_type_the_relation_cannot_answer_does_not_inherit_even_when_it_is_in_the_evidence():
    ev = EV + " The late fee is Rs. 75 per day."
    rejected("Rs. 75", "claim_unresolved", "relation_not_identified", evidence=ev, question=Q)


def test_a_negated_bare_value_is_rejected():
    rejected("Not 75 percent", "claim_unresolved", evidence=EV, question=Q)


@pytest.mark.parametrize("answer", ["At most 75 percent", "More than 75 percent", "Less than 75 percent"])
def test_the_comparator_is_still_checked(answer):
    assert check(answer, evidence=EV, question=Q).outcome == "rejected"


# ---------------------------------------------------------------- exactly one supporting evidence sentence; conflicts

def test_conflicting_evidence_is_rejected_for_every_bare_value():
    ev = "Students must maintain at least 75 percent attendance. Students must maintain at least 80 percent attendance."
    for answer in ("75 percent", "80 percent"):
        v = rejected(answer, "claim_unsupported", "conflicting_evidence", evidence=ev, question=Q)
        assert v.counts["claims_ok"] == 0


def test_two_distinct_supporting_sentences_are_ambiguous_and_rejected():
    ev = "The minimum attendance requirement is 75 percent. Students must maintain at least 75 percent attendance."
    rejected("75 percent", "claim_unresolved", "value_only_ambiguous", evidence=ev, question=Q)


def test_the_same_sentence_repeated_in_two_chunks_is_one_supporting_sentence():
    assert check("75 percent", evidence=[EV, EV], question=Q, cited=("c1",)).accepted


# ---------------------------------------------------------------- citations

def test_a_bare_value_cited_to_the_wrong_passage_is_rejected():
    other = "The hostel office is open on weekdays."
    v = rejected("75 percent", "citation_mismatch", evidence=[other, EV], question=Q, cited=("c1",))
    assert v.detail in ("no_cited_passage_supports_answer", "claim_not_in_cited_passage")
    assert check("75 percent", evidence=[other, EV], question=Q, cited=("c2",)).accepted


def test_a_bare_value_with_no_citation_is_rejected():
    rejected("75 percent", "citation_mismatch", "no_citation", evidence=EV, question=Q, cited=())


# ---------------------------------------------------------------- scope, conditions, exceptions

def test_a_narrower_rule_cannot_answer_a_general_question_with_a_bare_value():
    ev = "For engineering students, the minimum attendance requirement is 75 percent."
    rejected("75 percent", "claim_unsupported", "scope_narrower", evidence=ev, question=Q)


def test_an_unknown_group_rule_is_never_taken_as_general():
    ev = "Pharmacy students must maintain at least 75 percent attendance."
    rejected("75 percent", "claim_unsupported", "scope_unrecognised_fact", evidence=ev, question=Q)


def test_a_question_naming_an_unknown_group_gets_no_inherited_answer():
    rejected("75 percent", "claim_unresolved", "relation_not_identified", evidence=EV,
             question="What is the minimum attendance requirement for pharmacy students?")


def test_the_bare_value_is_read_in_the_scope_the_question_asked():
    ev = "Every student must maintain at least 75 percent attendance. " + ENG
    rejected("75 percent", "claim_unsupported", "value_mismatch", evidence=ev, question=ENG_Q)   # the engineering rule applies
    v = check("80 percent", evidence=ev, question=ENG_Q)
    assert v.accepted and v.flags["general_rule"] is False


def test_a_general_rule_for_a_subgroup_is_flagged():
    v = check("75 percent", evidence=EV, question=ENG_Q)
    assert v.accepted and v.flags["general_rule"] is True


def test_a_scope_exception_must_still_be_mentioned():
    ev = "Every student must maintain at least 75 percent attendance. " + ENG
    rejected("75 percent", "exception_omitted", evidence=ev, question=Q)
    assert check("75 percent. For engineering students, the minimum attendance is 80 percent.", evidence=ev, question=Q).accepted


def test_a_condition_must_still_be_mentioned():
    ev = "Students must maintain at least 75 percent attendance unless they are on approved medical leave."
    rejected("75 percent", "condition_omitted", evidence=ev, question=Q)
    # a bare value with words attached is not a bare value: the full sentence, word for word, is what is accepted
    assert check("Students must maintain at least 75 percent attendance unless they are on approved medical leave.",
                 evidence=ev, question=Q).accepted
    rejected("75 percent unless they are on approved medical leave.", "claim_unresolved", evidence=ev, question=Q)


# ---------------------------------------------------------------- the document self-reference rule it relies on

@pytest.mark.parametrize("phrase", ["for this test document", "for this policy", "in the above document",
                                    "for the following section"])
def test_a_reference_to_the_document_itself_is_not_a_group(phrase):
    assert get_lexicon().unrecognised_scope(f"The minimum attendance {phrase} is 75 percent.") == ()


@pytest.mark.parametrize("phrase", ["for the Pharmacy handbook", "for test students", "for this test course",
                                    "for the Dental regulations", "for lateral entry residents"])
def test_a_group_named_inside_a_phrase_still_fails_closed(phrase):
    assert get_lexicon().unrecognised_scope(f"The minimum attendance {phrase} is 75 percent.")


# ---------------------------------------------------------------- through /query

def test_shadow_logs_the_bare_value_and_changes_nothing(api, monkeypatch, audit_log):
    gen = setup(monkeypatch, None, Generator("75 percent"), text=EV)
    body = ask(api).json()
    assert body["status"] == "answered" and body["answer"] == "75 percent" and gen.calls == 1
    c = ctx(audit_log)
    assert c["grounding_mode"] == "shadow" and c["grounding_action"] == "passthrough"
    assert c["grounding_val_outcome"] == "accepted" and c["grounding_val_value_only"] == 1


def test_enforce_serves_the_bare_value_with_the_exact_citation(api, monkeypatch):
    setup(monkeypatch, "enforce", Generator("75 percent"), text=EV)
    body = ask(api).json()
    assert body["status"] == "answered" and body["answer"] == "75 percent"
    assert [c["excerpt"] for c in body["citations"]] == [EV]


def test_enforce_withholds_a_wrong_bare_value(api, monkeypatch, audit_log):
    setup(monkeypatch, "enforce", Generator("80 percent"), text=EV)
    body = ask(api).json()
    assert body["status"] == "needs_review" and body["error_code"] == "unsupported_answer"
    assert ctx(audit_log)["grounding_val_reason"] == "claim_unsupported"
