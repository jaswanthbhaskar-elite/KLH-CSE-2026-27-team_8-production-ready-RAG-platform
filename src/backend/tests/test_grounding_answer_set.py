"""
Slice 2b measurement set: author-written (synthetic) answers over six evidence sentences.

  correct   plausible correct answers. Most are accepted. Those the validator rejects are listed with the reason
            ("known limitation"): the rules fail closed whenever the answer does not name the relation the way the
            lexicon does, or adds a content word the evidence lacks. That costs recall, never safety.
  wrong     answers that must NEVER be accepted: wrong value, subject, comparator, unit, negation, an invented extra
            claim, an invented sentence, a wrong or missing citation.

The set is small and written by the same author as the rules, so the numbers describe it only; they are not a
measurement of real-world accuracy.
"""

import pytest

from test_grounding_validate import check

OTHER = " The hostel office is open on weekdays."
SEEDS = {
    "attendance": dict(
        ev="Every student must maintain at least 75 percent attendance in each course.",
        q="What is the minimum attendance requirement?",
        correct=["The minimum attendance requirement is 75 percent.",
                 "Students must maintain at least 75% attendance in each course.",
                 "The minimum attendance is 75 percent in each course.",
                 "Every student must maintain at least 75 percent attendance in each course.",
                 "Students need a minimum of 75 percent attendance.",
                 "The required minimum attendance is 75%.",
                 "You must have at least 75 percent attendance."],
        wrong=["The minimum attendance requirement is 80 percent.", "The minimum attendance requirement is 57 percent.",
               "The pass mark is 75 percent.", "The maximum attendance requirement is 75 percent.",
               "Students must maintain more than 75 percent attendance.",
               "Students are not required to maintain 75 percent attendance.",
               "The minimum attendance requirement is 75 days.",
               "The minimum attendance requirement is 75 percent. Defaulters are fined Rs. 500.",
               "Defaulters are fined.", "The minimum attendance requirement is 75 percent and defaulters are expelled."]),
    "tuition": dict(
        ev="The tuition fee is Rs. 45,000 per semester.", q="What is the tuition fee?",
        correct=["The tuition fee is Rs. 45,000 per semester.", "The tuition fee is Rs. 45,000.",
                 "The tuition fee per semester is Rs. 45,000.", "Tuition fee: Rs. 45,000 per semester.",
                 "Students pay a tuition fee of Rs. 45,000 per semester."],
        wrong=["The tuition fee is Rs. 54,000.", "The hostel fee is Rs. 45,000.", "The tuition fee is at most Rs. 45,000.",
               "The tuition fee is $45,000.", "The tuition fee is not Rs. 45,000.", "The tuition fee is 45 percent.",
               "The tuition fee is Rs. 45,000 per semester and is refundable."]),
    "credits": dict(
        ev="The maximum credits per semester is 24.", q="What is the maximum credits per semester?",
        correct=["The maximum credits per semester is 24.", "Students can register for a maximum of 24 credits per semester.",
                 "The maximum is 24 credits per semester."],
        wrong=["The maximum credits per semester is 26.", "The minimum credits per semester is 24.",
               "The maximum credits per semester is at least 24.", "The maximum credits per semester is 24 and overload is allowed."]),
    "loan": dict(
        ev="Library books may be borrowed for 14 days.", q="How long can library books be borrowed?",
        correct=["Library books may be borrowed for 14 days.", "Books can be borrowed for 14 days.",
                 "The library loan period is 14 days."],
        wrong=["Library books may be borrowed for 21 days.", "Library books may be borrowed for 14 weeks.",
               "Library books may not be borrowed for 14 days."]),
    "passmark": dict(
        ev="A student must secure a minimum of 40 percent marks to pass a course.", q="What is the minimum pass mark?",
        correct=["The minimum pass mark is 40 percent.", "A student must secure at least 40 percent marks to pass a course.",
                 "The minimum passing marks is 40 percent."],
        wrong=["The minimum pass mark is 50 percent.", "The minimum attendance is 40 percent.",
               "A student must secure at most 40 percent marks to pass a course."]),
}


def _all(kind):
    return [(name, a) for name, s in SEEDS.items() for a in s[kind]]


def run(name, answer, cited=("c1",), evidence=None):
    s = SEEDS[name]
    return check(answer + " [1]", evidence=evidence or [s["ev"] + OTHER], question=s["q"], cited=cited)


@pytest.mark.parametrize("name,answer", _all("wrong"))
def test_wrong_answers_are_never_accepted(name, answer):
    v = run(name, answer)
    assert not v.accepted, (answer, v.reason, v.detail)


def test_wrong_citations_are_never_accepted():
    for name, s in SEEDS.items():
        evidence = ["The hostel office is open on weekdays.", s["ev"]]
        assert run(name, s["correct"][0], cited=("c1",), evidence=evidence).outcome == "rejected"      # cited the wrong passage
        assert run(name, s["correct"][0], cited=(), evidence=evidence).outcome == "rejected"           # cited nothing


def test_the_correct_answers_accepted_and_the_listed_rejections():
    accepted, rejected = [], []
    for name, answer in _all("correct"):
        v = run(name, answer)
        (accepted if v.accepted else rejected).append((answer, v.reason, v.detail))
    total = len(accepted) + len(rejected)
    # the known, fail-closed rejections of plausible correct answers (a recall cost, not a safety gap)
    assert {r[0] for r in rejected} <= {
        "Students pay a tuition fee of Rs. 45,000 per semester.",          # "pay" is a content word the evidence lacks
        "Books can be borrowed for 14 days.",                              # the relation head ("library books") is not named
        "The library loan period is 14 days.",                             # "loan period" is not in the reviewed lexicon
        "Students can register for a maximum of 24 credits per semester.",   # relation words reordered: not attached
        "The maximum is 24 credits per semester.",                         # the relation head is split from its value
    }, rejected
    assert len(accepted) / total >= 0.7, (len(accepted), total)
    print(f"correct answers accepted: {len(accepted)}/{total}; wrong answers accepted: 0/{len(_all('wrong'))}")
