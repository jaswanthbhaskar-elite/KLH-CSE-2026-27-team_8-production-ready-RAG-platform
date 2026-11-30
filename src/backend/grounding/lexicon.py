"""
Reviewed university-domain relation lexicon (data in relations.json).

A *relation* is one precise thing a value can be the value OF, for example
`attendance_minimum` or `pass_mark`. Relation ids are mutually exclusive:
two ids are never "close enough" to each other. A phrase may belong to only
one relation (checked by `validate`), and the lexicon is configuration that
must be reviewed like code.

Matching is on stemmed, function-word-stripped phrases, never on single
generic words such as "minimum" or "required".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .text import Token, stem, tokenize

STRIP = frozenset({"the", "a", "an", "of", "for", "to", "in", "on", "at", "is", "are", "was", "were", "be"})
VALUE_TYPES = frozenset({"percent", "number", "ratio", "money", "duration", "date"})
BOUNDS = frozenset({"min", "max", "explicit", "ignore"})
_DATA = Path(__file__).with_name("relations.json")
_HIERARCHY = Path(__file__).with_name("scope_hierarchy.json")


@dataclass(frozen=True)
class Relation:
    id: str
    label: str
    value_types: tuple[str, ...]
    heads: tuple[tuple[str, ...], ...]  # normalised phrases
    bound: str  # min | max | explicit | ignore
    units: Optional[tuple[Optional[str], ...]]


@dataclass(frozen=True)
class ScopeTag:
    tag: str
    group: str
    patterns: tuple["re.Pattern", ...]


@dataclass(frozen=True)
class HeadMatch:
    relation_id: str
    first: int  # index into the token list
    last: int
    start: int  # char span
    end: int


def normalise_phrase(phrase: str) -> tuple[str, ...]:
    return tuple(t.stem for t in tokenize(phrase)
                 if t.kind == "word" and t.lower not in STRIP)


class Lexicon:
    def __init__(self, data: dict, hierarchy: Optional[dict] = None):
        self.version = data.get("version")
        self.relations: dict[str, Relation] = {}
        self._first: dict[str, list[tuple[tuple[str, ...], str]]] = {}
        for r in data["relations"]:
            heads = tuple(dict.fromkeys(normalise_phrase(h) for h in r["heads"]))
            rel = Relation(r["id"], r["label"], tuple(r["value_types"]), heads,
                           r["bound"], tuple(r["units"]) if r.get("units") else None)
            self.relations[rel.id] = rel
            for h in heads:
                self._first.setdefault(h[0], []).append((h, rel.id))
        self.scope_tags = tuple(
            ScopeTag(s["tag"], s["group"], tuple(re.compile(p, re.I) for p in s["patterns"]))
            for s in data["scope_tags"])
        self._parents: dict[str, set[str]] = {}
        self._load_hierarchy(hierarchy or {"confirmed_implications": []})
        self.validate()

    def _load_hierarchy(self, data: dict) -> None:
        """Only mappings a named person confirmed on a date are accepted. Nothing is assumed."""
        tags = {t.tag for t in self.scope_tags}
        for e in data.get("confirmed_implications", []):
            narrower, broader = e.get("narrower"), e.get("broader")
            if narrower not in tags or broader not in tags or narrower == broader:
                raise ValueError(f"scope hierarchy: unknown or identical tags in {e!r}")
            if not str(e.get("confirmed_by", "")).strip() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e.get("confirmed_on", ""))):
                raise ValueError(f"scope hierarchy: entry not confirmed (needs confirmed_by and confirmed_on): {e!r}")
            self._parents.setdefault(narrower, set()).add(broader)
        for t in list(self._parents):          # reject cycles
            seen, stack = set(), [t]
            while stack:
                for p in self._parents.get(stack.pop(), ()):
                    if p == t:
                        raise ValueError(f"scope hierarchy: cycle through {t}")
                    if p not in seen:
                        seen.add(p)
                        stack.append(p)

    def code(self, relation_id: Optional[str]) -> Optional[str]:
        """Opaque, stable audit code for a relation (R01, R02, ... in relations.json order; append new
        relations at the end so codes never change). Audit lines carry the code, never a word."""
        if relation_id is None or relation_id not in self.relations:
            return None
        return f"R{list(self.relations).index(relation_id) + 1:02d}"

    def ancestors(self, tag: str) -> frozenset:
        out, stack = set(), [tag]
        while stack:
            for p in self._parents.get(stack.pop(), ()):
                if p not in out:
                    out.add(p)
                    stack.append(p)
        return frozenset(out)

    def closure(self, tags) -> frozenset:
        """The tags themselves plus every CONFIRMED broader group. With no confirmed mappings: the tags."""
        out = set(tags)
        for t in tags:
            out |= self.ancestors(t)
        return frozenset(out)

    def validate(self) -> None:
        seen: dict[tuple[str, ...], str] = {}
        for rel in self.relations.values():
            if rel.bound not in BOUNDS:
                raise ValueError(f"{rel.id}: bad bound {rel.bound!r}")
            if not rel.value_types or not set(rel.value_types) <= VALUE_TYPES:
                raise ValueError(f"{rel.id}: bad value_types {rel.value_types!r}")
            for h in rel.heads:
                if not h:
                    raise ValueError(f"{rel.id}: empty head phrase")
                if h in seen and seen[h] != rel.id:
                    raise ValueError(f"phrase {h!r} belongs to {seen[h]} and {rel.id}")
                seen[h] = rel.id

    # -- matching -----------------------------------------------------------
    def find_heads(self, tokens: list[Token]) -> list[HeadMatch]:
        sig = [(i, t.stem) for i, t in enumerate(tokens)
               if t.kind == "word" and t.lower not in STRIP]
        found: list[HeadMatch] = []
        for pos, (i, st) in enumerate(sig):
            for phrase, rid in self._first.get(st, ()):
                n = len(phrase)
                if pos + n > len(sig):
                    continue
                if any(sig[pos + k][1] != phrase[k] for k in range(n)):
                    continue
                if not all(_joined(tokens, sig[pos + k][0], sig[pos + k + 1][0]) for k in range(n - 1)):
                    continue
                first, last = sig[pos][0], sig[pos + n - 1][0]
                found.append(HeadMatch(rid, first, last, tokens[first].start, tokens[last].end))
        # a match fully inside a longer match is dropped (longest wins)
        keep = []
        for m in found:
            if any(o is not m and o.first <= m.first and m.last <= o.last
                   and (o.last - o.first) > (m.last - m.first) for o in found):
                continue
            keep.append(m)
        return sorted(set(keep), key=lambda m: (m.first, m.last))

    def unrecognised_scope(self, text: str, exclude: tuple[tuple[int, int], ...] = ()) -> tuple[str, ...]:
        """Scope-introducing phrases ("for X", "with X", "under X", "if X") that
        the lexicon cannot classify. Callers must fail closed on these: a
        question or fact limited by an unknown scope is not a general one."""
        chars = list(text)
        for s, e in exclude:
            for i in range(max(0, s), min(len(chars), e)):
                chars[i] = " "
        clean = "".join(chars)
        clean = re.sub(r"\b([A-Za-z])\.(?=[A-Za-z])", r"\1", clean)  # B.Tech -> BTech
        clean = re.sub(r"\b(?:rs\.?|inr|usd)?\s*[\d][\d,.]*\s*(?:%|percent|per\s?cent|marks?|days?|weeks?|months?|years?|credits?|lakh|crore)?", " ", clean, flags=re.I)
        found = []
        for m in _SCOPE_PHRASE.finditer(clean):
            words = [w for w in re.findall(r"[a-z]+", m.group(2).lower()) if w not in _SCOPE_STOP]
            if not words:
                continue
            if self.scope_tags_in(m.group(2)):
                continue
            if _DOCUMENT_SELF_REFERENCE.match(m.group(2).strip()):
                continue   # "for this test document" names the document the rule is in, not a group of people
            if all(w in _SCOPE_GENERIC for w in words):
                continue
            found.append(m.group(1).lower() + " " + " ".join(words))
        # A group named in subject position ("Pharmacy students must ...") is a scope too. An
        # unknown one must never be read as "everyone".
        for m in _COHORT_NOUN.finditer(clean):
            prev = re.search(r"([A-Za-z][\w.\-]*)\s+$", clean[: m.start()])
            if not prev:
                continue
            w = prev.group(1).lower()
            if w in _COHORT_OK or w in _SCOPE_STOP or w in _SCOPE_GENERIC:
                continue
            if self.scope_tags_in(prev.group(1) + " " + m.group(1)):
                continue
            found.append("cohort " + w + " " + m.group(1).lower())
        return tuple(found)

    def scope_tags_in(self, text: str, exclude: tuple[tuple[int, int], ...] = ()) -> frozenset[str]:
        out = set()
        for st in self.scope_tags:
            for p in st.patterns:
                for m in p.finditer(text):
                    if any(m.start() < e and s < m.end() for s, e in exclude):
                        continue
                    out.add(st.tag)
        return frozenset(out)


def _joined(tokens: list[Token], a: int, b: int) -> bool:
    """Tokens a..b are adjacent apart from stripped function words and '-'."""
    for k in range(a + 1, b):
        t = tokens[k]
        if t.kind == "word" and t.lower in STRIP:
            continue
        if t.kind == "punct" and t.text in "-–":
            continue
        return False
    return True


@lru_cache(maxsize=1)
def get_lexicon() -> Lexicon:
    return Lexicon(json.loads(_DATA.read_text(encoding="utf-8")),
                   json.loads(_HIERARCHY.read_text(encoding="utf-8")))


def load_lexicon_from(data: dict, hierarchy: Optional[dict] = None) -> Lexicon:
    return Lexicon(data, hierarchy)


_SCOPE_PHRASE = re.compile(
    r"\b(for|in|with|under|during|among|without|except|if|when|whenever|unless)\b\s+([^,;.?!]*?)"
    r"(?=[,;.?!]|\b(?:and|or|but|within|of|by|from|to|on|at|before|after|per|as|is|are|was|were|must|shall|may|will|can|should|who|which|that|than|for|in|with|under|during|among)\b|$)", re.I)
# A reference to the document itself ("for this policy", "in the above document"). Deliberately narrow: a demonstrative,
# optional words from a short fixed list, then a document noun. "for the Pharmacy handbook" is NOT matched (Pharmacy is
# not in the list), so a group name hidden inside a document name still fails closed.
_DOCUMENT_SELF_REFERENCE = re.compile(
    r"^(?:this|that|these|those|the)\s+(?:(?:test|sample|current|present|above|following|attached|given|aforementioned|"
    r"mentioned|said|official)\s+)*(?:documents?|policy|policies|regulations?|handbook|manual|guidelines?|circular|"
    r"notice|syllabus|ordinance|rulebook|text|file|page|section|clause|paragraph)$", re.I)
_SCOPE_STOP = frozenset("the a an each every all any this that these those their our your my its is are be of to "
                        "one two three four five six seven eight nine ten".split())
_SCOPE_GENERIC = frozenset("""university universities college colleges institute institution campus student students course courses
subject subjects programme programmes program programs semester semesters academic year years exam exams examination
examinations everyone order appear class classes instalment instalments installment installments advance full time times""".split())

_COHORT_NOUN = re.compile(r"\b(students?|candidates?|scholars?|residents?|learners?|applicants?|trainees?|interns?|faculty|staff)\b", re.I)
_COHORT_OK = frozenset("""of for to by with and or but nor so as at in on from per than that which who whom whose when where
all every each any these those such our their its my your his her new existing current enrolled registered regular eligible
admitted concerned respective individual ensure ensures require requires required allow allows permit permits inform
informs notify notifies advise advises tell tells encourage encourages expect expects help helps enable enables prevent
prevents supervise supervises teach teaches no only also both either neither not""".split())

BOUND_MIN_WORDS = frozenset({"minimum", "min", "lowest", "least", "floor"})
BOUND_MAX_WORDS = frozenset({"maximum", "max", "highest", "most", "ceiling", "cap", "upper", "utmost"})


def bound_from_words(words) -> Optional[str]:
    """'min' / 'max' / 'conflict' / None from an iterable of lower-case words."""
    ws = set(words)
    a, b = bool(ws & BOUND_MIN_WORDS), bool(ws & BOUND_MAX_WORDS)
    if a and b:
        return "conflict"
    return "min" if a else ("max" if b else None)
