"""
Scope-aware classification. Pure rules: the result follows only from attributes found in the quoted passages.
Same-scope conflict, different course, different cohort, exception, temporal, missing dates, insufficient evidence.
"""

import pytest

from investigations import attributes as attr
from investigations import classify

POP, SUB, CTX = "undergraduate students", "each course", "eligibility for the end semester examination"


def claim(cid, doc="d1", chunk=None, quote="Students need at least 75 percent attendance.", **fields):
    attributes = {f: None for f in attr.FIELDS}
    for name, text in fields.items():
        attributes[name] = {"text": text, "quote_check": "exact_match"}
    if attributes["requirement"] is None:
        match = attr._PERCENT.search(quote)
        if match:
            attributes["requirement"] = {"text": match.group(0), "quote_check": "derived_from_quote"}
    return {"claim_id": cid, "claim": "c", "quote": quote, "document_id": doc, "filename": f"{doc}.pdf", "knowledge_scope": "course_materials",
            "chunk_id": chunk or f"k-{cid}", "page_number": 1, "attributes": attributes}


def test_same_scope_conflicting_requirements_is_a_genuine_potential_contradiction():
    a = claim("C1", "d1", population=POP, subject=SUB, context=CTX, requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population=POP, subject=SUB, context=CTX, requirement="at least 65 percent")
    r = classify.classify_pair(a, b, model_kind="possible_contradiction")
    assert r["kind"] == "genuine_potential_contradiction"
    assert r["confidence"]["level"] == "medium"                                   # no effective dates stated: a version difference cannot be ruled out
    assert any("No matching effective dates" in line for line in r["confidence"]["basis"])
    assert {m["field"] for m in r["missing_context"]} >= {"effective", "authority"}
    assert "75" in r["explanation"] and "65" in r["explanation"]


def test_confidence_is_high_only_when_scope_and_effective_dates_all_match():
    fields = dict(population=POP, subject=SUB, context=CTX, effective="Regulations 2024")
    a = claim("C1", "d1", requirement="at least 75 percent", **fields)
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", requirement="at least 65 percent", **fields)
    assert classify.classify_pair(a, b)["confidence"]["level"] == "high"


def test_different_courses_are_a_scope_difference_not_a_contradiction():
    a = claim("C1", "d1", population="students", subject="Mathematics", requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population="students", subject="Physics laboratory", requirement="at least 65 percent")
    r = classify.classify_pair(a, b, model_kind="possible_contradiction")
    assert r["kind"] == "scope_difference" and r["confidence"]["level"] == "high"    # the two subjects share no words
    assert "course or subject" in r["explanation"].lower()


def test_different_cohorts_are_a_scope_difference_and_wording_only_overlap_is_flagged():
    a = claim("C1", "d1", population="B.Tech students", subject=SUB, requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population="MBA students", subject=SUB, requirement="at least 65 percent")
    r = classify.classify_pair(a, b)
    assert r["kind"] == "scope_difference" and r["confidence"]["level"] == "medium"
    assert any("different wording" in line or "narrower" in line for line in r["confidence"]["basis"])


def test_a_narrower_population_is_never_a_confident_contradiction_nor_a_scope_difference():
    # contract changed deliberately (final upgrade): "students" and "postgraduate students" overlap, so the evidence does not establish different groups
    a = claim("C1", population="students", requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population="postgraduate students", requirement="at least 65 percent")
    r = classify.classify_pair(a, b)
    assert r["kind"] == "insufficient_evidence" and r["confidence"]["level"] == "low" and r["requirement_comparison"]["differ"] is True


def test_general_rule_and_explicit_exception_is_an_exception_relationship():
    exc = "may be exempt from the attendance requirement if they submit a medical certificate"
    a = claim("C1", "d1", population="students", subject=SUB, requirement="at least 75 percent")
    b = claim("C2", "d2", quote=f"Students {exc} and attend at least 65 percent.", population="students", subject=SUB, requirement="at least 65 percent", exceptions=exc, documentation="medical certificate")
    r = classify.classify_pair(a, b, model_kind="possible_exception")
    assert r["kind"] == "exception_relationship" and r["confidence"]["level"] == "high"      # the exception wording is in the quoted sentence
    assert "exception" in r["explanation"].lower()
    assert [row for row in r["matrix"]["rows"] if row["field"] == "documentation"][0]["cells"][1]["text"] == "medical certificate"


def test_a_model_that_says_exception_without_stated_exception_text_gets_no_exception():
    a = claim("C1", "d1", population="students", subject=SUB, requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population="students", subject=SUB, requirement="at least 65 percent")
    r = classify.classify_pair(a, b, model_kind="possible_exception")
    assert r["kind"] == "genuine_potential_contradiction" and r["kind"] != "exception_relationship"


def test_different_stated_effective_years_are_a_temporal_difference():
    a = claim("C1", "d1", population=POP, subject=SUB, requirement="at least 75 percent", effective="Regulations of 2019")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population=POP, subject=SUB, requirement="at least 65 percent", effective="Revised 2024")
    r = classify.classify_pair(a, b, model_kind="possibly_outdated")
    assert r["kind"] == "temporal_difference" and r["confidence"]["level"] == "medium"
    assert any("not established" in line for line in r["confidence"]["basis"])


def test_upload_dates_are_never_used_as_effective_dates():
    a = claim("C1", "d1", population=POP, subject=SUB, requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population=POP, subject=SUB, requirement="at least 65 percent")
    r = classify.classify_pair(a, b, model_kind="possibly_outdated", dates={"d1": "2020-01-01T00:00:00+00:00", "d2": "2026-12-01T00:00:00+00:00"})
    assert r["kind"] != "temporal_difference"                                     # the model suggested "outdated"; no passage states a date
    note = [s for s in r["signals"] if s["code"] == "different_upload_dates"][0]["text"]
    assert "not policy effective dates and were not used" in note
    assert [row for row in r["matrix"]["rows"] if row["field"] == "effective"][0]["cells"] == [None, None]
    assert r["matrix"]["columns"][0]["uploaded_on"] == "2020-01-01"


def test_nothing_stated_about_who_it_applies_to_is_insufficient_evidence():
    a = claim("C1", "d1", requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", requirement="at least 65 percent")
    r = classify.classify_pair(a, b, model_kind="possible_contradiction")
    assert r["kind"] == "insufficient_evidence" and r["confidence"]["level"] == "low"
    assert {m["field"] for m in r["missing_context"]} >= {"population", "subject", "context"}
    assert "neither passage states" in r["explanation"]


def test_a_missing_requirement_or_identical_requirements_cannot_show_a_conflict():
    a = claim("C1", "d1", quote="Students attend classes.", population=POP, subject=SUB)
    b = claim("C2", "d2", population=POP, subject=SUB, requirement="at least 75 percent")
    assert classify.classify_pair(a, b)["kind"] == "insufficient_evidence"
    c = claim("C3", "d3", population=POP, subject=SUB, requirement="at least 75 percent")
    same = classify.classify_pair(b, c, model_kind="possible_contradiction")
    assert same["kind"] == "insufficient_evidence" and "identical" in " ".join(same["confidence"]["basis"])
    assert classify.classify_pair(b, c, model_kind="apparent_agreement")["kind"] == "apparent_agreement"


def test_matrix_shows_requirements_side_by_side_with_sources():
    a = claim("C1", "d1", population=POP, requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", population="postgraduate students", requirement="at least 65 percent")
    m = classify.classify_pair(a, b)["matrix"]
    assert [c["claim_id"] for c in m["columns"]] == ["C1", "C2"] and m["columns"][0]["filename"] == "d1.pdf"
    assert [r["field"] for r in m["rows"]] == list(attr.FIELDS)
    row = {r["field"]: r for r in m["rows"]}
    assert row["requirement"]["relation"] == "different" and row["population"]["relation"] == "different" and row["subject"]["relation"] == "unknown"
    assert row["subject"]["cells"] == [None, None]


def test_supplements_from_another_passage_can_relabel_but_never_strengthen():
    a = claim("C1", "d1", requirement="at least 75 percent")
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", requirement="at least 65 percent")
    assert classify.classify_pair(a, b)["kind"] == "insufficient_evidence"
    donors = {"C1": {"population": {"text": "postgraduate cohort", "claim_id": "C7"}}, "C2": {"population": {"text": "undergraduate cohort", "claim_id": "C8"}}}
    relabelled = classify.classify_pair(a, b, supplements=donors)
    assert relabelled["kind"] == "scope_difference" and "another passage of the same document" in " ".join(relabelled["confidence"]["basis"])
    row = [r for r in relabelled["matrix"]["rows"] if r["field"] == "population"][0]
    assert row["cells"][0]["supplemented_from"] == "C7"
    same = {"C1": {"population": {"text": "students", "claim_id": "C7"}}, "C2": {"population": {"text": "students", "claim_id": "C8"}}}
    assert classify.classify_pair(a, b, supplements=same)["kind"] == "insufficient_evidence"      # a supplemented "same" does not promote


def test_attributes_are_accepted_only_if_found_in_the_passage():
    passage = "Every student must maintain at least 75 percent attendance in each course."
    got = attr.validate({"population": "student", "subject": "Physics", "requirement": "at least 75 percent attendance", "effective": "2024"}, passage, "Every student must maintain at least 75 percent attendance")
    assert got["population"]["text"] == "student" and got["requirement"]["text"] == "at least 75 percent attendance"
    assert got["subject"] is None and got["effective"] is None                      # not in the passage: not stated
    derived = attr.validate({}, passage, "at least 75 percent attendance")
    assert derived["requirement"] == {"text": "at least 75 percent", "quote_check": "derived_from_quote"}      # the direction is kept
    assert attr.validate("not a dict", passage, "x")["population"] is None


@pytest.mark.parametrize("a,b,expected", [
    ("students", "all students", "same"), ("each course", "every course", "same"), ("students", "postgraduate students", "contains"),
    ("Mathematics", "Physics", "different")])
def test_scope_wording_comparison(a, b, expected):
    one, two = {"population": {"text": a}}, {"population": {"text": b}}
    assert attr.relation("population", one, two) == expected


# ------------------------------------------------------------------ requirement direction and qualifiers

def req(text):
    return {"requirement": {"text": text, "quote_check": "exact_match"}}


@pytest.mark.parametrize("a,b,expected", [
    ("minimum attendance 75%", "maximum attendance 75%", "different"),
    ("at least 75%", "at most 75%", "different"),
    ("at least 75%", "below 75%", "different"),
    ("at least 75 percent", "less than 75 percent", "different"),
    ("more than 75 percent", "at least 75 percent", "different"),
    ("minimum 75%", "minimum 80%", "different"),
    ("at least 75%", "minimum of 75%", "same"),
    ("not less than 75 percent", "a minimum of 75 percent", "same"),
    ("no more than 40 percent", "maximum of 40 percent", "same"),
    ("75 percent or more", "at least 75 percent", "same"),
    ("at least 75% attendance", "minimum 75% marks", "different"),
    ("at least 75 percent attendance", "minimum of 75 percent", "same"),             # one side adds detail only
    ("75 percent", "at least 75 percent", "unknown"),                                # no direction on one side: cannot compare
    ("attendance is required", "at least 75 percent", "unknown"),
])
def test_requirements_are_compared_by_direction_figure_and_qualifier(a, b, expected):
    assert attr.relation("requirement", req(a), req(b)) == expected


def test_no_more_than_is_not_read_as_more_than():
    assert attr.requirement_parts("no more than 40 percent")[0] == frozenset({"max"})
    assert attr.requirement_parts("more than 40 percent")[0] == frozenset({"above"})


def test_a_minimum_and_a_maximum_with_the_same_number_are_not_treated_as_the_same_requirement():
    a = claim("C1", "d1", quote="Students need at least 75 percent attendance.", population=POP, subject=SUB, context=CTX)
    b = claim("C2", "d2", quote="Students may attend at most 75 percent of classes.", population=POP, subject=SUB, context=CTX)
    assert a["attributes"]["requirement"]["text"] == "at least 75 percent" and b["attributes"]["requirement"]["text"] == "at most 75 percent"
    r = classify.classify_pair(a, b, model_kind="apparent_agreement")
    assert r["relations"]["requirement"] == "different"
    assert r["kind"] == "genuine_potential_contradiction"
    assert "at least 75 percent" in r["explanation"] and "at most 75 percent" in r["explanation"]


def test_equivalent_wording_is_agreement_and_a_different_figure_still_conflicts():
    same_a = claim("C1", "d1", quote="Students need at least 75 percent attendance.", population=POP, subject=SUB, context=CTX)
    same_b = claim("C2", "d2", quote="A minimum of 75 percent is required.", population=POP, subject=SUB, context=CTX)
    assert classify.classify_pair(same_a, same_b, model_kind="apparent_agreement")["kind"] == "apparent_agreement"
    assert classify.classify_pair(same_a, same_b, model_kind="possible_contradiction")["kind"] == "insufficient_evidence"
    other = claim("C3", "d3", quote="A minimum of 80 percent is required.", population=POP, subject=SUB, context=CTX)
    assert classify.classify_pair(same_a, other)["kind"] == "genuine_potential_contradiction"
    below = claim("C4", "d4", quote="Attendance below 75 percent is not allowed.", population=POP, subject=SUB, context=CTX)
    assert classify.classify_pair(same_a, below)["relations"]["requirement"] == "different"


# ------------------------------------------------------------------ an exception must be tied to the compared rule

GENERAL = dict(population="students", subject=SUB)


def test_an_unrelated_medical_exception_does_not_make_an_exception_relationship():
    exc = "exempt from the laboratory fee if they submit a medical certificate"
    a = claim("C1", "d1", quote="Every student must maintain at least 75 percent attendance in each course.", requirement="at least 75 percent", **GENERAL)
    b = claim("C2", "d2", quote=f"Students {exc}. Hostel residents need at least 65 percent attendance.", requirement="at least 65 percent", exceptions=exc,
              documentation="medical certificate", **GENERAL)
    r = classify.classify_pair(a, b, model_kind="possible_exception")
    assert r["kind"] == "insufficient_evidence" and r["confidence"]["level"] == "low"
    assert "nothing shows that it applies to the other rule" in r["explanation"]
    # the exception is still shown, side by side, so a reviewer can see it
    assert [x for x in r["matrix"]["rows"] if x["field"] == "exceptions"][0]["cells"][1]["text"] == exc


def test_an_explicit_exception_to_a_general_attendance_rule_is_recognised():
    exc = "exempt from the attendance requirement if they submit a medical certificate"
    a = claim("C1", "d1", quote="Every student must maintain at least 75 percent attendance in each course.", requirement="at least 75 percent", **GENERAL)
    b = claim("C2", "d2", quote=f"Students {exc} and attend at least 65 percent.", requirement="at least 65 percent", exceptions=exc, **GENERAL)
    r = classify.classify_pair(a, b)
    assert r["kind"] == "exception_relationship" and r["confidence"]["level"] == "high"
    pointer = "exempt where this requirement does not apply if they submit a medical certificate"      # points back with "this requirement"
    c = claim("C3", "d3", quote=f"Students {pointer}; others attend at least 65 percent.", requirement="at least 65 percent", exceptions=pointer, **GENERAL)
    assert classify.classify_pair(a, c)["kind"] == "exception_relationship"


def test_an_exception_found_in_another_passage_of_the_same_document_does_not_establish_a_relationship():
    exc = "exempt from the attendance requirement if they submit a medical certificate"
    a = claim("C1", "d1", quote="Every student must maintain at least 75 percent attendance in each course.", requirement="at least 75 percent", **GENERAL)
    b = claim("C2", "d2", quote="Students need at least 65 percent attendance.", requirement="at least 65 percent", **GENERAL)
    donors = {"C2": {"exceptions": {"text": exc, "claim_id": "C9"}}}
    r = classify.classify_pair(a, b, supplements=donors)
    assert r["kind"] != "exception_relationship" and r["kind"] == "insufficient_evidence"
    cell = [x for x in r["matrix"]["rows"] if x["field"] == "exceptions"][0]["cells"][1]
    assert cell["text"] == exc and cell["supplemented_from"] == "C9"                  # shown, with where it came from
    # an exception whose words are not in the claim's own quote also cannot be used
    stray = claim("C4", "d4", quote="Students need at least 65 percent attendance.", requirement="at least 65 percent", exceptions=exc, **GENERAL)
    assert classify.classify_pair(a, stray)["kind"] == "insufficient_evidence"


def test_an_unproven_exception_does_not_hide_a_scope_difference():
    exc = "exempt from the laboratory fee if they submit a medical certificate"
    a = claim("C1", "d1", quote="Every student must maintain at least 75 percent attendance.", requirement="at least 75 percent", population="B.Tech students", subject=SUB)
    b = claim("C2", "d2", quote=f"MBA students {exc}; they need at least 65 percent attendance.", requirement="at least 65 percent", exceptions=exc, population="MBA students", subject=SUB)
    assert classify.classify_pair(a, b)["kind"] == "scope_difference"
