"""
Which claims may be compared with each other.

A comparison is only meaningful between claims about the same kind of rule on the same subject: 75 percent attendance and 80 percent
of fees paid are both "percent", but they cannot contradict each other. Each claim is typed (threshold, exception, eligibility,
deadline, procedure, applicability, other) and given a topic (attendance, marks, fees...) by fixed rules over its own words and its
quote. Only claims of compatible types with the SAME known topic are compared. Everything else stays in the report as evidence, and
the reason a pair was not compared is recorded.
"""

from __future__ import annotations

import re

from investigations import attributes as attr

COMPARABLE_TYPES = ("threshold", "eligibility", "exception", "deadline", "procedure")
# type pairs that can be compared, besides a type with itself
COMPATIBLE = {frozenset(p) for p in (("threshold", "exception"), ("threshold", "eligibility"), ("eligibility", "exception"))}

TYPE_LABELS = {"threshold": "Numeric requirement", "eligibility": "Eligibility rule", "exception": "Exception or exemption", "deadline": "Deadline or time limit",
               "procedure": "Procedure", "applicability": "Applicability statement", "other": "Other statement"}
TOPIC_LABELS = {"attendance": "attendance", "marks": "marks or grades", "fees": "fees or payments", "credits": "credits", "duration": "duration", "age": "age", "library": "library"}

_TOPICS = (
    ("attendance", re.compile(r"\b(?:attend\w*|absen\w*|present|presence|classes\s+held|condon\w*|shortage|falls?\s+short|medical\s+(?:certificate|grounds?|leave))\b", re.IGNORECASE)),
    ("fees", re.compile(r"\b(?:fees?|fine|fines|dues|payment|tuition|rs\.?|inr|₹|refund)\b", re.IGNORECASE)),
    ("marks", re.compile(r"\b(?:marks?|grades?|cgpa|gpa|sgpa|score|scores|percentile|passing|pass\s+mark)\b", re.IGNORECASE)),
    ("credits", re.compile(r"\bcredits?\b", re.IGNORECASE)),
    ("library", re.compile(r"\b(?:library|books?\s+borrow\w*)\b", re.IGNORECASE)),
    ("duration", re.compile(r"\b(?:duration|number\s+of\s+semesters|years?\s+of\s+study|programme\s+length)\b", re.IGNORECASE)),
    ("age", re.compile(r"\bage\b", re.IGNORECASE)),
)
_EXCEPTION = re.compile(r"\b(?:exempt\w*|except\w*|waive\w*|waiver|condon\w*|relax\w*|unless|special\s+permission|exemption)\b", re.IGNORECASE)
_ELIGIBILITY = re.compile(r"\b(?:eligible|eligibility|ineligible|debar\w*|barred|detain\w*|permitted\s+to\s+(?:appear|sit|take)|allowed\s+to\s+(?:appear|sit|take)|not\s+allowed\s+to)\b", re.IGNORECASE)
_THRESHOLD = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:%|per\s?cent|percent|marks?|credits?|days?|hours?|years?)|at\s+least|at\s+most|minimum|maximum)", re.IGNORECASE)
_DEADLINE = re.compile(r"\b(?:within|before|by|no\s+later\s+than|deadline|last\s+date)\b.{0,40}?\b(?:\d+\s*(?:days?|weeks?|hours?)|\d{1,2}\s+\w+\s+\d{4}|\w+day)\b", re.IGNORECASE)
_PROCEDURE = re.compile(r"\b(?:submit\w*|apply\s+(?:through|for)|forward\w*|approval|approved\s+by|notify|notified|procedure|process|fill\w*|register\w*)\b", re.IGNORECASE)
_APPLICABILITY = re.compile(r"\b(?:apply|applies|applicable|applicability|valid\s+for|governs?|covers?|concerns?)\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d")


def topics_in(text: str | None) -> list[str]:
    """Every known topic the text mentions, in a fixed order."""
    return [name for name, pattern in _TOPICS if pattern.search(text or "")]


def describe(claim: dict) -> dict:
    """{'type', 'topic', 'polarity'} for a claim, from its own words and its quote. Works on claims saved by earlier versions."""
    claim_text, quote = str(claim.get("claim") or ""), str(claim.get("quote") or "")
    attrs = claim.get("attributes") if isinstance(claim.get("attributes"), dict) else {}
    requirement = attr.text_of(attrs, "requirement") or ""
    both = f"{claim_text} {quote}"
    if attr.text_of(attrs, "exceptions") or _EXCEPTION.search(claim_text):
        kind = "exception"
    elif _ELIGIBILITY.search(claim_text) and not _THRESHOLD.search(claim_text):
        kind = "eligibility"
    elif _PROCEDURE.search(claim_text) and not re.search(r"%|per\s?cent|percent|at\s+least|at\s+most|minimum|maximum", claim_text, re.IGNORECASE):
        kind = "procedure"                    # "a certificate must be submitted within 7 days" is a step to follow, not a numeric requirement
    elif _THRESHOLD.search(f"{claim_text} {requirement}") and (_NUMBER.search(claim_text) or requirement):
        kind = "threshold"
    elif _ELIGIBILITY.search(both):
        kind = "eligibility"
    elif _DEADLINE.search(both):
        kind = "deadline"
    elif _PROCEDURE.search(claim_text):
        kind = "procedure"
    elif _APPLICABILITY.search(claim_text):
        kind = "applicability"
    else:
        kind = "other"
    stored = claim.get("topic") if claim.get("topic") in TOPIC_LABELS else None          # set when the claim was accepted (it may come from the heading above the rule)
    topic = stored or next((name for name, pattern in _TOPICS if pattern.search(claim_text)), None) or next((name for name, pattern in _TOPICS if pattern.search(quote)), None)
    return {"type": kind, "topic": topic, "polarity": "negative" if re.search(r"\b(?:not|no|never|cannot|without|ineligible|barred|debarred|prohibit\w*|\w+n't)\b", claim_text, re.IGNORECASE) else "affirmative"}


def comparable(a: dict, b: dict) -> tuple[bool, str | None, str | None]:
    """(ok, reason code, plain-language reason). Both claims must be rules of compatible types about the same known topic."""
    da, db = describe(a), describe(b)
    for d, c in ((da, a), (db, b)):
        if d["type"] not in COMPARABLE_TYPES:
            return False, "not_a_comparable_rule", f"{c['claim_id']} is a {TYPE_LABELS[d['type']].lower()}, not a rule that can conflict with another."
    if da["type"] != db["type"] and frozenset((da["type"], db["type"])) not in COMPATIBLE:
        return False, "different_kinds", f"{a['claim_id']} is a {TYPE_LABELS[da['type']].lower()} and {b['claim_id']} is a {TYPE_LABELS[db['type']].lower()}; they cannot conflict."
    if not da["topic"] or not db["topic"]:
        missing = a["claim_id"] if not da["topic"] else b["claim_id"]
        return False, "topic_unknown", f"The subject of {missing} could not be identified, so it cannot be matched with the other claim."
    if da["topic"] != db["topic"]:
        return False, "different_topics", (f"{a['claim_id']} is about {TOPIC_LABELS[da['topic']]} and {b['claim_id']} is about {TOPIC_LABELS[db['topic']]}, "
                                           "so they are not about the same rule.")
    return True, None, None


def equivalence_key(claim: dict) -> tuple:
    """Two claims with the same key say the same thing about the same rule (same type, topic, direction, figures and stated scope)."""
    d = describe(claim)
    attrs = claim.get("attributes") if isinstance(claim.get("attributes"), dict) else {}
    ops, figures, _ = attr.requirement_parts(attr.text_of(attrs, "requirement") or claim.get("claim"))
    return (d["type"], d["topic"], ops, figures, attr.tokens(attr.text_of(attrs, "population")), attr.tokens(attr.text_of(attrs, "subject")))
