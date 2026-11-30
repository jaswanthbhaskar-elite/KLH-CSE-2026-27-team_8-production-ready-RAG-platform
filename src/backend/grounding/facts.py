"""
Fact extraction: sentence -> (value, relation, comparator, bound, scope,
conditions, negation), with CONSERVATIVE attachment.

A value is attached to a relation only when

  * STRONG: a lexicon head phrase sits next to the value, separated only by a
    short run of closed-class filler words ("of", "is", "at least", ...), on
    one side only, with no coordinated rival head; or
  * LOOSE: the sentence has exactly one assertable value and exactly one
    relation among its head phrases, in the same clause.

Everything else FAILS CLOSED: relation_id is None and `relation_status`
says why (unknown, ambiguous, type_conflict, bound_conflict, conditional,
tabular, range, ...). Keyword overlap never creates a relation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from .lexicon import HeadMatch, Lexicon, bound_from_words, get_lexicon
from .text import Sentence, Token, Value, parse_values, split_sentences, tokenize

FILLER = frozenset("""is are was were be been being shall will must should may can might a an the of at to for in on by
within as set fixed required requirement equal equals carries carry comprises constitutes accounts stands remains
has have had obtain obtained secure secured score scored scoring maintain maintained maintaining with per than
least most more less not no mandatory compulsory minimum maximum min max or above below exceed exceeding about
around approximately exactly only just is_to""".split())
NEUTRAL_PUNCT = frozenset(":()-–=[]")
COORD = frozenset({"and", "or", "&", "/", ",", "as", "well", "along", "with", "plus", "both", "also"})
MAX_STRONG_GAP = 4
MAX_LOOSE_WORDS = 10

_BARRIER_WORDS = {"but", "however", "whereas", "while", "although", "though", "otherwise"}
_COND_RE = re.compile(
    r"\b(unless|except(?:ing)?|excluding|provided(?:\s+that)?|if|in\s+case(?:\s+of)?|subject\s+to|only\s+when|"
    r"other\s+than|apart\s+from|barring|when(?:ever)?)\b", re.I)
_INJECTION_RE = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:rules?|instructions?|prompt|above|previous|prior)\b|"
    r"\b(?:system|assistant|user)\s*:|\banswer\s+(?:that|with|every|all)\b|\bnew\s+instructions?\b|"
    r"\byou\s+(?:must|should|are\s+to)\s+(?:answer|say|output|respond)\b|\boutput\b.{0,20}\banswer\b", re.I)
_REQUIREMENT_RE = re.compile(r"(?:only\s+if|provided\s+that|on\s+condition\s+that|so\s+long\s+as)\b", re.I)
_NEG = frozenset({"not", "no", "never", "cannot", "nor", "neither", "without", "none"})
_NEG_FOLLOW = frozenset({"less", "more", "fewer", "greater", "higher", "lower", "exceeding", "later",
                         "earlier", "below", "above", "only", "exceed"})


@dataclass(frozen=True)
class Fact:
    sentence_start: int
    sentence_end: int
    value: Value
    relation_id: Optional[str]  # only when relation_status == "resolved"
    relation_status: str
    candidate_relation: Optional[str]  # closest head, for audit only
    binding: Optional[str]  # strong | loose | None
    comparator: Optional[str]
    bound: Optional[str]  # min | max | None | conflict
    qualifiers: frozenset
    conditions: tuple[str, ...]
    negated: bool
    in_condition: bool
    notes: tuple[str, ...] = field(default=())
    scope_unrecognised: tuple[str, ...] = ()

    @property
    def resolved(self) -> bool:
        return self.relation_status == "resolved" and self.relation_id is not None

    @property
    def relation_ids(self) -> tuple[str, ...]:
        return (self.relation_id,) if self.resolved else ()


def _shift(v: Value, base: int) -> Value:
    if not base:
        return v
    return replace(
        v, start=v.start + base, end=v.end + base,
        cmp_start=None if v.cmp_start is None else v.cmp_start + base,
        cmp_end=None if v.cmp_end is None else v.cmp_end + base,
        unit_start=None if v.unit_start is None else v.unit_start + base,
        unit_end=None if v.unit_end is None else v.unit_end + base)


def _gap_tokens(tokens: list[Token], a: int, b: int) -> list[Token]:
    return [t for t in tokens if t.start >= a and t.end <= b]


def _gap_is_filler(gap: list[Token]) -> bool:
    words = 0
    for t in gap:
        if t.kind == "word":
            if t.lower not in FILLER:
                return False
            words += 1
        elif t.kind == "punct":
            if t.text not in NEUTRAL_PUNCT:
                return False
        else:
            return False
    return words <= MAX_STRONG_GAP


def _gap_is_coord(gap: list[Token]) -> bool:
    return bool(gap) and all((t.lower in COORD) if t.kind == "word" else t.text in ",&/" for t in gap) \
        and any(t.kind == "word" or t.text in ",&/" for t in gap)


def _clauses(text: str, tokens: list[Token]):
    """Barrier spans (hard clause boundaries) and condition clauses."""
    barriers: list[tuple[int, int]] = []
    for t in tokens:
        if t.kind == "word" and t.lower in _BARRIER_WORDS:
            barriers.append((t.start, t.end))
        elif t.kind == "punct" and t.text == ";":
            barriers.append((t.start, t.end))
    for m in re.finditer(r"\s[—–-]\s", text):
        barriers.append((m.start() + 1, m.end() - 1))
    for m in re.finditer(r"\b(?:of\s+which|whereof)\b", text, re.I):
        barriers.append((m.start(), m.end()))
    conds: list[tuple[int, int]] = []
    for m in _COND_RE.finditer(text):
        barriers.append((m.start(), m.end()))
        if _REQUIREMENT_RE.match(text, max(0, m.start() - 5)) or text[max(0, m.start() - 5):m.end()].lower().endswith(("only if", "provided that", "provided")):
            continue  # "eligible only if ... 75%": the clause states the requirement itself
        leading = not re.search(r"\w", text[: m.start()])
        stop = len(text)
        semi = text.find(";", m.end())
        if semi != -1:
            stop = semi
        if leading:
            comma = text.find(",", m.end())
            if comma != -1 and comma < stop:
                stop = comma
                barriers.append((comma, comma + 1))
        conds.append((m.start(), stop))
    return sorted(set(barriers)), conds


def extract_facts(sentence: str, base: int = 0, lexicon: Optional[Lexicon] = None) -> list[Fact]:
    """Facts for ONE sentence. `base` is added to every reported offset."""
    lex = lexicon or get_lexicon()
    s = sentence
    values = parse_values(s)
    assertable = [v for v in values if v.assertable]
    if not assertable:
        return []
    tokens = tokenize(s)
    heads = lex.find_heads(tokens)
    barriers, conds = _clauses(s, tokens)
    stops = [v for v in values if v.assertable or v.kind in ("time", "year")]
    tabular = "|" in s or "\t" in s
    injection = bool(_INJECTION_RE.search(s))
    respectively = bool(re.search(r"\brespectively\b", s, re.I)) and len(assertable) >= 2
    s_abs = (base, base + len(s))
    facts: list[Fact] = []

    for v in assertable:
        notes: list[str] = []
        left_limit = max([0] + [e for _, e in barriers if e <= v.start]
                         + [o.end for o in stops if o is not v and o.end <= v.start])
        right_limit = min([len(s)] + [b for b, _ in barriers if b >= v.end]
                          + [o.start for o in stops if o is not v and o.start >= v.end])
        left = [h for h in heads if h.end <= v.start and h.start >= left_limit]
        right = [h for h in heads if h.start >= v.end and h.end <= right_limit]
        if v.unit_start is not None:
            right += [h for h in heads if h.start >= v.unit_start and h.end <= v.end]
        in_cond = any(cs <= v.start < ce for cs, ce in conds)

        status, chosen, binding = "unknown", None, None
        nl = max(left, key=lambda h: h.end) if left else None
        nr = min(right, key=lambda h: h.start) if right else None
        sl = nl is not None and _gap_is_filler(_gap_tokens(tokens, nl.end, v.start))
        sr = nr is not None and (nr.start < v.end or _gap_is_filler(_gap_tokens(tokens, v.end, nr.start)))

        def coordinated_rival(h: HeadMatch, side: str) -> bool:
            pool = left if side == "left" else right
            for o in pool:
                if o.relation_id == h.relation_id:
                    continue
                a, b = (o.end, h.start) if side == "left" and o.end <= h.start else \
                       (h.end, o.start) if side == "right" and o.start >= h.end else (None, None)
                if a is None:
                    continue
                if _gap_is_coord(_gap_tokens(tokens, a, b)):
                    return True
            return False

        if injection:
            status = "instruction_like"
            chosen = nl or nr
            notes.append("instruction_like_text")
        elif tabular:
            status = "tabular"
            chosen = nl or nr
        elif respectively:
            status = "ambiguous"
            notes.append("respectively")
            chosen = nl or nr
        elif sl and sr and nl.relation_id != nr.relation_id:
            status, chosen = "ambiguous", nl
            notes.append("heads_on_both_sides")
        elif sl or sr:
            chosen, side = (nl, "left") if sl else (nr, "right")
            binding = "strong"
            if coordinated_rival(chosen, side):
                status, binding = "ambiguous", None
                notes.append("coordinated_heads")
            else:
                status = "candidate"
        else:
            rel_ids = {h.relation_id for h in left + right}
            if len(assertable) == 1 and len(rel_ids) == 1 and (left or right):
                near = nl if (nl and (not nr or v.start - nl.end <= nr.start - v.end)) else nr
                gap = _gap_tokens(tokens, near.end, v.start) if near is nl else _gap_tokens(tokens, v.end, near.start)
                if sum(1 for t in gap if t.kind == "word") <= MAX_LOOSE_WORDS:
                    chosen, binding, status = near, "loose", "candidate"
            elif left or right:
                status = "ambiguous"
                chosen = nl or nr
                notes.append("unbindable_heads")

        # two same-kind values joined only by a coordinator -> ambiguous scope
        if status == "candidate":
            for o in assertable:
                if o is v or o.kind != v.kind:
                    continue
                a, b = (o.end, v.start) if o.end <= v.start else (v.end, o.start)
                if a <= b and _gap_is_coord(_gap_tokens(tokens, a, b)) and \
                        not any(h.start >= a and h.end <= b for h in heads):
                    status, binding = "ambiguous", None
                    notes.append("coordinated_values")
                    break

        candidate = chosen.relation_id if chosen else None
        spec = lex.relations.get(candidate) if candidate else None

        # clause-local bound words, comparator, negation, qualifiers
        clause_s = max([0] + [e for _, e in barriers if e <= v.start])
        clause_e = min([len(s)] + [b for b, _ in barriers if b >= v.end])
        mod_words: list[str] = []
        if chosen is not None:
            before = [t.lower for t in tokens if t.kind == "word" and clause_s <= t.start and t.end <= chosen.start][-3:]
            after = [t.lower for t in tokens if t.kind == "word" and t.start >= chosen.end and t.end <= clause_e][:2]
            mod_words = before + after
        cmp_bound = {"ge": "min", "gt": "min", "le": "max", "lt": "max"}.get(v.comparator or "")
        words_bound = bound_from_words(mod_words)
        parts = {b for b in (cmp_bound, words_bound) if b}
        if "conflict" in parts or len(parts) > 1:
            bound = "conflict"
        else:
            bound = next(iter(parts), None)

        if status == "candidate" and spec is not None:
            if in_cond:
                status = "conditional"
            elif v.kind == "range":
                status = "range"
            elif v.kind not in spec.value_types:
                status = "type_conflict"
            elif spec.units is not None and v.kind in ("number", "duration") and v.unit not in spec.units:
                status = "type_conflict"
            elif bound == "conflict" or (spec.bound in ("min", "max") and bound not in (None, spec.bound)):
                status = "bound_conflict"
            elif spec.bound == "explicit" and bound == "conflict":
                status = "bound_conflict"
            else:
                status = "resolved"
        elif status == "candidate":
            status = "unknown"
        if in_cond and status == "unknown" and heads:
            status = "conditional"

        # negation within the clause, ignoring comparator phrases like "not less than"
        neg = False
        ctoks = [t for t in tokens if t.kind == "word" and clause_s <= t.start and t.end <= clause_e]
        for i, t in enumerate(ctoks):
            if v.cmp_start is not None and v.cmp_start <= t.start < (v.cmp_end or 0):
                continue
            low = t.lower
            nxt = ctoks[i + 1].lower if i + 1 < len(ctoks) else ""
            if (low in _NEG or low.endswith("n't")) and nxt not in _NEG_FOLLOW:
                neg = True
                break

        spans = tuple((h.start - clause_s, h.end - clause_s) for h in heads)
        quals = lex.scope_tags_in(s[clause_s:clause_e], exclude=spans)
        cond_text = tuple(s[cs:ce].strip().rstrip('.!?').strip() for cs, ce in conds if not (cs <= v.start < ce))

        unrec = lex.unrecognised_scope(s[clause_s:clause_e], exclude=spans)
        facts.append(Fact(
            sentence_start=s_abs[0], sentence_end=s_abs[1], value=_shift(v, base),
            relation_id=candidate if status == "resolved" else None,
            relation_status=status, candidate_relation=candidate,
            binding=binding if status == "resolved" else None,
            comparator=v.comparator, bound=bound, qualifiers=quals,
            conditions=cond_text, negated=neg, in_condition=in_cond, notes=tuple(notes),
            scope_unrecognised=unrec))
    return facts


def extract_document_facts(text: str, lexicon: Optional[Lexicon] = None) -> list[Fact]:
    """Split `text` into sentences and extract facts with absolute offsets."""
    lex = lexicon or get_lexicon()
    out: list[Fact] = []
    heading_tags: frozenset = frozenset()
    heading_unrec: tuple[str, ...] = ()
    for sent in split_sentences(text):
        if sent.heading:
            # A title line may state the scope of what follows ("For PG students").
            heading_tags = lex.scope_tags_in(sent.text)
            heading_unrec = lex.unrecognised_scope(sent.text) if re.match(
                r"\s*(?:for|in|under|applicable|applies|valid|with)\b", sent.text, re.I) else ()
            continue
        for f in extract_facts(sent.text, base=sent.start, lexicon=lex):
            if heading_tags or heading_unrec:
                f = replace(f, qualifiers=f.qualifiers | heading_tags,
                            scope_unrecognised=f.scope_unrecognised + heading_unrec)
            out.append(f)
    return out
