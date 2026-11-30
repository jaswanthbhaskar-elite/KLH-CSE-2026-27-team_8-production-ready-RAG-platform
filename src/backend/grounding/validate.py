"""
Answer validation (Slice 2b). Deterministic and offline: no model, no network, no database.

Given the model's answer text and the evidence the model was given, every sentence of the answer must be one of

  claim     a value claim that the rule-based matcher (match.assess) finds consistent with an evidence fact of the
            same relation, value type, comparator, scope and negation, with its conditions present in the answer;
  quoted    a sentence that appears word for word in an evidence sentence (and carries no unchecked value claim);

anything else is UNCHECKED, and a single unchecked, unsupported or uncertain sentence rejects the WHOLE answer.

What this is not: these are rule-based STRUCTURAL consistency checks over a reviewed lexicon. They are not
semantic entailment and not verification that anything is true. Keyword overlap is used only as an additional
NECESSARY condition (an answer sentence may not bring in content words that its supporting evidence sentence and
the question do not contain); it is never sufficient on its own. Whatever the rules cannot parse or attach
unambiguously fails closed. Known limits are listed in docs/GROUNDING_SLICE2B.md.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, Optional

from .facts import Fact, extract_document_facts, extract_facts
from .lexicon import BOUND_MAX_WORDS, BOUND_MIN_WORDS, Lexicon, get_lexicon
from .match import assess
from .question import QuestionFrame, extract_question_frame
from .text import parse_values, split_sentences, stem, tokenize

LEVEL_ORDER = {"unchecked": 0, "quoted": 1, "slot_consistent": 2}   # never "verified"

_CITE = re.compile(r"\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]")
_BULLET = re.compile(r"^\s*(?:[-*•●]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])\s+")
_NON_WORD = re.compile(r"[\W_]+")
_COND_MARK = re.compile(r"\b(unless|except(?:ing)?|excluding|provided|if|in\s+case|subject\s+to|only\s+when|other\s+than|"
                        r"apart\s+from|barring|when(?:ever)?|where)\b", re.I)

MIN_QUOTE_WORDS = 4          # shorter fragments only count as quoted when they equal a whole evidence sentence
MAX_NOVEL_WORDS = 0          # content words a claim sentence may add that the evidence and the question lack
CONDITION_OVERLAP = 0.8      # share of a condition's content words that the answer must contain

_STOP = frozenset("""a an the is are was were be been being am of for to in on at by with and or nor but so as from into
onto over under about above below between per via than then that this these those there their they them it its
what which who whom whose when where why how do does did done can could may might should shall will would must
has have had having not no yes also only just any all each every both either some such own same other another more
most less least very much many few one two three four five six seven eight nine ten first second third
according stated states state say says said given following above provided passage passages document documents
rule rules policy policies requirement requirements required require requires need needs needed
student students candidate candidates course courses semester semesters university college institute programme
program academic year years time times value amount number total per cent percent percentage rupee rupees rs inr
day days week weeks month months hour hours mark marks credit credits cgpa sgpa gpa score minimum maximum min max
atleast least most exceed exceeds exceeding below above equal equals set fixed applicable apply applies
please note however therefore thus hence you your yours he she we us him her his our ours i me my""".split())
_UNIT_WORDS = frozenset("percent percentage rupee rs inr day week month year hour mark credit cgpa sgpa gpa".split())


# ----------------------------------------------------------------------------------------- result types

@dataclass(frozen=True)
class SentenceResult:
    kind: str                 # claim | quoted | unchecked | skipped
    level: str                # slot_consistent | quoted | unchecked
    code: str = ""            # reason code when the sentence rejects the answer ("" = fine)
    detail: str = ""
    claims: int = 0
    claims_ok: int = 0


@dataclass(frozen=True)
class Validation:
    outcome: str                                  # accepted | rejected | error | skipped
    reason: str = ""
    detail: str = ""
    level: str = "unchecked"
    counts: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    supports: tuple = ()                          # (hit_index, start, end): the exact supporting sentences
    sentences: tuple = ()                         # SentenceResult per sentence (codes only, never text)

    @property
    def accepted(self) -> bool:
        return self.outcome == "accepted"

    def audit(self) -> dict:
        """Codes, booleans and counts only: never question, evidence or answer text."""
        out: dict[str, Any] = {"outcome": self.outcome, "reason": self.reason, "detail": self.detail,
                               "level": self.level}
        out.update(self.counts)
        out.update(self.flags)
        return {f"grounding_val_{k}": v for k, v in out.items()}


_SKIPPED = Validation(outcome="skipped", reason="not_run")


# ----------------------------------------------------------------------------------------- helpers

def _norm(text: str) -> str:
    return _NON_WORD.sub(" ", text.lower()).strip()


def _content_stems(text: str, lex: Lexicon, relation_ids=()) -> set[str]:
    exempt = set(_UNIT_WORDS) | set(BOUND_MIN_WORDS) | set(BOUND_MAX_WORDS)
    for rid in relation_ids:
        spec = lex.relations.get(rid)
        if spec:
            for head in spec.heads:
                exempt.update(stem(w) for w in head)
    out = set()
    value_spans = [(v.start, v.end) for v in parse_values(text)]       # "seventy-five percent" is a value, not content
    for t in tokenize(text):
        if t.kind != "word" or len(t.text) < 3:
            continue
        if any(a <= t.start and t.end <= b for a, b in value_spans):
            continue
        s = stem(t.text)
        if t.lower in _STOP or s in _STOP or s in exempt or t.lower in exempt:
            continue
        if lex.scope_tags_in(t.text):               # a recognised group word: its scope is checked separately
            continue
        out.add(s)
    return out


def _direction(f: Fact, lex: Lexicon) -> Optional[str]:
    c = f.comparator
    if c in ("ge", "gt"):
        return "min"
    if c in ("le", "lt"):
        return "max"
    if c == "eq":
        return "eq"
    if f.bound in ("min", "max"):
        return f.bound
    spec = lex.relations.get(f.relation_id) if f.relation_id else None
    return spec.bound if spec and spec.bound in ("min", "max") else None


def _comparator_ok(claim: Fact, ev: Fact, lex: Lexicon) -> bool:
    """Same direction and, where both state one, the same strictness (at least vs more than). Fails closed."""
    if _direction(claim, lex) != _direction(ev, lex):
        return False
    natural = {"min": "ge", "max": "le"}
    spec = lex.relations.get(claim.relation_id)
    inherent = spec.bound if spec and spec.bound in ("min", "max") else None
    for a, b in ((claim.comparator, ev.comparator), (ev.comparator, claim.comparator)):
        if a is not None and b is None:
            # one side adds an explicit comparator the other does not state: only the natural one implied by the
            # relation itself ("minimum attendance" == "at least") is accepted
            direction = _direction(claim if a == claim.comparator else ev, lex)
            if not (inherent and inherent == direction and a == natural.get(direction)):
                return False
    return not (claim.comparator and ev.comparator and claim.comparator != ev.comparator)


def _frame_for_claim(c: Fact) -> QuestionFrame:
    return QuestionFrame(text="", qtype="value", relation_status="resolved", relation_id=c.relation_id,
                         candidates=(c.relation_id,), value_types=(c.value.kind,), bound=c.bound,
                         qualifiers=c.qualifiers, subject_terms=(), unrecognised_scope=tuple(c.scope_unrecognised))


def _condition_present(condition: str, answer_norm: str, answer_stems: set[str], lex: Lexicon) -> bool:
    cond_norm = _norm(condition)
    if cond_norm and cond_norm in answer_norm:
        return True
    words = _content_stems(condition, lex)
    if not words or not _COND_MARK.search(" " + answer_norm + " "):
        return False
    return len(words & answer_stems) / len(words) >= CONDITION_OVERLAP


# ----------------------------------------------------------------------------------------- the validator

class _Ctx:
    """Everything derived once from the question and the evidence the model was given."""

    def __init__(self, question: str, hits: list, cited_ids: list, lex: Lexicon):
        self.lex = lex
        self.frame = extract_question_frame(question, lex)
        self.q_stems = _content_stems(question, lex)
        self.hits = hits
        self.cited = set(cited_ids)
        self.sentences = [split_sentences(h.text) for h in hits]
        self.pairs: list[tuple[int, Fact]] = []
        for i, h in enumerate(hits):
            self.pairs.extend((i, f) for f in extract_document_facts(h.text, lex))
        self.facts = [f for _, f in self.pairs]
        self.owner = {id(f): i for i, f in self.pairs}
        self.hit_norm = [_norm(h.text) for h in hits]
        self.sent_norm = [[_norm(s.text) for s in ss] for ss in self.sentences]
        evidence_parsed = [v for h in hits for v in parse_values(h.text)]
        self.evidence_values = {(v.kind, _norm(v.raw)) for v in evidence_parsed}
        self.evidence_keys = {v.key for v in evidence_parsed if v.key}
        self.evidence_number_amounts = {v.amount for v in evidence_parsed if v.kind == "number" and v.amount is not None}
        self.q_assessment = (assess(self.frame, self.facts, lex)
                             if self.frame.is_value_question and self.frame.resolved else None)

    def span_of(self, hit_index: int, fact: Fact) -> tuple[int, int, int]:
        return (hit_index, fact.sentence_start, fact.sentence_end)

    def find_quote(self, text_norm: str) -> Optional[tuple[int, int, int]]:
        """Where `text_norm` appears word for word: (hit, start, end) of the enclosing evidence sentence."""
        if not text_norm:
            return None
        words = len(text_norm.split())
        for i, sents in enumerate(self.sentences):
            for s, n in zip(sents, self.sent_norm[i]):
                if n == text_norm or (words >= MIN_QUOTE_WORDS and f" {text_norm} " in f" {n} "):
                    return (i, s.start, s.end)
        return None


def _inherit_from_question(ctx: "_Ctx", text: str, claim: Fact) -> Optional[Fact]:
    """
    Value-only answers ("75 percent"): the answer names no relation, so it is read as the answer to the question as
    asked. Narrow on purpose. All of these must hold, otherwise nothing is inherited and the answer stays unresolved:
      * the sentence is one bare value (no content word besides the value, its unit and bound words);
      * the question is a value question that resolves to exactly ONE relation, with no unrecognised scope;
      * the value is of a type that relation can answer, and is not negated or conditional.
    The inherited claim then goes through every ordinary check (scope, unit, comparator, negation, conditions,
    exceptions, citations); `_check_sentence` additionally requires exactly one distinct supporting evidence sentence.
    """
    frame = ctx.frame
    if not (frame.is_value_question and frame.resolved and len(frame.candidates) == 1
            and frame.relation_id == frame.candidates[0] and not frame.unrecognised_scope):
        return None
    if claim.negated or claim.conditions or claim.in_condition or claim.scope_unrecognised or claim.qualifiers:
        return None
    if frame.value_types and claim.value.kind not in frame.value_types:
        return None
    if _content_stems(text, ctx.lex):
        return None
    return replace(claim, relation_id=frame.relation_id, relation_status="resolved", binding="question",
                   qualifiers=frame.qualifiers, bound=claim.bound or frame.bound)


def _check_sentence(ctx: _Ctx, raw: str, state: dict) -> SentenceResult:
    lex = ctx.lex
    text = _BULLET.sub("", raw).strip()
    text_norm = _norm(text)
    if not re.search(r"[A-Za-z0-9]", text):
        return SentenceResult("skipped", "slot_consistent")
    if text_norm in ("answer", "the answer"):
        return SentenceResult("skipped", "slot_consistent")

    facts = extract_facts(text, 0, lex)
    claim_facts = [f for f in facts if not f.in_condition and f.value.assertable]
    resolved = [f for f in claim_facts if f.resolved]
    unresolved = [f for f in claim_facts if not f.resolved]
    quote = ctx.find_quote(text_norm)
    own_values = [v for v in parse_values(text) if v.kind in ("percent", "money", "duration", "date", "number", "ratio",
                                                              "range", "time", "year")]

    # numbers that appear nowhere in the evidence are reported first (the clearest hallucination signature)
    for v in own_values:
        if not _value_in_evidence(ctx, v):
            return SentenceResult("unchecked", "unchecked", "claim_unsupported", "number_not_in_evidence",
                                  len(claim_facts), 0)

    if not claim_facts:
        if quote is not None:
            state["supports"].append(quote)
            return SentenceResult("quoted", "quoted")
        return SentenceResult("unchecked", "unchecked", "unchecked_statement", "not_quoted")

    value_only = False
    if unresolved and not resolved and len(claim_facts) == 1 and quote is None:
        inherited = _inherit_from_question(ctx, text, unresolved[0])
        if inherited is not None:
            resolved, unresolved, value_only = [inherited], [], True
            state["value_only"] += 1

    if unresolved and quote is None:
        return SentenceResult("unchecked", "unchecked", "claim_unresolved", "relation_not_identified",
                              len(claim_facts), 0)

    supporting_sentences: list[str] = []
    ok = 0
    for c in resolved:
        if c.negated:
            if quote is not None:
                ok += 1
                continue
            return SentenceResult("unchecked", "unchecked", "claim_unsupported", "claim_negated", len(claim_facts), ok)
        a = assess(_frame_for_claim(c), ctx.facts, lex)
        if a.status != "slot_consistent":
            detail = a.reasons[0] if a.reasons else "no_facts"
            return SentenceResult("unchecked", "unchecked", "claim_unsupported", detail, len(claim_facts), ok)
        matching = [f for f in a.supporting if f.value.key == c.value.key]
        if not matching:
            return SentenceResult("unchecked", "unchecked", "claim_unsupported", "value_mismatch", len(claim_facts), ok)
        if not any(_comparator_ok(c, f, lex) for f in matching):
            return SentenceResult("unchecked", "unchecked", "claim_unsupported", "comparator_mismatch", len(claim_facts), ok)
        good = [f for f in matching if _comparator_ok(c, f, lex)]
        if value_only:      # a bare value must be supported by exactly one distinct evidence sentence
            distinct = {_norm(ctx.hits[ctx.owner[id(f)]].text[f.sentence_start:f.sentence_end]) for f in good}
            if len(distinct) != 1:
                return SentenceResult("unchecked", "unchecked", "claim_unresolved", "value_only_ambiguous",
                                      len(claim_facts), ok)
        chunks = set()
        for f in good:
            i = ctx.owner[id(f)]
            state["supports"].append(ctx.span_of(i, f))
            chunks.add(getattr(ctx.hits[i], "chunk_id", None))
            state["conditions"].extend(f.conditions)
            supporting_sentences.append(ctx.hits[i].text[f.sentence_start:f.sentence_end])
        state["claim_chunks"].append(chunks)
        if c.relation_id == ctx.frame.relation_id:
            state["relation_claims"].append(c.value.key)
        ok += 1

    if quote is not None:
        state["supports"].append(quote)
        level = "slot_consistent" if resolved and not unresolved else "quoted"
        return SentenceResult("claim" if resolved else "quoted", level, claims=len(claim_facts), claims_ok=ok)

    # Necessary (never sufficient) condition: nothing the evidence and the question do not contain.
    allowed = ctx.q_stems | _content_stems(" ".join(supporting_sentences), lex, {c.relation_id for c in resolved})
    novel = _content_stems(text, lex, {c.relation_id for c in resolved}) - allowed
    if len(novel) > MAX_NOVEL_WORDS:
        return SentenceResult("unchecked", "unchecked", "unexplained_content", "extra_words", len(claim_facts), ok)
    return SentenceResult("claim", "slot_consistent", claims=len(claim_facts), claims_ok=ok)


def _value_in_evidence(ctx: _Ctx, v) -> bool:
    """The same number (by canonical key, so "75%" == "75 percent") or the same raw time/year/reference is in the evidence."""
    if v.key is not None and v.key in ctx.evidence_keys:
        return True
    if v.kind == "number" and v.amount is not None and v.amount in ctx.evidence_number_amounts:
        return True          # "24 credits" where the evidence says "24": the unit is checked against the relation later
    return (v.kind, _norm(v.raw)) in ctx.evidence_values


def validate_answer(question: str, answer_text: str, cited_chunk_ids: list, evidence_hits: list,
                    lexicon: Optional[Lexicon] = None) -> Validation:
    """Pure function. Raises nothing it can avoid, but callers should use `validate` which never raises."""
    lex = lexicon or get_lexicon()
    ctx = _Ctx(question, list(evidence_hits), list(cited_chunk_ids), lex)
    cleaned = _CITE.sub(" ", answer_text or "")
    sents = [cleaned[s.start:s.end] for s in split_sentences(cleaned) if not s.heading or re.search(r"\d", s.text)]
    state: dict = {"supports": [], "claim_chunks": [], "conditions": [], "relation_claims": [], "value_only": 0}
    results = [_check_sentence(ctx, s, state) for s in sents]
    real = [r for r in results if r.kind != "skipped"]

    cited_total = len(ctx.cited)
    counts = {"sentences": len(real), "claims": sum(r.claims for r in real), "claims_ok": sum(r.claims_ok for r in real),
              "quoted": sum(1 for r in real if r.kind == "quoted"),
              "unchecked": sum(1 for r in real if r.kind == "unchecked"),
              "cited": cited_total, "cited_ok": 0, "unused_citations": 0, "value_only": state["value_only"],
              "conditions_missing": 0, "exceptions_missing": 0, "evidence_hits": len(ctx.hits)}
    flags = {"general_rule": False}

    def reject(code: str, detail: str = "") -> Validation:
        return Validation("rejected", code, detail, "unchecked", counts, flags, (), tuple(results))

    if not real:
        return reject("empty_answer")
    for r in real:
        if r.code:
            return reject(r.code, r.detail)

    # conditions and exceptions of the rule that answers the question must appear in the answer
    answer_norm = _norm(cleaned)
    answer_stems = _content_stems(cleaned, lex)
    answer_value_keys = {v.key for v in parse_values(cleaned) if v.key}
    qa = ctx.q_assessment
    must_conditions = list(state["conditions"])
    if qa is not None and qa.status == "slot_consistent":
        for f in qa.supporting:
            must_conditions.extend(f.conditions)
        flags["general_rule"] = qa.answer_scope == "general_rule"
    missing = [c for c in dict.fromkeys(must_conditions) if not _condition_present(c, answer_norm, answer_stems, lex)]
    counts["conditions_missing"] = len(missing)
    if missing:
        return reject("condition_omitted")
    if qa is not None and qa.status == "slot_consistent":
        gone = [f for f in qa.exceptions if f.value.key not in answer_value_keys]
        counts["exceptions_missing"] = len(gone)
        if gone:
            return reject("exception_omitted")
        wanted = {f.value.key for f in qa.supporting}
        if not (wanted & set(state["relation_claims"])):
            return reject("no_claim_for_question")
    elif qa is not None:
        return reject("question_not_supported", qa.reasons[0] if qa.reasons else "")

    # citations: every claim must be supported by a passage the model cited
    support_chunks = {getattr(ctx.hits[i], "chunk_id", None) for i, _, _ in state["supports"]}
    if not ctx.cited:
        return reject("citation_mismatch", "no_citation")
    if not support_chunks & ctx.cited:
        return reject("citation_mismatch", "no_cited_passage_supports_answer")
    if any(not (chunks & ctx.cited) for chunks in state["claim_chunks"]):
        return reject("citation_mismatch", "claim_not_in_cited_passage")
    counts["cited_ok"] = len(support_chunks & ctx.cited)
    counts["unused_citations"] = len(ctx.cited - support_chunks)

    level = min((r.level for r in real), key=LEVEL_ORDER.get)
    spans = tuple(dict.fromkeys(state["supports"]))
    return Validation("accepted", "", "", level, counts, flags, spans, tuple(results))


def validate(question: str, answer_text: str, cited_chunk_ids: list, evidence_hits: list,
             lexicon: Optional[Lexicon] = None) -> Validation:
    """Never raises: a failure becomes outcome == 'error' so callers can fail closed when enforcing."""
    try:
        return validate_answer(question, answer_text, cited_chunk_ids, evidence_hits, lexicon)
    except Exception as error:  # noqa: BLE001 - validation must never take /query down
        return Validation("error", "validator_error", type(error).__name__.lower(), "unchecked",
                          {"sentences": 0, "claims": 0, "claims_ok": 0, "quoted": 0, "unchecked": 0, "cited": 0,
                           "cited_ok": 0, "unused_citations": 0, "value_only": 0, "conditions_missing": 0,
                           "exceptions_missing": 0, "evidence_hits": 0}, {"general_rule": False})
