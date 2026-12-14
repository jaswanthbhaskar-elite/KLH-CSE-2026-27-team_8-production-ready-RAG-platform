"""
Evidence preparation for investigations.

A retrieved chunk can be longer than the model can read in one call. Instead of skipping it, the chunk is cut into
EVIDENCE UNITS: sentence-aware pieces that each fit the model's context budget. A unit is always an exact slice of the
chunk (text == chunk_text[start:end]), so it keeps the chunk's document ID, chunk ID, page number, scope and filename,
and its character offsets inside the chunk.

Rules that keep the evidence trustworthy:
  * Nothing is rewritten or summarised. Units are slices; the original chunk text is kept next to them (`source_text`),
    and a quote is validated against THAT, not against the temporary slice.
  * Cuts fall between sentences. A sentence that starts like a condition or an exception ("However", "Unless",
    "Provided that", "Such students ...") is kept in the same unit as the sentence before it whenever they fit together.
  * Consecutive units overlap by the last sentence(s) of the previous unit, so a condition at the start of a unit still has
    the rule it qualifies in view.
  * A chunk that fits whole is not cut at all (one unit, split=False).
  * Nothing is skipped silently: a chunk that cannot be made to fit becomes a recorded failure with a reason.

This module does no retrieval, calls no model and writes nothing to the database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from llm import tokens

MIN_UNIT_TOKENS = 40
OVERLAP_SENTENCES = 2

_ABBREVIATIONS = frozenset({"dr", "mr", "mrs", "ms", "prof", "e.g", "i.e", "etc", "vs", "no", "fig", "sec", "art", "approx", "inc", "ltd", "st", "cf", "al", "viz", "ch", "para", "cl", "reg"})
_BOUNDARY = re.compile(r"([.!?]+[\"')\]]*)(\s+)")
_PARAGRAPH = re.compile(r"\n\s*\n")
# A sentence that qualifies the one before it: an exception, a condition, or a reference back to it.
_QUALIFIES = re.compile(
    r"^\W*(?:however|except|unless|provided|notwithstanding|but|if|in\s+case|in\s+the\s+event|subject\s+to|otherwise|such|this|these|those|the\s+above|the\s+same|"
    r"exceptions?|conditions?|where|when|a\s+student\s+who|students\s+who|in\s+addition|also|further|additionally)\b", re.IGNORECASE)


@dataclass(frozen=True)
class EvidenceUnit:
    """What the model reads. Field names match a retrieved chunk, so it can be used wherever a chunk is."""

    chunk_id: str
    document_id: str
    filename: str
    knowledge_scope: str
    page_number: int | None
    score: float
    text: str                      # exactly source_text[start:end]
    source_text: str               # the whole chunk, as stored
    start: int = 0
    end: int = 0
    unit_index: int = 1            # 1-based
    unit_count: int = 1
    split: bool = False
    chunk_index: int | None = None
    context_chars: int = 0         # how many characters at the start repeat the end of the previous unit
    source_verified: bool = False  # True once the chunk text was re-read from the database
    complete: bool = True          # False for a slice: the prompt marks it as a partial extract

    @property
    def label(self) -> str:
        return f"part {self.unit_index} of {self.unit_count}" if self.split else "whole passage"


@dataclass
class UnitFailure:
    chunk_id: str
    document_id: str
    filename: str
    unit_index: int
    reason_code: str
    reason: str
    page_number: int | None = None

    def as_dict(self) -> dict:
        return {"chunk_id": self.chunk_id, "document_id": self.document_id, "filename": self.filename, "page_number": self.page_number,
                "unit_index": self.unit_index, "reason_code": self.reason_code, "reason": self.reason}


FAILURE_REASONS = {
    "context_too_small": "The model's context window is too small to hold any part of this passage together with the instructions, so it was not analysed.",
    "unit_too_large": "A part of this passage could not be made small enough for the model's context window, so it was not analysed.",
    "source_missing": "The passage no longer exists in the document database (it was deleted or replaced after it was retrieved), so it was not analysed.",
    "source_changed": "The passage text in the document database no longer matches what was retrieved, so it was not analysed.",
}


# ----------------------------------------------------------------------------- sentences

def sentence_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence in `text`, in order. Offsets are into `text` itself; spans never overlap and cover all non-space text."""
    paragraph_cuts = sorted(m.end() for m in _PARAGRAPH.finditer(text))
    cuts: list[int] = list(paragraph_cuts)
    for m in _BOUNDARY.finditer(text):
        last_cut = max([0] + [c for c in cuts if c <= m.start()])
        since = text[last_cut:m.start()].strip()
        word = re.search(r"([A-Za-z.]+)$", since)
        last = word.group(1).lower().rstrip(".") if word else ""
        if last in _ABBREVIATIONS or (len(last) == 1 and last.isalpha()):
            continue                           # "Dr. Rao", "e.g. a form", "A. Singh"
        if re.fullmatch(r"\(?\w{1,3}", since):
            continue                           # a list marker such as "3." or "(a)." at the start of a sentence
        nxt = text[m.end():m.end() + 1]
        if nxt and nxt.islower():
            continue                           # the sentence goes on after the full stop
        cuts.append(m.end())
    spans, previous = [], 0
    for cut in sorted(set(cuts)) + [len(text)]:
        piece = text[previous:cut]
        stripped = piece.strip()
        if stripped:
            lead = len(piece) - len(piece.lstrip())
            spans.append((previous + lead, previous + lead + len(stripped)))
        previous = cut
    return spans


def _count(text: str) -> int:
    return tokens.estimate_tokens(text)


def _split_long(text: str, start: int, end: int, limit: int) -> list[tuple[int, int]]:
    """Cut one over-long sentence at clause marks, then at word boundaries, so each piece fits `limit` tokens."""
    pieces, at = [], start
    while at < end:
        stop = at
        for m in re.finditer(r"\S+\s*", text[at:end]):
            if _count(text[at:at + m.end()]) > limit and stop > at:
                break
            stop = at + m.end()
            if _count(text[at:stop]) >= limit:
                break
        if stop <= at:                         # a single unbreakable run longer than the limit
            stop = min(end, at + max(1, limit))
        clause = max(text.rfind(mark, at, stop) for mark in (";", ":", ","))
        if stop < end and clause > at + (stop - at) // 2:
            stop = clause + 1                  # prefer to stop at a clause mark in the second half of the piece
        pieces.append((at, stop))
        at = stop
        while at < end and text[at].isspace():
            at += 1
    return [(a, b) for a, b in pieces if text[a:b].strip()]


# ----------------------------------------------------------------------------- splitting

def split_passage(hit, max_tokens: int, *, source_text: str | None = None, source_verified: bool = False) -> list[EvidenceUnit]:
    """
    The evidence units of one retrieved chunk, each at most `max_tokens` by the platform's token estimate.
    A chunk that already fits is returned whole.
    """
    source = source_text if source_text is not None else hit.text
    base = dict(chunk_id=hit.chunk_id, document_id=hit.document_id, filename=hit.filename, knowledge_scope=hit.knowledge_scope, page_number=hit.page_number,
                score=hit.score, source_text=source, chunk_index=getattr(hit, "chunk_index", None), source_verified=source_verified)
    if _count(source) <= max_tokens:
        return [EvidenceUnit(text=source, start=0, end=len(source), **base)]

    pieces: list[tuple[int, int]] = []         # sentences, with over-long ones already cut
    for a, b in sentence_spans(source):
        if _count(source[a:b]) > max_tokens:
            pieces += _split_long(source, a, b, max_tokens)
        else:
            pieces.append((a, b))

    # an atom is a sentence plus the qualifying sentences that follow it ("However, ...", "Unless ...")
    atoms: list[list[tuple[int, int]]] = []
    for span in pieces:
        if atoms and _QUALIFIES.match(source[span[0]:span[1]]):
            atoms[-1].append(span)
        else:
            atoms.append([span])

    units_spans: list[tuple[int, int, int]] = []     # (start, end, context_chars)
    current: list[tuple[int, int]] = []
    carried = 0

    def flush():
        nonlocal current, carried
        if current:
            units_spans.append((current[0][0], current[-1][1], carried))
        current = []

    def fits(spans):
        return _count(source[spans[0][0]:spans[-1][1]]) <= max_tokens

    previous_tail: list[tuple[int, int]] = []
    for atom in atoms:
        queue = [atom] if fits(atom) else [[s] for s in atom]      # an atom that is too big alone is cut back to single sentences
        for group in queue:
            if current and not fits(current + group):
                tail = current[-OVERLAP_SENTENCES:]
                while tail and not fits(tail + group):
                    tail = tail[1:]                                  # keep as much of the previous sentences as still fits
                flush()
                current, carried = list(tail), (tail[-1][1] - tail[0][0] if tail else 0)
                previous_tail = tail
            current = current + group
    flush()
    count = len(units_spans)
    return [EvidenceUnit(text=source[a:b], start=a, end=b, unit_index=i, unit_count=count, split=True, context_chars=ctx, complete=False, **base)
            for i, (a, b, ctx) in enumerate(units_spans, start=1)]


def unit_budget(question_overhead_tokens: int, budget_tokens: int, unit_cap_tokens: int) -> int:
    """How many tokens one unit may use: what is left of the prompt budget after the fixed instructions, never more than the configured cap."""
    return min(unit_cap_tokens, budget_tokens - question_overhead_tokens)


def prepare(hits: list, max_tokens: int, *, sources: dict | None = None) -> tuple[list[EvidenceUnit], list[UnitFailure]]:
    """
    Turn retrieved chunks into evidence units and record every chunk that could not be prepared.
    `sources` (chunk_id -> record with .text and .document_id), when given, is the database's current copy of each chunk: the units are cut from THAT text,
    and a chunk that is gone, or whose text no longer matches what was retrieved, becomes a failure instead of being analysed.
    """
    units: list[EvidenceUnit] = []
    failures: list[UnitFailure] = []

    def fail(hit, code, index=1):
        failures.append(UnitFailure(hit.chunk_id, hit.document_id, hit.filename, index, code, FAILURE_REASONS[code], getattr(hit, "page_number", None)))

    for hit in hits:
        source_text, verified = None, False
        if sources is not None:
            record = sources.get(hit.chunk_id)
            if record is None or record.document_id != hit.document_id:
                fail(hit, "source_missing")
                continue
            if record.text != hit.text:
                fail(hit, "source_changed")
                continue
            source_text, verified = record.text, True
        if max_tokens < MIN_UNIT_TOKENS:
            fail(hit, "context_too_small")
            continue
        for unit in split_passage(hit, max_tokens, source_text=source_text, source_verified=verified):
            units.append(unit)
    return units, failures


_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2010": "-", "\u2011": "-", "\u2013": "-"})


def locate(quote: str, source: str) -> tuple[int, int] | None:
    """Where `quote` sits in `source` (offsets into the ORIGINAL text, ignoring differences in spacing and capital letters), or None."""
    words = quote.split()
    if not words:
        return None
    pattern = r"\s+".join(re.escape(w) for w in words)
    m = re.search(pattern, source, re.IGNORECASE)
    if not m:                                                      # typographic apostrophes and dashes (same length, so offsets are unchanged)
        m = re.search(r"\s+".join(re.escape(w.translate(_PUNCT)) for w in words), source.translate(_PUNCT), re.IGNORECASE)
    return (m.start(), m.end()) if m else None


# ----------------------------------------------------------------------------- batching

def plan_batches(units: list, fits, *, max_units: int, output_tokens_per_unit: int, output_budget: int) -> tuple[list[list], list]:
    """
    Group units into model calls by what really limits a call: the prompt must fit the context window (`fits(list_of_units)`), and the
    reply (a few claims per unit) must fit the reply budget. There is no fixed batch size.
    A unit that does not fit even alone is returned in the second list (the caller records it as a failure).
    """
    cap = max(1, min(max_units, output_budget // max(1, output_tokens_per_unit)))
    batches, current, rejected = [], [], []
    for unit in units:
        if not fits([unit]):
            rejected.append(unit)
            continue
        if current and (len(current) >= cap or not fits(current + [unit])):
            batches.append(current)
            current = []
        current.append(unit)
    if current:
        batches.append(current)
    return batches, rejected
