"""
Sentence splitting (with exact character offsets), tokenising, and
number / unit / comparator / date normalisation.

Everything is deterministic, offline and conservative: when a piece of text
is ambiguous (for example 03/04/2026) the parsed value is flagged
`ambiguous` and gets no canonical key, so it can never be "equal" to
anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional

# ---------------------------------------------------------------------------
# Sentence splitting
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sentence:
    start: int  # offset into the ORIGINAL text
    end: int
    text: str  # always == original[start:end]
    heading: bool = False  # a short title-like line that was cut from the next line


# Never end a sentence after these (compared lower-case, without the dot).
_NEVER_END = {
    "dr", "prof", "mr", "mrs", "ms", "sr", "jr", "st", "vs", "viz", "cf",
    "sec", "fig", "approx", "dept", "univ", "rs", "inr", "ph.d", "e.g",
    "i.e", "w.e.f", "wef", "min", "max", "ca", "est", "vol", "ed",
}
_BOUNDARY_RE = re.compile(r"""[.!?]+["')\]]*\s+(?=["'(\[]?[A-Z0-9])""")
_LIST_MARKER_BEFORE = re.compile(r"^\s*(?:\d{1,3}|[A-Za-z]|[ivxIVX]{1,4})$")
_BULLET_RE = re.compile(r"^\s*(?:[-*•●]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])\s+")
_TERMINAL = ".!?;,:"
_CONNECTORS = {"a", "an", "the", "of", "at", "to", "in", "on", "for", "and", "or", "with", "by", "than",
               "that", "is", "are", "be", "as", "from", "per", "least", "most", "not", "no", "if", "but"}


def _lines(text: str):
    pos = 0
    for raw in text.split("\n"):
        yield pos, pos + len(raw), raw
        pos += len(raw) + 1


def _blocks(text: str) -> list[tuple[int, int]]:
    """Group lines into blocks that may contain several sentences.

    A block ends at a blank line, before a bullet/numbered line, and after a
    short heading-like line (<= 8 words, no terminal punctuation) that is
    followed by a line starting with a capital or digit. This is a heuristic:
    a short wrapped line can be mistaken for a heading (documented).
    """
    blocks: list[tuple[int, int]] = []
    heading_blocks: set[int] = set()
    cur_s: Optional[int] = None
    cur_e = 0
    lines = list(_lines(text))
    for i, (s, e, raw) in enumerate(lines):
        stripped = raw.strip()
        if not stripped:
            if cur_s is not None:
                blocks.append((cur_s, cur_e))
                cur_s = None
            continue
        ls = s + (len(raw) - len(raw.lstrip()))
        le = s + len(raw.rstrip())
        if cur_s is not None and _BULLET_RE.match(raw):
            blocks.append((cur_s, cur_e))
            cur_s = None
        if cur_s is None:
            cur_s = ls
        cur_e = le
        nxt = lines[i + 1][2].strip() if i + 1 < len(lines) else ""
        words = stripped.split()
        heading_like = (
            len(words) <= 8
            and stripped[-1] not in _TERMINAL
            and nxt
            and nxt[0].isupper()
            and words[-1].lower() not in _CONNECTORS
        )
        if heading_like:
            blocks.append((cur_s, cur_e))
            heading_blocks.add(cur_s)
            cur_s = None
    if cur_s is not None:
        blocks.append((cur_s, cur_e))
    _blocks.last_headings = heading_blocks  # read by split_sentences
    return blocks


def _prev_word(text: str, idx: int) -> str:
    j = idx
    while j > 0 and not text[j - 1].isspace():
        j -= 1
    return text[j:idx].strip("([\"'").rstrip(".").lower()


def split_sentences(text: str) -> list[Sentence]:
    """Split `text` into sentences; each Sentence.text == text[start:end]."""
    out: list[Sentence] = []
    blocks = _blocks(text)
    headings = getattr(_blocks, "last_headings", set())
    for bs, be in blocks:
        block = text[bs:be]
        cut_from = 0
        for m in _BOUNDARY_RE.finditer(block):
            dot_at = m.start()
            token_end = m.start() + 1
            prev = _prev_word(block, dot_at + 1)
            before = block[cut_from:dot_at]
            if block[dot_at] == "." and block[m.start(): m.start() + 1] == ".":
                # "No. 5" style and known abbreviations never end a sentence.
                if prev in _NEVER_END:
                    continue
                if prev == "no" and block[m.end(): m.end() + 1].isdigit():
                    continue
                if _LIST_MARKER_BEFORE.match(before) and len(before.strip()) <= 3:
                    continue
                # single capital initial: "A. P. J. Abdul Kalam"
                if re.fullmatch(r"[A-Z]", prev.upper()) and len(prev) == 1 and before.strip()[-1:].isupper() and len(before.split()[-1] if before.split() else "") == 1:
                    continue
            end = m.start() + len(m.group(0).rstrip())
            seg = block[cut_from:end]
            out.extend(_emit(seg, bs + cut_from))
            cut_from = m.end()
        out.extend(_emit(block[cut_from:], bs + cut_from, bs in headings and cut_from == 0))
    return out


def _emit(seg: str, base: int, heading: bool = False) -> list[Sentence]:
    s = len(seg) - len(seg.lstrip())
    e = len(seg.rstrip())
    if e <= s:
        return []
    return [Sentence(base + s, base + e, seg[s:e], heading)]


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?|\d+(?:[.,]\d+)*|[^\sA-Za-z\d]")


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int
    kind: str  # "word" | "num" | "punct"

    @property
    def lower(self) -> str:
        return self.text.lower()

    @property
    def stem(self) -> str:
        return stem(self.text) if self.kind == "word" else self.text


def stem(word: str) -> str:
    """Tiny plural stripper: marks->mark, fees->fee, credits->credit."""
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith("sses"):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def tokenize(text: str) -> list[Token]:
    toks = []
    for m in _TOKEN_RE.finditer(text):
        t = m.group(0)
        kind = "word" if t[0].isalpha() else ("num" if t[0].isdigit() else "punct")
        toks.append(Token(t, m.start(), m.end(), kind))
    return toks


# ---------------------------------------------------------------------------
# Number words
# ---------------------------------------------------------------------------

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000,
           "lac": 100000, "crore": 10000000, "crores": 10000000,
           "million": 1000000}
_NW = "|".join(sorted([*_UNITS, *_TENS, *_SCALES], key=len, reverse=True))
_NUMWORD_RE = re.compile(
    rf"(?<![A-Za-z])(?:{_NW})(?:(?:[\s-]+(?:and\s+)?)(?:{_NW}))*(?![A-Za-z])",
    re.IGNORECASE,
)


def parse_number_words(phrase: str) -> Optional[Decimal]:
    """'seventy-five' -> 75, 'one hundred and twenty' -> 120; None if invalid."""
    words = [w for w in re.split(r"[\s-]+", phrase.lower().strip()) if w and w != "and"]
    if not words:
        return None
    total = 0
    current = 0
    last_kind = None
    for w in words:
        if w in _UNITS:
            if last_kind in ("unit",):
                return None
            if last_kind == "tens" and _UNITS[w] >= 10:
                return None
            current += _UNITS[w]
            last_kind = "unit"
        elif w in _TENS:
            if last_kind in ("unit", "tens"):
                return None
            current += _TENS[w]
            last_kind = "tens"
        elif w in _SCALES:
            scale = _SCALES[w]
            if scale == 100:
                if current == 0:
                    return None
                current *= 100
                last_kind = "hundred"
            else:
                if current == 0 and total == 0:
                    return None
                total += (current or 1) * scale
                current = 0
                last_kind = "scale"
        else:
            return None
    return Decimal(total + current)


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Value:
    start: int
    end: int
    raw: str
    kind: str  # percent|money|duration|date|number|ratio|range|time|year|ref
    amount: Optional[Decimal] = None
    unit: Optional[str] = None  # canonical: marks, credit, cgpa, day, INR, ...
    iso: Optional[str] = None  # dates only
    comparator: Optional[str] = None  # ge gt le lt eq
    cmp_start: Optional[int] = None  # char span of the comparator phrase
    cmp_end: Optional[int] = None
    ambiguous: bool = False
    hi: Optional[Decimal] = None  # range upper bound / ratio denominator
    unit_start: Optional[int] = None  # char span of the unit words, if any
    unit_end: Optional[int] = None

    @property
    def assertable(self) -> bool:
        """Can this value be the value of a fact? refs/times/years cannot."""
        return self.kind in ("percent", "money", "duration", "date", "number", "ratio", "range")

    @property
    def key(self) -> Optional[str]:
        """Canonical identity used for equality; None if not comparable."""
        if self.ambiguous or not self.assertable:
            return None
        if self.kind == "date":
            return f"date:{self.iso}" if self.iso else None
        if self.kind == "range":
            return f"range:{self.unit or '-'}:{_fmt(self.amount)}-{_fmt(self.hi)}"
        if self.kind == "ratio":
            return f"ratio:{_fmt(self.amount)}/{_fmt(self.hi)}"
        if self.amount is None:
            return None
        if self.kind == "percent":
            return f"percent:{_fmt(self.amount)}"
        if self.kind == "money":
            return f"money:{self.unit}:{_fmt(self.amount)}"
        if self.kind == "duration":
            return f"duration:{self.unit}:{_fmt(self.amount)}"
        return f"number:{self.unit or '-'}:{_fmt(self.amount)}"


def _fmt(d: Optional[Decimal]) -> str:
    if d is None:
        return "?"
    return format(d.normalize(), "f")


def _dec(s: str) -> Optional[Decimal]:
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
_ORD = r"(?:st|nd|rd|th)"
_DOT = r"(?:\.(?=\s*\d))?"

_DATE_ISO = re.compile(r"(?<![\w/.-])(\d{4})-(\d{2})-(\d{2})(?![\w])")
_DATE_NUM = re.compile(r"(?<![\w/.-])(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?![\w])")
_DATE_DMY = re.compile(
    rf"(?<![\w])(\d{{1,2}}){_ORD}?\s+(?:of\s+)?({_MON}){_DOT}(?:\s*,?\s*(\d{{4}}))?(?![\w])", re.I)
_DATE_MDY = re.compile(
    rf"(?<![\w])({_MON}){_DOT}\s+(\d{{1,2}}){_ORD}?(?:\s*,\s*|\s+)(\d{{4}})(?![\w])", re.I)
_DATE_MD = re.compile(
    rf"(?<![\w])({_MON}){_DOT}\s+(\d{{1,2}}){_ORD}?(?![\w])(?!\s*,?\s*\d{{4}})", re.I)
_DATE_MY = re.compile(rf"(?<![\w])({_MON}){_DOT}\s*,?\s*(\d{{4}})(?![\w])", re.I)


def _valid_day(month: int, day: int, year: Optional[int] = None) -> bool:
    if not (1 <= month <= 12 and 1 <= day <= _DAYS_IN_MONTH[month - 1]):
        return False
    if month == 2 and day == 29 and year is not None:
        leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        return leap
    return True


def _month_ok(tok: str) -> bool:
    # "may"/"march" as ordinary words are lower-case; real dates are capitalised
    return not (tok.lower() in ("may", "march") and not tok[0].isupper())


_NUM = r"(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_SCALE_AFTER = r"(?:\s*(lakhs?|lacs?|crores?|million))?"
_SCALE_MULT = {"lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5,
               "crore": 10**7, "crores": 10**7, "million": 10**6}

_PERCENT = re.compile(rf"(?<![\w.,])({_NUM})\s*(%|per\s?cent\b|percent\b)", re.I)
_MONEY_PRE = re.compile(
    rf"(?<![\w])(?:(₹)|(rs\.?|inr|rupees?)|(\$|us\$|usd))\s*({_NUM}){_SCALE_AFTER}(?:\s*/-)?", re.I)
_MONEY_POST = re.compile(
    rf"(?<![\w.,])({_NUM}){_SCALE_AFTER}\s*(?:(rupees?|inr|rs\b\.?)|(dollars?|usd)|(/-))", re.I)
_DURATION = re.compile(
    rf"(?<![\w.,])({_NUM})\s*(?:-\s*)?(working\s+days?|calendar\s+days?|academic\s+days?|days?|weeks?|months?|years?|hours?|minutes?)(?![A-Za-z])", re.I)
_RATIO = re.compile(r"(?<![\w.,])(\d+(?:\.\d+)?)\s*(?:out\s+of|/)\s*(\d+(?:\.\d+)?)(?![\w/])", re.I)
_RANGE = re.compile(
    rf"(?<![\w.,])({_NUM})\s*(?:-|–|to)\s*({_NUM})\s*(%|per\s?cent\b|percent\b|marks?\b|days?\b|weeks?\b|months?\b|years?\b|credits?\b)?", re.I)
_BETWEEN = re.compile(
    rf"(?<![\w.,])between\s+({_NUM})\s+and\s+({_NUM})\s*(%|per\s?cent\b|percent\b|marks?\b|days?\b|weeks?\b|months?\b|years?\b|credits?\b)?", re.I)
_TIME = re.compile(r"(?<![\w.,:])(\d{1,2}):(\d{2})(?:\s*(?:am|pm|a\.m\.|p\.m\.))?(?![\w:])", re.I)
_ACADEMIC_YEAR = re.compile(r"(?<![\w.,])(\d{4})\s*[-/–]\s*(\d{2}|\d{4})(?![\w])")
_PLUS_REF = re.compile(r"(?<![\w.,])\d+\+\d+(?![\w])")
_SECTION_REF = re.compile(r"(?<![\w.,])\d+(?:\.\d+){2,}(?![\w])")
_PLAIN = re.compile(rf"(?<![\w.,])(?<!\d,)({_NUM})(?![A-Za-z\d])")

_UNIT_WORDS = {
    "marks": "marks", "mark": "marks", "credits": "credit", "credit": "credit",
    "cgpa": "cgpa", "gpa": "cgpa", "sgpa": "cgpa", "points": "point", "point": "point",
    "students": "student", "student": "student", "courses": "course",
    "course": "course", "subjects": "subject", "subject": "subject",
    "attempts": "attempt", "attempt": "attempt", "semesters": "semester",
    "semester": "semester", "books": "book", "book": "book", "papers": "paper",
    "paper": "paper", "backlogs": "backlog", "backlog": "backlog",
    "classes": "class", "lectures": "lecture", "lecture": "lecture",
    "seats": "seat", "seat": "seat", "copies": "copy", "chances": "chance",
    "chance": "chance", "times": "time",
}
_UNIT_AFTER = re.compile(
    r"\s*(?:-\s*)?(marks?|credits?|cgpa|gpa|sgpa|points?|students?|courses?|subjects?|attempts?|semesters?|books?|papers?|backlogs?|classes|lectures?|seats?|copies|chances?|times)\b", re.I)

_REF_WORDS = {
    "section", "sec", "clause", "rule", "rules", "article", "regulation",
    "regulations", "para", "paragraph", "page", "pages", "table", "figure",
    "fig", "annexure", "appendix", "chapter", "item", "no", "number",
    "ordinance", "statute", "form", "semester", "sem", "year", "class",
    "batch", "room", "block", "phone", "tel", "part", "unit", "module",
    "schedule", "step", "level", "group",
}
_YEAR_PRECEDERS = {"in", "of", "during", "since", "year", "academic", "session",
                   "batch", "from", "until", "till", "by", "before", "after", "to", "class"}

# Comparator phrases (matched at the END of the text before a value).
_CMP_BEFORE = [
    ("ge", ["greater than or equal to", "equal to or greater than", "not less than",
            "no less than", "not lower than", "not below", "not fewer than",
            "no fewer than", "a minimum of", "minimum of", "at least", "on or after", ">=", "≥"]),
    ("le", ["less than or equal to", "equal to or less than", "not more than",
            "no more than", "not greater than", "not higher than", "not exceeding",
            "no later than", "not later than", "a maximum of", "maximum of",
            "at most", "on or before", "up to", "upto", "not above", "<=", "≤"]),
    ("gt", ["in excess of", "greater than", "higher than", "more than", "exceeding",
            "above", "over", ">"]),
    ("lt", ["less than", "lower than", "fewer than", "below", "under", "<"]),
    ("eq", ["exactly", "precisely", "equal to", "equals", "="]),
]
_CMP_DATE_ONLY = [("le", ["by", "within", "before or on"]), ("lt", ["before"]), ("gt", ["after"])]
_CMP_DURATION_ONLY = [("le", ["within"]), ("gt", ["after"])]
_CMP_AFTER_GE = re.compile(r"^\s*(?:or|and)\s+(?:more|above|higher|greater|over|upwards)\b|^\s*\+", re.I)
_CMP_AFTER_LE = re.compile(r"^\s*(?:or|and)\s+(?:less|below|lower|fewer|under|earlier)\b", re.I)
_FILL_BEFORE_VALUE = re.compile(r"(?:\s+(?:a|an|the|of|than))*\s*$", re.I)


def _find_comparator(text: str, start: int, end: int, kind: str):
    """Look just before / after a value span for a comparator phrase."""
    window_start = max(0, start - 40)
    before = text[window_start:start]
    cut = max(before.rfind(";"), before.rfind(","))
    # a comma before the phrase is fine ("Rs. 500, at least"), but we only look
    # at the text after the last ';'
    before = before[before.rfind(";") + 1:] if ";" in before else before
    del cut
    lowered = before.lower().rstrip()
    groups = list(_CMP_BEFORE)
    if kind == "date":
        groups = groups + _CMP_DATE_ONLY
    elif kind == "duration":
        groups = groups + _CMP_DURATION_ONLY
    best = None
    for code, phrases in groups:
        for ph in phrases:
            if lowered.endswith(ph):
                pre = lowered[: len(lowered) - len(ph)]
                if ph[0].isalpha() and pre and (pre[-1].isalnum() or pre[-1] == "'"):
                    continue
                if best is None or len(ph) > best[2]:
                    best = (code, ph, len(ph))
    if best:
        code, ph, n = best
        phrase_end = window_start + len(lowered)
        return code, phrase_end - n, phrase_end
    after = text[end:end + 25]
    if _CMP_AFTER_GE.match(after):
        return "ge", end, end + _CMP_AFTER_GE.match(after).end()
    if _CMP_AFTER_LE.match(after):
        return "le", end, end + _CMP_AFTER_LE.match(after).end()
    return None, None, None


def _prev_word_lower(text: str, idx: int) -> str:
    m = re.search(r"([A-Za-z]+)\.?\s*$", text[max(0, idx - 30):idx])
    return m.group(1).lower() if m else ""


def parse_values(text: str) -> list[Value]:
    """Find and normalise every value-like mention in `text`.

    Returned values are sorted by position and never overlap. Items whose
    `assertable` is False (section numbers, times, bare years, ...) are kept
    so callers can see that the digits were recognised and deliberately NOT
    treated as a value.
    """
    cands: list[tuple[int, int, int, Value]] = []  # (priority, -len, tiebreak, value)

    def add(prio: int, v: Value):
        cands.append((prio, -(v.end - v.start), v.start, v))

    # --- dates (priority 1) -------------------------------------------------
    for m in _DATE_ISO.finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid_day(mo, d, y):
            add(1, Value(m.start(), m.end(), m.group(0), "date", iso=f"{y:04d}-{mo:02d}-{d:02d}"))
        else:
            add(1, Value(m.start(), m.end(), m.group(0), "ref"))
    for m in _DATE_NUM.finditer(text):
        a, b, y = int(m.group(1)), int(m.group(3)), m.group(4)
        year = int(y) + (2000 if len(y) == 2 else 0)
        amb = a <= 12 and b <= 12 and a != b
        day, mo = a, b  # day-first (Indian convention)
        if not _valid_day(mo, day, year):
            if _valid_day(a, b, year):  # clearly month-first because day>12
                day, mo = b, a
            else:
                add(1, Value(m.start(), m.end(), m.group(0), "ref"))  # impossible date
                continue
        add(1, Value(m.start(), m.end(), m.group(0), "date",
                     iso=None if amb else f"{year:04d}-{mo:02d}-{day:02d}", ambiguous=amb))
    for m in _DATE_DMY.finditer(text):
        if not _month_ok(m.group(2)):
            continue
        d, mo = int(m.group(1)), _MONTHS[m.group(2).lower().rstrip(".")]
        y = int(m.group(3)) if m.group(3) else None
        if _valid_day(mo, d, y):
            add(1, Value(m.start(), m.end(), m.group(0), "date",
                         iso=f"{y:04d}-{mo:02d}-{d:02d}" if y else f"--{mo:02d}-{d:02d}"))
        else:
            add(1, Value(m.start(), m.end(), m.group(0), "ref"))  # impossible date: never a value
    for m in _DATE_MDY.finditer(text):
        if not _month_ok(m.group(1)):
            continue
        mo, d, y = _MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2)), int(m.group(3))
        if _valid_day(mo, d, y):
            add(1, Value(m.start(), m.end(), m.group(0), "date", iso=f"{y:04d}-{mo:02d}-{d:02d}"))
        else:
            add(1, Value(m.start(), m.end(), m.group(0), "ref"))
    for m in _DATE_MD.finditer(text):
        if not _month_ok(m.group(1)):
            continue
        mo, d = _MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2))
        if _valid_day(mo, d):
            add(1, Value(m.start(), m.end(), m.group(0), "date", iso=f"--{mo:02d}-{d:02d}"))
    for m in _DATE_MY.finditer(text):
        if not _month_ok(m.group(1)):
            continue
        mo, y = _MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2))
        add(2, Value(m.start(), m.end(), m.group(0), "date", iso=f"{y:04d}-{mo:02d}"))

    # --- things that look numeric but are not values (priority 1-2) --------
    for m in _TIME.finditer(text):
        add(1, Value(m.start(), m.end(), m.group(0), "time"))
    for m in _PLUS_REF.finditer(text):
        add(1, Value(m.start(), m.end(), m.group(0), "ref"))
    for m in _SECTION_REF.finditer(text):
        add(1, Value(m.start(), m.end(), m.group(0), "ref"))
    for m in _ACADEMIC_YEAR.finditer(text):
        a, b = int(m.group(1)), m.group(2)
        if 1900 <= a <= 2100:
            add(2, Value(m.start(), m.end(), m.group(0), "year"))

    # --- money (3) ----------------------------------------------------------
    for m in _MONEY_PRE.finditer(text):
        amt = _dec(m.group(4))
        if amt is None:
            continue
        scale = (m.group(5) or "").lower()
        if scale:
            amt *= _SCALE_MULT[scale]
        cur = "USD" if m.group(3) else "INR"
        add(3, Value(m.start(), m.end(), m.group(0), "money", amount=amt, unit=cur))
    for m in _MONEY_POST.finditer(text):
        amt = _dec(m.group(1))
        if amt is None:
            continue
        scale = (m.group(2) or "").lower()
        if scale:
            amt *= _SCALE_MULT[scale]
        cur = "USD" if m.group(4) else "INR"
        add(3, Value(m.start(), m.end(), m.group(0), "money", amount=amt, unit=cur))

    # --- ranges (4) / percent (5) / ratio (6) / duration (7) ------------------
    for m in _RANGE.finditer(text):
        lo, hi = _dec(m.group(1)), _dec(m.group(2))
        if lo is None or hi is None or lo >= hi:
            continue
        u = (m.group(3) or "").lower()
        unit = "percent" if u.startswith(("%", "per")) else (u.rstrip("s") or None)
        add(4, Value(m.start(), m.end(), m.group(0), "range", amount=lo, hi=hi, unit=unit))
    for m in _BETWEEN.finditer(text):
        lo, hi = _dec(m.group(1)), _dec(m.group(2))
        if lo is None or hi is None or lo >= hi:
            continue
        u = (m.group(3) or "").lower()
        unit = "percent" if u.startswith(("%", "per")) else (u.rstrip("s") or None)
        add(3, Value(m.start(), m.end(), m.group(0), "range", amount=lo, hi=hi, unit=unit))
    for m in _PERCENT.finditer(text):
        amt = _dec(m.group(1))
        if amt is not None:
            add(5, Value(m.start(), m.end(), m.group(0), "percent", amount=amt, unit="percent"))
    for m in _RATIO.finditer(text):
        a, b = _dec(m.group(1)), _dec(m.group(2))
        if a is not None and b is not None and b != 0 and a <= b and not _DATE_NUM.fullmatch(m.group(0)):
            add(6, Value(m.start(), m.end(), m.group(0), "ratio", amount=a, hi=b))
    for m in _DURATION.finditer(text):
        amt = _dec(m.group(1))
        if amt is None:
            continue
        u = re.sub(r"\s+", "_", m.group(2).lower().rstrip("s"))
        if u in ("working_day", "calendar_day", "academic_day"):
            pass
        add(7, Value(m.start(), m.end(), m.group(0), "duration", amount=amt, unit=u))

    # --- number words (8) ---------------------------------------------------
    for m in _NUMWORD_RE.finditer(text):
        amt = parse_number_words(m.group(0))
        if amt is None:
            continue
        tail = text[m.end(): m.end() + 30]
        pm = re.match(r"\s*(%|per\s?cent\b|percent\b)", tail, re.I)
        dm = re.match(r"\s*(?:-\s*)?(working\s+days?|calendar\s+days?|days?|weeks?|months?|years?|hours?|minutes?)(?![A-Za-z])", tail, re.I)
        um = _UNIT_AFTER.match(tail)
        pre_cmp = _find_comparator(text, m.start(), m.end(), "number")[0]
        if pm:
            add(5, Value(m.start(), m.end() + pm.end(), text[m.start(): m.end() + pm.end()],
                         "percent", amount=amt, unit="percent"))
        elif dm:
            u = re.sub(r"\s+", "_", dm.group(1).lower().rstrip("s"))
            add(7, Value(m.start(), m.end() + dm.end(), text[m.start(): m.end() + dm.end()],
                         "duration", amount=amt, unit=u))
        elif um:
            add(9, Value(m.start(), m.end() + um.end(), text[m.start(): m.end() + um.end()],
                         "number", amount=amt, unit=_UNIT_WORDS[um.group(1).lower()],
                         unit_start=m.end() + um.start(1), unit_end=m.end() + um.end()))
        elif pre_cmp:
            add(10, Value(m.start(), m.end(), m.group(0), "number", amount=amt))
        # a bare spelled-out number ("one of the students") is NOT a value

    # --- plain digits (9 with unit, 10 without) ------------------------------
    for m in _PLAIN.finditer(text):
        s, e = m.start(), m.end()
        amt = _dec(m.group(1))
        if amt is None:
            continue
        digits = m.group(1)
        prev = _prev_word_lower(text, s)
        after_ordinal = re.match(r"(?:st|nd|rd|th)\b", text[e:e + 3], re.I)
        if after_ordinal:
            continue
        if prev in _REF_WORDS and not _find_comparator(text, s, e, "number")[0]:
            add(2, Value(s, e, m.group(0), "ref"))
            continue
        if len(digits.replace(",", "").split(".")[0]) >= 7 and "," not in digits:
            add(2, Value(s, e, m.group(0), "ref"))  # phone / id numbers
            continue
        nxt_word = re.match(r"\s*([A-Za-z]+)", text[e:e + 20])
        if re.fullmatch(r"(19|20)\d{2}", digits) and (
                prev in _YEAR_PRECEDERS
                or (nxt_word and nxt_word.group(1).lower() in {"batch", "session", "intake", "cohort", "onwards", "admissions"})):
            add(2, Value(s, e, m.group(0), "year"))
            continue
        um = _UNIT_AFTER.match(text[e:e + 25])
        if um:
            add(9, Value(s, e + um.end(), text[s: e + um.end()], "number", amount=amt,
                         unit=_UNIT_WORDS[um.group(1).lower()],
                         unit_start=e + um.start(1), unit_end=e + um.end()))
        else:
            add(10, Value(s, e, m.group(0), "number", amount=amt))

    # --- resolve overlaps: lowest priority number wins, then longer ----------
    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    taken: list[Value] = []
    for _, _, _, v in cands:
        if any(v.start < t.end and t.start < v.end for t in taken):
            continue
        taken.append(v)
    taken.sort(key=lambda v: v.start)

    # --- attach comparators ---------------------------------------------------
    out: list[Value] = []
    for v in taken:
        if v.assertable:
            code, cs, ce = _find_comparator(text, v.start, v.end, v.kind)
            if code:
                v = Value(**{**v.__dict__, "comparator": code, "cmp_start": cs, "cmp_end": ce})
        out.append(v)
    return out
