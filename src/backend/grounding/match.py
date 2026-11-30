"""
Offline question-frame vs fact matching.

`slot_consistent` means exactly this and no more: the question's relation id
equals the fact's relation id; the value type, bound and scope agree; the fact
is asserted (not negated, not inside a condition clause); and it was attached
to its relation by the conservative rules in facts.py. It is NOT semantic
entailment and NOT a statement that the document is true.

Nothing here looks at keyword overlap. Unknown or ambiguous relations or
groups, on either side, are never support.

SCOPE (Slice 2a). Each fact and each question has a set of scope tags (groups such as `lab`, `pg`,
`engineering`). Only mappings listed in scope_hierarchy.json AND confirmed by a named person are used to say
that one group is part of another; with none confirmed, tags only match themselves.

  * A fact APPLIES to a question when all its tags are among the question's tags (or their confirmed
    broader groups). A fact with no tags is a general rule and applies to every question.
  * Among applicable facts the MOST SPECIFIC (most tags) is used. Two of equal specificity with different
    values are an explicit CONFLICT: neither is chosen.
  * A general rule used for a question about a group is labelled `answer_scope == "general_rule"`.
  * A fact limited to a narrower group, or to a group not known to be related to the question's group (no
    confirmed mapping), is not used for it, but a different value there is reported as a scope exception
    (the question's group might be covered by it; that is not assumed away). A fact limited to a group the lexicon does not know is never read as a
    general fact: it is excluded and reported as an exception of unknown group.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from .facts import Fact
from .lexicon import Lexicon, get_lexicon
from .question import QuestionFrame

_PRIORITY = [
    "not_value_question", "unknown_relation", "ambiguous_relation", "bound_conflict_in_question",
    "value_type_conflict", "scope_unrecognised_question", "no_facts", "conflicting_evidence",
    "scope_unrecognised_fact", "scope_narrower", "scope_other_group", "bound_mismatch", "negated",
    "conditional", "relation_mismatch",
]


@dataclass(frozen=True)
class Assessment:
    status: str  # slot_consistent | unsupported | conflict | not_applicable
    reasons: tuple[str, ...]
    supporting: tuple[Fact, ...] = ()
    closest_relation: Optional[str] = None
    has_conditions: bool = False
    has_scope_exceptions: bool = False  # a narrower-group or unknown-group fact with a different value exists
    answer_scope: Optional[str] = None  # "exact" | "general_rule" (only when slot_consistent)
    exceptions: tuple[Fact, ...] = ()
    conflicts: tuple[Fact, ...] = ()

    @property
    def supported(self) -> bool:
        return self.status == "slot_consistent"


def _fact_reasons(frame: QuestionFrame, f: Fact, lex: Lexicon) -> list[str]:
    if not f.resolved:
        return [f"fact_{f.relation_status}"]
    if f.relation_id != frame.relation_id:
        return ["relation_mismatch"]
    out: list[str] = []
    spec = lex.relations[frame.relation_id]
    if f.value.kind not in spec.value_types:
        out.append("value_type_conflict")
    if f.scope_unrecognised:
        out.append("scope_unrecognised_fact")          # an unknown group is never a general fact
    elif not f.qualifiers <= lex.closure(frame.qualifiers):
        # limited to a group the question is not about: narrower than it, or a different group
        narrower = frame.qualifiers <= lex.closure(f.qualifiers)
        out.append("scope_narrower" if narrower else "scope_other_group")
    if spec.bound == "explicit":
        if frame.bound in (None, "conflict") or f.bound in (None, "conflict") or frame.bound != f.bound:
            out.append("bound_mismatch")
    if f.negated:
        out.append("negated")
    if f.in_condition:
        out.append("conditional")
    return out


def assess(frame: QuestionFrame, facts: Iterable[Fact], lexicon: Optional[Lexicon] = None) -> Assessment:
    lex = lexicon or get_lexicon()
    facts = list(facts)
    if not frame.is_value_question:
        return Assessment("not_applicable", ("not_value_question",))
    if frame.relation_status == "unknown":
        return Assessment("unsupported", ("unknown_relation",))
    if frame.relation_status == "ambiguous":
        return Assessment("unsupported", ("ambiguous_relation",))
    if frame.relation_status == "bound_conflict":
        return Assessment("unsupported", ("bound_conflict_in_question",))
    if frame.relation_status == "value_type_conflict":
        return Assessment("unsupported", ("value_type_conflict",))
    if not frame.resolved:
        return Assessment("unsupported", ("unknown_relation",))
    if frame.unrecognised_scope:
        return Assessment("unsupported", ("scope_unrecognised_question",))
    if not facts:
        return Assessment("unsupported", ("no_facts",))

    applicable: list[Fact] = []
    exception_pool: list[Fact] = []
    reasons: set[str] = set()
    closest: Optional[str] = None
    for f in facts:
        r = _fact_reasons(frame, f, lex)
        if not r:
            applicable.append(f)
            continue
        reasons.update(r)
        if f.resolved and f.relation_id == frame.relation_id and set(r) <= {"scope_narrower", "scope_other_group", "scope_unrecognised_fact"}:
            exception_pool.append(f)
        if closest is None and f.candidate_relation and f.candidate_relation != frame.relation_id:
            closest = f.candidate_relation
    if not applicable:
        ordered = tuple(c for c in _PRIORITY if c in reasons) or tuple(sorted(reasons))
        return Assessment("unsupported", ordered, (), closest)

    best = max(len(f.qualifiers) for f in applicable)            # most specific applicable rule wins
    chosen = [f for f in applicable if len(f.qualifiers) == best]
    if len({f.value.key for f in chosen}) > 1:
        return Assessment("conflict", ("conflicting_evidence",), (), closest, conflicts=tuple(chosen))
    keys = {f.value.key for f in chosen}
    exceptions = tuple(f for f in exception_pool if f.value.key not in keys)
    scope = "exact" if all(f.qualifiers == frame.qualifiers for f in chosen) else "general_rule"
    return Assessment("slot_consistent", (), tuple(chosen), closest,
                      has_conditions=any(f.conditions for f in chosen),
                      has_scope_exceptions=bool(exceptions), answer_scope=scope, exceptions=exceptions)
