"""Slice 1: sentence splitting, number/unit/comparator/date normalisation."""

import random
from decimal import Decimal

import pytest

from grounding.text import parse_number_words, parse_values, split_sentences, stem, tokenize


def vals(text):
    return [(v.raw, v.key, v.comparator) for v in parse_values(text) if v.assertable]


# ---- sentence splitting ----------------------------------------------------

def test_offsets_are_exact_on_realistic_text():
    text = ("Attendance Rules\nStudents must keep 75 percent attendance. Dr. Rao approves waivers.\n\n"
            "- Fee: Rs. 5,000\n1. Pass marks are 40.\n  Trailing   ")
    sents = split_sentences(text)
    assert len(sents) >= 5
    for s in sents:
        assert text[s.start:s.end] == s.text
        assert s.text == s.text.strip()


def test_offsets_exact_on_random_text():
    rnd = random.Random(7)
    alphabet = list("abcAB 12.,;:!?\n-()%'\"") + ["Dr.", "Rs.", "e.g.", "No.", "\n\n", "  "]
    for _ in range(300):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 80)))
        prev_end = 0
        for s in split_sentences(text):
            assert text[s.start:s.end] == s.text
            assert s.start >= prev_end  # ordered, non-overlapping
            prev_end = s.end


def test_abbreviation_and_decimal_do_not_split():
    assert [s.text for s in split_sentences("Dr. Rao set it at 5.0 CGPA. Next rule.")] == [
        "Dr. Rao set it at 5.0 CGPA.", "Next rule."]


def test_wrapped_line_is_not_a_heading():
    text = "Students must maintain at least\n75 percent attendance in every course."
    assert len(split_sentences(text)) == 1


def test_wrapped_line_ending_in_a_connector_is_not_a_heading_even_before_a_capital():
    text = "Students must obtain at least\nForty marks in each subject."
    assert [s.text for s in split_sentences(text)] == ["Students must obtain at least\nForty marks in each subject."]
    assert all(not s.heading for s in split_sentences(text))


def test_heading_line_is_flagged():
    sents = split_sentences("For PG students\nAttendance of 80 percent is required.")
    assert [(s.text, s.heading) for s in sents] == [
        ("For PG students", True), ("Attendance of 80 percent is required.", False)]


def test_empty_and_whitespace():
    assert split_sentences("") == []
    assert split_sentences("  \n\n  ") == []


# ---- number words ----------------------------------------------------------

@pytest.mark.parametrize("phrase,expected", [
    ("seventy-five", 75), ("seventy five", 75), ("forty", 40), ("one hundred and twenty", 120),
    ("two thousand", 2000), ("three lakh", 300000), ("nineteen", 19),
])
def test_number_words(phrase, expected):
    assert parse_number_words(phrase) == Decimal(expected)


@pytest.mark.parametrize("phrase", ["twenty thirty", "five six", "hundred", "banana", ""])
def test_invalid_number_words_are_rejected(phrase):
    assert parse_number_words(phrase) is None


# ---- values ------------------------------------------------------------------

@pytest.mark.parametrize("text,key", [
    ("75%", "percent:75"), ("75 percent", "percent:75"), ("75 per cent", "percent:75"),
    ("seventy-five percent", "percent:75"), ("Rs. 5,000", "money:INR:5000"),
    ("INR 1,00,000", "money:INR:100000"), ("₹5000", "money:INR:5000"),
    ("Rs 2 lakh", "money:INR:200000"), ("30 days", "duration:day:30"),
    ("two weeks", "duration:week:2"), ("40 marks", "number:marks:40"),
    ("15 March 2026", "date:2026-03-15"), ("March 15, 2026", "date:2026-03-15"),
    ("2026-03-15", "date:2026-03-15"), ("15/03/2026", "date:2026-03-15"),
])
def test_equivalent_spellings_normalise(text, key):
    got = [v for v in parse_values(f"The value is {text}.") if v.assertable]
    assert [v.key for v in got] == [key]


def test_equivalent_forms_have_equal_keys_and_different_units_do_not():
    a = parse_values("75%")[0].key
    assert a == parse_values("seventy-five percent")[0].key
    assert parse_values("75 days")[0].key != a
    assert parse_values("75 marks")[0].key != parse_values("75 credits")[0].key
    assert parse_values("30 days")[0].key != parse_values("30 working days")[0].key


def test_ambiguous_numeric_date_has_no_key():
    (v,) = [v for v in parse_values("Due 03/04/2026.") if v.assertable]
    assert v.ambiguous and v.key is None


@pytest.mark.parametrize("text", ["Due on 31 February 2026.", "Due on 30/02/2026.", "Due 2026-13-40."])
def test_impossible_dates_are_not_values(text):
    assert vals(text) == []


@pytest.mark.parametrize("text", [
    "See Section 4.2 for details.", "Under clause 3.1.2 of the code.", "Call 9876543210 now.",
    "Class starts at 10:30 am.", "Rule 5 applies to 2nd year students.", "Admission for 2026 batch.",
    "Academic year 2026-27 applies.", "Qualification 10+2 is required.", "One of the students passed.",
])
def test_references_times_ids_are_not_values(text):
    assert vals(text) == []


def test_four_digit_number_after_is_stays_a_number():
    assert vals("The fee is 2000.") == [("2000", "number:-:2000", None)]


def test_lowercase_may_is_a_verb_not_a_month():
    assert all(v.kind != "date" for v in parse_values("Students may 15 times retry."))


@pytest.mark.parametrize("text,cmp", [
    ("At least 75 percent", "ge"), ("Not less than 75 percent", "ge"), ("A minimum of 75 percent", "ge"),
    ("75 percent or more", "ge"), ("75 percent and above", "ge"), ("At most 25 percent", "le"),
    ("Not more than 25 percent", "le"), ("Up to 25 percent", "le"), ("Below 75 percent", "lt"),
    ("Less than 75 percent", "lt"), ("More than 75 percent", "gt"), ("Exactly 75 percent", "eq"),
    ("Attendance 75 percent", None),
])
def test_comparators(text, cmp):
    (v,) = [v for v in parse_values(text) if v.assertable]
    assert v.comparator == cmp


def test_date_only_comparators():
    assert vals("Pay by 15 March 2026.")[0][2] == "le"
    assert vals("Pay before 15 March 2026.")[0][2] == "lt"
    assert vals("Pay after 15 March 2026.")[0][2] == "gt"
    # "by" must not become a comparator for non-dates
    assert vals("Increase by 5 percent.")[0][2] is None


def test_range_is_not_a_scalar():
    (v,) = [v for v in parse_values("Between 65 and 75 percent.") if v.assertable]
    assert v.kind == "range" and v.key == "range:percent:65-75"


def test_parse_values_never_overlap_and_are_sorted():
    rnd = random.Random(3)
    bits = ["75%", "Rs. 5,000", "15 March 2026", "40 marks", "at least", "Section 4.2", "3 days", "10:30 am",
            "and", ",", "seventy five percent", "2026", "x", "5.0", "30/02/2026"]
    for _ in range(300):
        text = " ".join(rnd.choice(bits) for _ in range(rnd.randint(1, 10)))
        vs = parse_values(text)
        for a, b in zip(vs, vs[1:]):
            assert a.end <= b.start
        for v in vs:
            assert text[v.start:v.end] == v.raw


def test_stem_and_tokenize():
    assert stem("marks") == "mark" and stem("fees") == "fee" and stem("attendance") == "attendance"
    assert stem("policies") == "policy" and stem("status") == "status"
    assert [t.text for t in tokenize("B.Tech 75%")] == ["B", ".", "Tech", "75", "%"]
