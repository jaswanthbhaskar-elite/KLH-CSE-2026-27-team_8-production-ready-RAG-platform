"""
Context attributes of a claim, and how two claims compare on them.

An attribute (who it applies to, which course, which exam context, what is required, exceptions, documentation,
authority, effective date) is accepted ONLY if its words are found in the retrieved passage the claim came from.
Anything the model adds that is not in the passage becomes "not stated". Nothing here uses upload dates, and nothing
here ranks one document's authority above another's: both are shown only when a passage states them.

Comparison is lexical (word overlap), not semantic. "students" and "undergraduate students" are treated as different
populations because one is narrower, and a reviewer is told so. That errs towards "scope difference" and never
towards declaring a conflict.
"""

from __future__ import annotations

import re

FIELDS = ("population", "subject", "context", "requirement", "exceptions", "documentation", "authority", "effective")
LABELS = {
    "population": "Applies to (students / cohort)",
    "subject": "Course or subject",
    "context": "Exam or eligibility context",
    "requirement": "Requirement",
    "exceptions": "Exceptions or exemptions",
    "documentation": "Documents required",
    "authority": "Policy authority",
    "effective": "Effective date or revision",
}
SCOPE_FIELDS = ("population", "subject", "context")
MAX_ATTRIBUTE_CHARS = 160
MIN_ATTRIBUTE_CHARS = 3

_STOP = {"the", "a", "an", "of", "for", "in", "on", "to", "and", "or", "all", "each", "every", "any", "per", "at", "by", "with", "is", "are", "be", "must", "shall", "will", "who"}
_WORD = re.compile(r"[a-z0-9]+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_NUM = r"\d+(?:\.\d+)?\s*(?:%|per\s?cent|percent)"
# Direction words are kept with the figure: "at least 75 percent" and "below 75 percent" are different requirements.
_BEFORE = (r"(?:(?:a\s+)?(?:minimum|maximum|min|max)(?:\s+of)?|at\s+least|at\s+most|no\s+less\s+than|not\s+less\s+than|no\s+more\s+than|not\s+more\s+than|"
           r"not\s+below|not\s+above|not\s+exceeding|up\s+to|more\s+than|less\s+than|fewer\s+than|greater\s+than|exceeding|exactly|below|under|above|over|[≥≤<>]=?)")
_AFTER = r"(?:\s+(?:or\s+(?:more|less|above|below|higher|lower|greater|fewer)))?"
_PERCENT = re.compile(rf"(?:{_BEFORE}\s*)?{_NUM}{_AFTER}", re.IGNORECASE)

# (pattern, operator). Longer and negated phrases come first, and each match is removed so "no more than" is never read as "more than".
_OPERATORS = (
    (r"no\s+less\s+than|not\s+less\s+than|not\s+below|at\s+least|(?:a\s+)?minimum(?:\s+of)?|\bmin\b|≥|>=|or\s+(?:more|above|higher|greater)", "min"),
    (r"no\s+more\s+than|not\s+more\s+than|not\s+above|not\s+exceeding|cannot\s+exceed|at\s+most|up\s+to|(?:a\s+)?maximum(?:\s+of)?|\bmax\b|≤|<=|or\s+(?:less|lower|fewer)", "max"),
    (r"more\s+than|greater\s+than|exceeding|above|over|>", "above"),
    (r"less\s+than|fewer\s+than|below|under|<", "below"),
    (r"exactly|equal\s+to", "exact"),
)
_OPERATOR_WORDS = {"least", "most", "minimum", "maximum", "min", "max", "than", "less", "more", "not", "no", "up", "exceed", "exceeding", "below", "above", "under", "over",
                   "exactly", "equal", "fewer", "greater", "higher", "lower", "cannot", "percent", "cent", "per", "or", "a"}


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def find_text(value: str, passage_text: str, minimum: int = MIN_ATTRIBUTE_CHARS) -> str | None:
    """The attribute as it appears in the passage (original case), or None when the passage does not contain it."""
    wanted = collapse(re.sub(r"<[^>]*>", " ", str(value or "")))
    if len(wanted) < minimum or len(wanted) > MAX_ATTRIBUTE_CHARS:
        return None
    source = collapse(passage_text)
    at = source.find(wanted)
    if at >= 0:
        return source[at:at + len(wanted)]
    lowered = source.lower()
    if len(lowered) == len(source):
        at = lowered.find(wanted.lower())
        if at >= 0:
            return source[at:at + len(wanted)]
    return None


def validate(raw: dict | None, passage_text: str, quote: str) -> dict:
    """The claim's attributes: {field: {"text", "quote_check"} or None}. Never raises, never guesses."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, dict | None] = {}
    for field in FIELDS:
        found = find_text(raw.get(field), passage_text) if raw.get(field) else None
        out[field] = {"text": found, "quote_check": "exact_match"} if found else None
    if field_missing(out, "requirement"):
        match = _PERCENT.search(quote or "")
        if match:
            out["requirement"] = {"text": collapse(match.group(0)), "quote_check": "derived_from_quote"}
    for field, (text, generic) in derive_scope(quote).items():  # who / which course / which examination the quote itself names, when the claim did not say
        if field_missing(out, field):
            out[field] = {"text": text, "quote_check": "derived_from_quote", **({"generic": True} if generic else {})}
    return out


_POPULATION = re.compile(r"\b(?:(?:an?|each|every|all|any)\s+)?(?:(?:undergraduate|postgraduate|graduate|first[- ]year|second[- ]year|third[- ]year|final[- ]year|full[- ]time|part[- ]time|regular|enrolled|registered)\s+)?students?\b", re.IGNORECASE)
_SUBJECT = re.compile(r"\b(?:(?:an?|each|every|any|that|the|this|every)\s+)?(?:course|subject|paper)s?\b", re.IGNORECASE)
_CONTEXT = re.compile(r"\b(?:(?:end|mid|final|supplementary|semester)[- ](?:semester|end|term)?\s*)?(?:examinations?|exams?)\b", re.IGNORECASE)


def derive_scope(quote: str) -> dict[str, tuple[str, bool]]:
    """
    Who, which course and which examination a quote names, taken word for word from the quote itself (never from anywhere else).
    Only wording that is actually in the sentence is returned, so a sentence that names none of them yields nothing.
    Each value is (text, generic). "A student" and "a course" are generic: they are shown, but they do not name a particular group or
    course, so they can neither show that two rules cover the same group nor stop a later passage from supplying the specific one.
    """
    text = collapse(quote)
    found: dict[str, tuple[str, bool]] = {}
    for field, pattern in (("population", _POPULATION), ("subject", _SUBJECT)):
        m = pattern.search(text)
        if m and len(m.group(0).strip()) >= MIN_ATTRIBUTE_CHARS:
            word = m.group(0).strip()
            specific = field == "population" and bool(re.search(r"(?:undergraduate|postgraduate|graduate|year|time|regular|enrolled|registered)", word, re.IGNORECASE))
            found[field] = (word, not specific)
    exam = re.search(r"\b(?:end|mid)[- ]semester\s+examinations?\b|\b(?:supplementary|final)\s+examinations?\b", text, re.IGNORECASE)
    if exam:
        found["context"] = (exam.group(0), False)            # a named examination is specific
    return found


def field_missing(attributes: dict, field: str) -> bool:
    """True when the claim states nothing specific for the field. A merely generic mention ("a student") counts as nothing specific."""
    value = attributes.get(field)
    return not (value and value.get("text") and not value.get("generic"))


def has_text(attributes: dict, field: str) -> bool:
    """True when any wording at all was found for the field, including a generic mention."""
    value = attributes.get(field)
    return bool(value and value.get("text"))


def text_of(attributes: dict, field: str) -> str | None:
    value = attributes.get(field)
    return value["text"] if value and value.get("text") else None


def requirement_parts(text: str | None) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """(directions, figures, qualifiers) of a stated requirement. A direction is min, max, above, below or exact."""
    rest = (text or "").lower()
    ops: set[str] = set()
    for pattern, op in _OPERATORS:
        if re.search(pattern, rest):
            ops.add(op)
            rest = re.sub(pattern, " ", rest)
    quals = frozenset(w for w in tokens(re.sub(r"[\d.,]+", " ", rest)) if w not in _OPERATOR_WORDS)
    return frozenset(ops), frozenset(figures(text)), quals


def figures(text: str | None) -> set[str]:
    return {m.replace(",", "") for m in _NUMBER.findall(text or "")}


def years(text: str | None) -> set[str]:
    return set(_YEAR.findall(text or ""))


def tokens(text: str | None) -> frozenset[str]:
    words = []
    for word in _WORD.findall((text or "").lower()):
        if word in _STOP:
            continue
        words.append(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return frozenset(words)


# Wording that only says "any/each/every one of them", or that an examination is about eligibility, adds no scope of its own.
_QUANTIFIERS = {"a", "an", "all", "each", "every", "any", "the", "that", "this", "these", "those", "such", "given"}
_CONTEXT_FILLER = {"eligibility", "eligible", "qualify", "qualifying", "qualification", "appear", "appearing", "sit", "sitting", "attend", "attending", "take", "taking", "entitled"}
_SYNONYMS = {"exams": "exam", "examinations": "exam", "examination": "exam", "exam": "exam"}


def scope_tokens(field: str, text: str | None) -> frozenset[str]:
    """
    The words that identify a population, course or examination context, with wording that only varies the phrasing removed:
    "each course", "every course" and "a course" are one thing; "exam", "exams" and "examination" are one thing; "eligibility for the
    end semester examination" is the end semester examination. Nothing is added: a word that is not in the text is never supplied.
    """
    words = []
    for word in _WORD.findall((text or "").lower()):
        if word in _STOP or word in _QUANTIFIERS:
            continue
        if field == "context" and word in _CONTEXT_FILLER:
            continue
        word = _SYNONYMS.get(word, word)
        words.append(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return frozenset(words)


def relation(field: str, a: dict, b: dict) -> str:
    """'same' | 'different' | 'unknown' for one field of two claims. Unknown means a passage does not state it."""
    ta, tb = text_of(a, field), text_of(b, field)
    if ta is None or tb is None:
        return "unknown"
    if field in SCOPE_FIELDS:
        pass                                                      # a general mention counts here: it is compared by containment below, never as a specific value
    elif field_missing(a, field) or field_missing(b, field):
        return "unknown"
    if field == "requirement":
        return requirement_relation(ta, tb)
    if field == "effective":
        ya, yb = years(ta), years(tb)
        if not ya or not yb:
            return "unknown"
        return "same" if ya == yb else "different"
    wa, wb = scope_tokens(field, ta), scope_tokens(field, tb)
    if not wa or not wb:
        return "unknown"
    generic_a, generic_b = bool((a.get(field) or {}).get("generic")), bool((b.get(field) or {}).get("generic"))
    if wa == wb:                                                  # the same words, whatever the quantifier ("each", "every", "a", "all")
        return "unknown" if generic_a and generic_b else "same"   # two bare general mentions say nothing about a particular group
    if wa < wb or wb < wa:                                        # one value names the other plus more
        if field == "population":
            return "contains"                                     # a general statement ("a student") and a narrower group ("undergraduate students") overlap: not "different"
        if field == "context":
            return "unknown"                                      # "end-semester examination" inside "eligibility for the end semester examination": wider wording, not another context
        if generic_a or generic_b:
            return "unknown"
    if generic_a or generic_b:
        return "unknown"                                          # a bare general mention cannot show a difference either
    return "different"


def requirement_relation(ta: str, tb: str) -> str:
    """
    Requirements are the same only when their figures, their direction (at least, at most, below...) and their
    qualifiers agree. A missing direction on one side means the comparison cannot be made, so it is "unknown", not "same".
    """
    (oa, fa, qa), (ob, fb, qb) = requirement_parts(ta), requirement_parts(tb)
    if not fa or not fb:
        return "unknown"
    if fa != fb:
        return "different"
    if not oa or not ob:
        return "unknown"
    if oa != ob:
        return "different"
    if qa and qb and not (qa <= qb or qb <= qa):                  # for example attendance vs marks; a subset is only extra detail
        return "different"
    return "same"


def disjoint(field: str, a: dict, b: dict) -> bool:
    """True when two stated values share no word at all (for example two different courses)."""
    return not (scope_tokens(field, text_of(a, field)) & scope_tokens(field, text_of(b, field)))
