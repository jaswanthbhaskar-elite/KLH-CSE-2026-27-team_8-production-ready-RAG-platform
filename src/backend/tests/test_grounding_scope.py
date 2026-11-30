"""
Slice 2a: scope handling (the two reproduced issues, D1, D3, D5).

These are rule-based structural consistency checks on explicit scope words. They do not understand the documents
and do not verify that any statement is true. No university hierarchy is assumed: B.Tech is NOT treated as a kind
of engineering, and PG is NOT treated as a kind of anything, unless scope_hierarchy.json confirms it.
"""

import pytest

from grounding.facts import extract_document_facts
from grounding.lexicon import get_lexicon, load_lexicon_from
from grounding.match import assess
from grounding.question import extract_question_frame

GENERAL = "Every student must maintain at least 75 percent attendance in each course."
ENG_ONLY = "For engineering students, the minimum attendance is 80 percent."
GENERAL_Q = "What is the minimum attendance requirement?"
ENG_Q = "What is the minimum attendance requirement for engineering students?"


def run(q, text, lex=None):
    lex = lex or get_lexicon()
    return assess(extract_question_frame(q, lex), extract_document_facts(text, lex), lex)


# ---- the two reproduced issues -------------------------------------------------------------------------------

def test_issue_1_general_question_rejects_engineering_only_evidence():
    a = run(GENERAL_Q, ENG_ONLY)
    assert a.status == "unsupported" and a.reasons[0] == "scope_narrower" and not a.supporting


def test_issue_2_engineering_question_accepts_engineering_evidence():
    a = run(ENG_Q, ENG_ONLY)
    assert a.status == "slot_consistent" and a.answer_scope == "exact"
    assert [f.value.key for f in a.supporting] == ["percent:80"]


# ---- the scope matrix: documents x questions ------------------------------------------------------------------

@pytest.mark.parametrize("doc,question,status,scope_label", [
    (GENERAL, GENERAL_Q, "slot_consistent", "exact"),
    (GENERAL, ENG_Q, "slot_consistent", "general_rule"),                                    # D1
    (GENERAL, "What is the minimum attendance requirement for PG students?", "slot_consistent", "general_rule"),
    (ENG_ONLY, GENERAL_Q, "unsupported", None),
    (ENG_ONLY, ENG_Q, "slot_consistent", "exact"),
    (ENG_ONLY, "What is the minimum attendance requirement for MBA students?", "unsupported", None),
    (ENG_ONLY, "What is the minimum attendance requirement for B.Tech students?", "unsupported", None),   # D3: no assumed mapping
    ("For MBA students, the minimum attendance is 80 percent.", ENG_Q, "unsupported", None),
    (GENERAL + " " + ENG_ONLY, ENG_Q, "slot_consistent", "exact"),
    (GENERAL + " " + ENG_ONLY, GENERAL_Q, "slot_consistent", "exact"),
])
def test_scope_matrix(doc, question, status, scope_label):
    a = run(question, doc)
    assert a.status == status
    if scope_label:
        assert a.answer_scope == scope_label


def test_most_specific_applicable_fact_wins_and_the_general_value_is_not_used_for_it():
    a = run(ENG_Q, GENERAL + " " + ENG_ONLY)
    assert [f.value.key for f in a.supporting] == ["percent:80"]


def test_general_question_with_a_narrower_exception_answers_general_and_flags_the_exception():
    a = run(GENERAL_Q, GENERAL + " " + ENG_ONLY)
    assert a.status == "slot_consistent" and [f.value.key for f in a.supporting] == ["percent:75"]
    assert a.has_scope_exceptions and [f.value.key for f in a.exceptions] == ["percent:80"]


def test_general_rule_for_a_subgroup_is_labelled_general_rule():          # D1
    a = run(ENG_Q, GENERAL)
    assert a.answer_scope == "general_rule" and a.status == "slot_consistent"


def test_general_rule_with_an_unconfirmed_other_group_value_is_flagged():
    a = run("What is the minimum attendance requirement for B.Tech students?", GENERAL + " " + ENG_ONLY)
    assert a.status == "slot_consistent" and a.answer_scope == "general_rule" and a.has_scope_exceptions


# ---- D3: unknown cohorts fail closed --------------------------------------------------------------------------

def test_unknown_cohort_in_a_fact_is_never_a_general_fact():
    a = run(GENERAL_Q, "Pharmacy students must maintain at least 80 percent attendance.")
    assert a.status == "unsupported" and a.reasons[0] == "scope_unrecognised_fact"


def test_unknown_cohort_in_a_prepositional_fact_is_never_a_general_fact():
    a = run(GENERAL_Q, "For pharmacy students, the minimum attendance is 80 percent.")
    assert a.status == "unsupported"


def test_unknown_cohort_in_the_question_fails_closed():
    a = run("What is the minimum attendance requirement for pharmacy students?", GENERAL)
    assert a.status == "unsupported" and a.reasons == ("scope_unrecognised_question",)


def test_unknown_cohort_fact_is_reported_as_an_exception_when_a_general_fact_answers():
    a = run(GENERAL_Q, GENERAL + " Pharmacy students must maintain at least 80 percent attendance.")
    assert a.status == "slot_consistent" and [f.value.key for f in a.supporting] == ["percent:75"]
    assert a.has_scope_exceptions


@pytest.mark.parametrize("text", [
    "Doctoral scholars must maintain at least 80 percent attendance.",
    "Lateral entry candidates must maintain at least 80 percent attendance.",
    "Hostel residents must maintain at least 80 percent attendance.",
])
def test_subject_position_cohorts_are_detected(text):
    a = run(GENERAL_Q, text)
    assert a.status == "unsupported"


def test_plain_generic_subjects_are_still_general():
    for text in ("All students must maintain at least 75 percent attendance.",
                 "Every student must maintain at least 75 percent attendance.",
                 "Students must maintain at least 75 percent attendance."):
        assert run(GENERAL_Q, text).status == "slot_consistent", text


# ---- hierarchy: only explicitly confirmed mappings ------------------------------------------------------------

import json  # noqa: E402

from grounding import lexicon as _lexmod  # noqa: E402


def _lexicon_with(entries):
    data = json.loads(_lexmod._DATA.read_text(encoding="utf-8"))
    return load_lexicon_from(data, {"version": 1, "confirmed_implications": entries})


def _entry(**kw):
    base = {"narrower": "btech", "broader": "engineering", "confirmed_by": "Registrar", "confirmed_on": "2026-11-26"}
    base.update(kw)
    return base


def test_shipped_hierarchy_is_empty_so_nothing_is_assumed():
    shipped = json.loads(_lexmod._HIERARCHY.read_text(encoding="utf-8"))
    assert shipped["confirmed_implications"] == []
    lex = get_lexicon()
    for t in lex.scope_tags:
        assert lex.closure({t.tag}) == frozenset({t.tag})


@pytest.mark.parametrize("bad", [
    {"confirmed_by": ""}, {"confirmed_on": "yesterday"}, {"confirmed_on": ""}, {"broader": "nonsense"},
    {"narrower": "nonsense"}, {"broader": "btech"},
])
def test_unconfirmed_or_malformed_entries_are_rejected(bad):
    with pytest.raises(ValueError):
        _lexicon_with([_entry(**bad)])


def test_missing_confirmation_fields_are_rejected():
    e = _entry()
    del e["confirmed_by"]
    with pytest.raises(ValueError):
        _lexicon_with([e])


def test_cycles_are_rejected():
    with pytest.raises(ValueError):
        _lexicon_with([_entry(), _entry(narrower="engineering", broader="btech")])


def test_a_confirmed_mapping_changes_the_closure_and_the_answer():
    lex = _lexicon_with([_entry()])
    assert lex.closure({"btech"}) == frozenset({"btech", "engineering"})
    q = "What is the minimum attendance requirement for B.Tech students?"
    assert run(q, ENG_ONLY).status == "unsupported"                       # without the mapping (D3)
    a = run(q, ENG_ONLY, lex)
    assert a.status == "slot_consistent" and a.answer_scope == "general_rule"   # engineering rule applies to B.Tech


# ---- D5: equal-specificity conflicts -------------------------------------------------------------------------

def test_equal_specificity_conflict_is_reported_and_nothing_is_chosen():
    a = run(GENERAL_Q, "Students must maintain at least 75 percent attendance. Students must maintain at least 80 percent attendance.")
    assert a.status == "conflict" and a.reasons == ("conflicting_evidence",) and not a.supporting
    assert len(a.conflicts) == 2


def test_conflict_between_two_scoped_facts_of_the_asked_group():
    a = run(ENG_Q, ENG_ONLY + " For engineering students, the minimum attendance is 70 percent.")
    assert a.status == "conflict"


def test_same_value_twice_is_not_a_conflict():
    a = run(GENERAL_Q, GENERAL + " Students must maintain at least 75 percent attendance.")
    assert a.status == "slot_consistent"


def test_different_specificity_is_not_a_conflict():
    assert run(ENG_Q, GENERAL + " " + ENG_ONLY).status == "slot_consistent"
