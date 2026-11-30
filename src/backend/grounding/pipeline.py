"""
The grounding GATE for /query (Slice 2a). Pure Python: it imports nothing from the application, takes retrieved
chunks by duck typing (objects with .text, .chunk_id; dataclass copies are made with replace()) and returns a plain
result. It never calls a model, the network or the database.

What the gate decides, for a question and the chunks retrieval returned:
  pass            a fact of the right relation, value type, bound and scope exists; `evidence` holds small windows
  refuse          no such fact (reason code says why); the model is not called
  conflict        two applicable facts of equal specificity disagree; neither is chosen
  extractive_only the question is not a value question; unchecked model prose is not allowed (quoting is Slice 2b)
  error           the checks themselves failed; callers must fail closed when enforcing

These are rule-based structural consistency checks, not semantic entailment and not verification that anything is
true. In shadow mode the caller ignores the decision except to log it.
"""

from __future__ import annotations

from dataclasses import dataclass, field, is_dataclass, replace
from typing import Any, Optional

from .extractive import Extract, compose_extract
from .facts import Fact, extract_document_facts
from .lexicon import Lexicon, get_lexicon
from .match import Assessment, assess
from .question import extract_question_frame
from .validate import Validation, validate
from .windows import build_window

REFUSAL_TEXT = {
    "unknown_relation": "This looks like a question about a specific value, but the platform cannot yet check "
                        "that kind of question against the documents, so no answer was given.",
    "ambiguous_relation": "The question asks about more than one thing at once, so it cannot be matched to a "
                          "single rule. Ask about one rule at a time.",
    "bound_conflict_in_question": "The question mixes a minimum and a maximum, so it cannot be matched to a single rule.",
    "value_type_conflict": "The question asks for a kind of value (for example a date) that this rule does not have.",
    "scope_unrecognised_question": "The question names a group the platform does not recognise, so it cannot tell "
                                   "which rule applies to it.",
    "no_facts": "The retrieved passages do not state a value that answers this question.",
    "relation_mismatch": "The retrieved passages contain figures, but not for what was asked.",
    "scope_narrower": "The retrieved passages state this only for a specific group, not for the group asked about.",
    "scope_other_group": "The retrieved passages state this only for a different group than the one asked about.",
    "scope_unrecognised_fact": "The retrieved passages state this only for a group the platform does not recognise, "
                               "so they were not treated as a general rule.",
    "bound_mismatch": "The retrieved passages give a different kind of limit (for example a maximum) than the one asked about.",
    "negated": "The retrieved passages say the opposite or an exception, not the rule asked about.",
    "conditional": "The retrieved passages mention this only as a condition, not as the rule asked about.",
    "conflicting_evidence": "The retrieved passages give different values for this at the same level of detail, "
                            "so no value was chosen. The sources are listed.",
    "not_value_question": "This type of question can only be answered by quoting the documents, so no generated "
                          "answer was given.",
    "no_extract": "No sentence in the retrieved passages mentions enough of the terms in the question to quote, "
                  "so no answer was given.",
    "grounding_error": "The answer checks could not run, so no answer was given.",
}
ANSWER_WITHHELD_TEXT = ("The generated answer could not be matched sentence by sentence to the retrieved passages, so "
                        "it was withheld. The retrieved sources are listed.")
VALIDATION_ERROR_TEXT = "The answer checks could not run, so the generated answer was withheld. The retrieved sources are listed."
GENERAL_RULE_LABEL = ("General rule: the retrieved passages state this rule for everyone and give no separate rule "
                      "for the group you asked about.")
DEFAULT_REFUSAL = "The retrieved passages do not support an answer to this question."


def refusal_text(reason: str) -> str:
    if reason.startswith("fact_"):
        reason = "no_facts"
    return REFUSAL_TEXT.get(reason, DEFAULT_REFUSAL)


@dataclass(frozen=True)
class GateResult:
    mode: str
    decision: str  # pass | refuse | conflict | extractive_only | error
    reason: str = ""
    qtype: str = ""
    relation_id: Optional[str] = None
    answer_scope: Optional[str] = None
    closest_relation: Optional[str] = None
    evidence: tuple = ()                    # hits (windows) to give the model when decision == "pass"
    counts: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    mode_valid: bool = True

    def audit(self) -> dict:
        """Codes, ids from the lexicon, booleans and counts only. Never question, passage or answer text."""
        lex = get_lexicon()
        out: dict[str, Any] = {"mode": self.mode, "enforced": self.mode == "enforce", "mode_valid": self.mode_valid,
                               "decision": self.decision, "reason": self.reason, "qtype": self.qtype,
                               "relation": lex.code(self.relation_id), "answer_scope": self.answer_scope,
                               "closest_relation": lex.code(self.closest_relation)}
        out.update(self.counts)
        out.update(self.flags)
        return {f"grounding_{k}": v for k, v in out.items()}   # flat, prefixed scalars for the audit context


def run_gate(question: str, hits: list, *, mode: str, mode_valid: bool = True,
             lexicon: Optional[Lexicon] = None) -> GateResult:
    """Never raises: a failure becomes decision == 'error' so callers can fail closed."""
    try:
        return _run(question, hits, mode, mode_valid, lexicon or get_lexicon())
    except Exception as error:  # noqa: BLE001 - the gate must never take /query down
        return GateResult(mode=mode, decision="error", reason="grounding_error", mode_valid=mode_valid,
                          flags={"error_type": type(error).__name__})


def _run(question: str, hits: list, mode: str, mode_valid: bool, lex: Lexicon) -> GateResult:
    frame = extract_question_frame(question, lex)
    base = dict(mode=mode, qtype=frame.qtype, relation_id=frame.relation_id, mode_valid=mode_valid)
    if not frame.is_value_question:
        return GateResult(decision="extractive_only", reason="not_value_question", counts={"hits": len(hits)}, **base)

    pairs: list[tuple[int, Fact]] = []
    for i, hit in enumerate(hits):
        pairs.extend((i, f) for f in extract_document_facts(hit.text, lex))
    a: Assessment = assess(frame, [f for _, f in pairs], lex)
    counts = {"hits": len(hits), "facts": len(pairs), "facts_resolved": sum(1 for _, f in pairs if f.resolved),
              "applicable": len(a.supporting), "exceptions": len(a.exceptions), "conflicting": len(a.conflicts)}
    flags = {"has_conditions": a.has_conditions, "has_scope_exceptions": a.has_scope_exceptions}

    if a.status == "slot_consistent":
        wanted = {id(f) for f in (*a.supporting, *a.exceptions)}
        per_hit: dict[int, set[int]] = {}
        for i, f in pairs:
            if id(f) in wanted:
                per_hit.setdefault(i, set()).add(f.sentence_start)
        evidence = []
        for i, starts in sorted(per_hit.items()):
            text = build_window(hits[i].text, starts)
            if text:
                evidence.append(replace(hits[i], text=text) if is_dataclass(hits[i]) else hits[i])
        counts["windows"] = len(evidence)
        return GateResult(decision="pass", answer_scope=a.answer_scope, closest_relation=a.closest_relation,
                          evidence=tuple(evidence), counts=counts, flags=flags, **base)
    if a.status == "conflict":
        return GateResult(decision="conflict", reason="conflicting_evidence", closest_relation=a.closest_relation,
                          counts=counts, flags=flags, **base)
    return GateResult(decision="refuse", reason=a.reasons[0] if a.reasons else "no_facts",
                      closest_relation=a.closest_relation, counts=counts, flags=flags, **base)


# ----------------------------------------------------------------------------------------------- Slice 2b

def extract_for(question: str, hits: list) -> Extract:
    """Quoted sentences for a non-value question. Never raises; a failure is an empty extract."""
    try:
        return compose_extract(question, hits)
    except Exception:  # noqa: BLE001
        return Extract(reason="extract_error")


def check_answer(question: str, answer: Any) -> Validation:
    """
    Validate a generated answer (an object with .text, .cited_hits and .context_hits) against the evidence the model
    was given. Never raises. The claims and sentences are checked in grounding/validate.py.
    """
    try:
        cited = [getattr(h, "chunk_id", None) for h in getattr(answer, "cited_hits", [])]
        return validate(question, answer.text, cited, list(answer.context_hits))
    except Exception as error:  # noqa: BLE001
        return Validation("error", "validator_error", type(error).__name__.lower())


def validated_sources(validation: Validation, answer: Any) -> list[dict]:
    """
    Citations rebuilt from the exact supporting sentences (one per sentence, deduplicated), so a citation never shows
    more than what supported a claim and never lists a passage that supported nothing.
    """
    hits = list(answer.context_hits)
    out, seen = [], set()
    for i, start, end in validation.supports:
        if (i, start, end) in seen:
            continue
        seen.add((i, start, end))
        hit = hits[i]
        sentence = hit.text[start:end]
        shown = replace(hit, text=sentence) if is_dataclass(hit) else hit
        out.append(shown.to_source(excerpt_chars=max(len(sentence), 1)))
    return out


def served_text(text: str, gate: GateResult) -> str:
    """The model's answer, with the general-rule label in front when no rule for the asked group exists (D1)."""
    return f"{GENERAL_RULE_LABEL}\n\n{text}" if gate.answer_scope == "general_rule" else text
