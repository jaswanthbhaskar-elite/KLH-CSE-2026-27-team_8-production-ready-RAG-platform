"""
Follow-up questions. A short or referring question ("What about lab courses?", "And its fees?") means nothing on its
own, so retrieval would find nothing. For those, the user's previous question(s) in the same conversation are added to the
question text before it enters the normal pipeline.

This is a deterministic rule, not language understanding: no extra model call, no change to retrieval thresholds or
ranking, and the previous ANSWERS are never added (only what the user themselves asked). A follow-up the rule does not
recognise is simply treated as a new question, which is the safe failure. The stored message keeps the user's own words.
"""

from __future__ import annotations

import re

MAX_QUESTION_CHARS = 1000          # the /query limit
MAX_PREVIOUS_CHARS = 300
PREVIOUS_QUESTIONS = 2

_REFERENCE = re.compile(
    r"\b(it|its|it's|that|this|those|these|they|them|their|theirs|he|she|him|her|there|same|above|previous|earlier|"
    r"former|latter|instead|another|else|too)\b",
    re.IGNORECASE,
)
_CONNECTIVE = re.compile(r"^\s*(and|also|but|so|then|or|what about|how about|what if|why not|and what about)\b", re.IGNORECASE)


def is_followup(question: str) -> bool:
    text = question.strip()
    if len(text.split()) <= 3:
        return True
    return bool(_CONNECTIVE.search(text) or _REFERENCE.search(text))


def contextualize(question: str, previous: list[str]) -> str:
    """The question the pipeline should use. Unchanged unless this looks like a follow-up and there is something earlier."""
    earlier = [p.strip() for p in previous if p and p.strip()][-PREVIOUS_QUESTIONS:]
    if not earlier or not is_followup(question):
        return question
    context = " / ".join(p[:MAX_PREVIOUS_CHARS] for p in earlier)
    combined = f"{question} (Follow-up to the earlier question: {context})"
    if len(combined) > MAX_QUESTION_CHARS:
        room = MAX_QUESTION_CHARS - len(question) - len(" (Follow-up to the earlier question: )")
        if room < 20:
            return question
        combined = f"{question} (Follow-up to the earlier question: {context[:room]})"
    return combined
