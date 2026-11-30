"""
Question frame extraction (stage A). Deterministic, no model, no network.

The frame says what KIND of thing is asked, which lexicon RELATION it is
about (or that it is unknown / ambiguous), the value types that would
answer it, and the scope qualifiers. `subject_terms` are recorded for
audit only: they are never used to decide support (that would be keyword
overlap).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .lexicon import Lexicon, bound_from_words, get_lexicon
from .text import tokenize

_STOP = frozenset("""a an the is are was were be been of for to in on at by with and or what which who whom
whose when where how do does did can could may might should shall will would must has have had i me my we our
you your it its this that these those there their they them tell give state mention please about any as from
university college institute students student rule rules required requirement requirements policy""".split())

_YESNO = re.compile(r"^\s*(is|are|am|was|were|do|does|did|can|could|may|should|shall|will|would|must|has|have|had)\b", re.I)
_PROCEDURE = re.compile(r"\bhow\s+(?:do|can|to|should|does|would)\b|\bsteps?\s+(?:to|for)\b|\bprocedure\b|\bprocess\s+(?:for|to|of)\b", re.I)
_ENTITY = re.compile(r"^\s*(who|whom|whose|where)\b|^\s*which\b(?!\s+(?:date|day|percentage|percent|amount|fee|year|semester|number|marks|score))", re.I)
_VALUE_CUE = re.compile(
    r"\bhow\s+(?:many|much|long|old|often)\b|\bwhen\b|\bby\s+when\b|\bwhat\s+percent(?:age)?\b|"
    r"\bwhat\s+(?:is|are|was|were)?\s*(?:the\s+)?(?:\w+\s+){0,4}?(?:date|deadline|percentage|percent|amount|fee|fees|cost|score|marks|cgpa|gpa|sgpa|limit|duration|period|number|count|weightage)\b|"
    r"\bwhat(?:'s|\s+is|\s+are)\s+(?:the\s+)?(?:minimum|maximum|required|last|total|passing|pass)\b", re.I)
_DEFINITION = re.compile(r"^\s*(what\s+(?:is|are|does)|define|meaning\s+of|explain)\b", re.I)

_CUE_TYPES = [
    (re.compile(r"\bpercent(?:age)?\b|%", re.I), "percent"),
    (re.compile(r"\bwhen\b|\bdate\b|\bdeadline\b|\blast\s+day\b|\bby\s+when\b", re.I), "date"),
    (re.compile(r"\bhow\s+(?:long|old)\b|\bduration\b|\bperiod\b|\bhow\s+many\s+(?:days|weeks|months|years|hours)\b", re.I), "duration"),
    (re.compile(r"\bhow\s+much\b|\bfees?\b|\bcost\b|\bamount\b|\bprice\b|\bcharges?\b|\bfine\b", re.I), "money"),
    (re.compile(r"\bhow\s+many\b|\bscore\b|\bmarks\b|\bcgpa\b|\bgpa\b|\bsgpa\b|\bcredits?\b|\battempts?\b", re.I), "number"),
]
_BOUND_PHRASES = [(re.compile(r"\bat\s+least\b", re.I), "min"), (re.compile(r"\bat\s+most\b|\bup\s+to\b", re.I), "max")]


@dataclass(frozen=True)
class QuestionFrame:
    text: str
    qtype: str  # value | entity | yesno | procedure | definition | open
    relation_status: str  # resolved | unknown | ambiguous | bound_conflict | value_type_conflict
    relation_id: Optional[str]
    candidates: tuple[str, ...]
    value_types: tuple[str, ...]
    bound: Optional[str]  # min | max | conflict | None
    qualifiers: frozenset
    subject_terms: tuple[str, ...]  # audit only
    unrecognised_scope: tuple[str, ...] = ()

    @property
    def is_value_question(self) -> bool:
        return self.qtype == "value"

    @property
    def resolved(self) -> bool:
        return self.relation_status == "resolved" and self.relation_id is not None


def extract_question_frame(question: str, lexicon: Optional[Lexicon] = None) -> QuestionFrame:
    lex = lexicon or get_lexicon()
    q = " ".join(question.split())
    toks = tokenize(q)
    heads = lex.find_heads(toks)
    cands = tuple(dict.fromkeys(h.relation_id for h in heads))
    words = [t.lower for t in toks if t.kind == "word"]

    bound = bound_from_words(words)
    for pat, b in _BOUND_PHRASES:
        if pat.search(q):
            bound = "conflict" if bound not in (None, b) else b

    cue_types = tuple(dict.fromkeys(t for pat, t in _CUE_TYPES if pat.search(q)))
    head_spans = tuple((h.start, h.end) for h in heads)
    quals = lex.scope_tags_in(q, exclude=head_spans)

    # --- question type ------------------------------------------------------
    if _YESNO.match(q):
        qtype = "yesno"
    elif _PROCEDURE.search(q):
        qtype = "procedure"
    elif _ENTITY.match(q):
        qtype = "entity"
    elif _VALUE_CUE.search(q) or (cands and re.match(r"^\s*(?:what|tell|state|give|mention)\b", q, re.I)):
        qtype = "value"
    elif _DEFINITION.match(q):
        qtype = "definition"
    else:
        qtype = "open"

    # --- relation -------------------------------------------------------------
    status, rel_id, vtypes = "unknown", None, ()
    if len(cands) == 1:
        spec = lex.relations[cands[0]]
        status, rel_id, vtypes = "resolved", spec.id, spec.value_types
        if bound == "conflict":
            status = "bound_conflict"
        elif spec.bound in ("min", "max") and bound in ("min", "max") and bound != spec.bound:
            status = "bound_conflict"
        if status == "resolved" and cue_types:
            wanted = set(cue_types)
            have = set(spec.value_types)
            if "number" in wanted:
                wanted |= {"ratio"}
            if not (wanted & have):
                status = "value_type_conflict"
    elif len(cands) > 1:
        status = "ambiguous"
    else:
        vtypes = cue_types

    drop = set(words_of(heads, toks))
    subject = tuple(w for w in dict.fromkeys(words)
                    if w not in _STOP and w not in drop and w.isalpha() and len(w) > 2)
    unrec = lex.unrecognised_scope(q, exclude=head_spans) if qtype == "value" else ()
    return QuestionFrame(q, qtype, status, rel_id if status == "resolved" else None,
                         cands, tuple(vtypes), bound, quals, subject, unrec)


def words_of(heads, toks):
    for h in heads:
        for t in toks[h.first:h.last + 1]:
            if t.kind == "word":
                yield t.lower
