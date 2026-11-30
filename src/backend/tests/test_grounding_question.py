"""Slice 1: question frame extraction."""

import pytest

from grounding.question import extract_question_frame as qf


def test_incident_questions():
    a = qf("What is the minimum attendance requirement?")
    b = qf("What is the minimum passing score for the university?")
    assert (a.qtype, a.relation_id, a.bound) == ("value", "attendance_minimum", "min")
    assert (b.qtype, b.relation_id) == ("value", "pass_mark")
    assert a.relation_id != b.relation_id  # relation ids are mutually exclusive


@pytest.mark.parametrize("q,qtype", [
    ("Is attendance mandatory?", "yesno"), ("Can I retake an exam?", "yesno"),
    ("How do I apply for revaluation?", "procedure"), ("Who is the vice-chancellor?", "entity"),
    ("What is a credit?", "definition"), ("Tell me about the campus.", "open"),
    ("How much is the examination fee?", "value"), ("When do classes commence?", "value"),
])
def test_question_types(q, qtype):
    assert qf(q).qtype == qtype


def test_generic_words_alone_do_not_resolve_a_relation():
    for q in ["What is the minimum requirement?", "What is the minimum for graduation?", "How much is required?"]:
        f = qf(q)
        assert f.relation_id is None and f.relation_status == "unknown"


def test_two_relations_in_one_question_is_ambiguous():
    f = qf("What is the minimum attendance and passing marks?")
    assert f.relation_status == "ambiguous" and f.relation_id is None
    assert set(f.candidates) == {"attendance_minimum", "pass_mark"}


def test_bound_conflict_is_failed_closed():
    f = qf("What is the maximum attendance requirement?")
    assert f.relation_status == "bound_conflict" and f.relation_id is None


def test_value_type_conflict_is_failed_closed():
    f = qf("When is the minimum attendance?")
    assert f.relation_status == "value_type_conflict" and f.relation_id is None


def test_qualifiers_are_extracted_and_head_words_do_not_count_as_scope():
    assert qf("What is the hostel fee?").qualifiers == frozenset()
    assert qf("What is the hostel fee for B.Tech students?").qualifiers == {"btech"}
    assert qf("What is the minimum attendance for lab courses?").qualifiers == {"lab"}


def test_unrecognised_scope_in_question_is_recorded():
    f = qf("What is the passing percentage required to graduate with honours?")
    assert f.relation_id == "pass_mark" and f.unrecognised_scope
    assert not qf("What are the passing marks?").unrecognised_scope


def test_subject_terms_are_audit_only_and_exclude_stopwords():
    f = qf("What is the minimum attendance requirement for library staff?")
    assert "library" in f.subject_terms and "what" not in f.subject_terms


def test_frame_is_deterministic_and_whitespace_insensitive():
    assert qf("What  is the\nminimum attendance requirement?") == qf("What is the minimum attendance requirement?")
