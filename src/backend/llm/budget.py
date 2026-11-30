"""
Token budget for one prompt.

THE PROBLEM THIS SOLVES. A language model reads a fixed-size window (OLLAMA_NUM_CTX tokens). The
prompt AND the answer must both fit. If the prompt is too long, Ollama silently drops text from
the START of it, which is where the system prompt and security rules are. Before this module the
backend cut every passage at 2000 characters (losing most of a long chunk without telling anyone)
and never counted tokens at all.

THE BUDGET (all numbers are tokens):

    OLLAMA_NUM_CTX                                         the whole window, e.g. 4096
      - generation reserve  (RAG_GENERATION_TOKENS, 768)   kept free for the answer (sent as num_predict)
      - safety margin       (RAG_CONTEXT_SAFETY_TOKENS)    tokenizer differences, template tokens
      = input budget                                       the most the prompt may use
          - system prompt        always sent in full, never shortened
          - chat-template overhead
          - the question and the fixed <passages>/<question> frame
      = evidence budget                                    what is left for retrieved passages

HOW EVIDENCE IS CHOSEN. Passages arrive ranked by similarity. They are considered in that order:
  1. A passage that fits (within RAG_PASSAGE_TOKENS and what is left) goes in WHOLE.
  2. A longer one is shortened by keeping its best SEGMENTS (sentence groups), ranked by how many
     of the question's words they contain, shown in their original order. Every gap is marked
     "[... text omitted ...]" and the passage is tagged complete="false". Nothing is cut silently.
  3. A passage that does not fit at all is left out and counted as omitted.
If not even one passage can be included, ContextBudgetExceeded is raised BEFORE Ollama is called
and the API answers `needs_review` with error_code `context_budget_exceeded`.

CITATION INTEGRITY. Passages are numbered 1..n over only what is really sent. The model can cite
only those numbers, and each cited source carries the exact text that was supplied, not the
original chunk.

The returned diagnostics (numbers and chunk ids only, never text) go to the audit log.
"""

import math
import re
from dataclasses import dataclass, replace as dataclass_replace, is_dataclass
from types import SimpleNamespace

from llm import config, prompt
from llm.errors import ContextBudgetExceeded
from llm.tokens import estimate_tokens, raw_tokens, template_overhead

ESTIMATOR = "heuristic-v1"
MIN_PARTIAL_TOKENS = 80      # a shortened passage smaller than this is not worth sending
SEGMENT_TOKENS = 120         # target size of one segment when a long chunk is shortened
SEPARATOR_TOKENS = estimate_tokens("\n") + 1   # the line breaks around a block; +1 absorbs rounding
MAX_LISTED_PASSAGES = 10     # passages itemised in the audit diagnostics

_STOP = frozenset(
    "the and for are was were with that this from have has had not but you your what when where which who whom "
    "how why can could should would will shall may might must does did doing done into onto over under about "
    "than then them they their there these those its our out any all each per via".split()
)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class SuppliedPassage:
    """One passage exactly as it is sent to the model."""

    hit: object              # the retrieved chunk this came from
    number: int              # 1-based number the model cites
    filename: str
    page_number: int | None
    text: str                # the text that was actually sent (cleaned, possibly shortened)
    complete: bool           # False when text is only part of the chunk
    tokens: int              # estimated tokens of the whole rendered block
    chars_available: int
    rank: int                # position among the retrieved passages (1 = most similar)

    def as_cited_hit(self):
        """The retrieved chunk with its text replaced by what the model actually saw."""
        if is_dataclass(self.hit):
            return dataclass_replace(self.hit, text=self.text)
        return self.hit


@dataclass(frozen=True)
class ContextPlan:
    messages: list
    passages: list           # SuppliedPassage, in citation-number order
    diagnostics: dict


# ----------------------------------------------------------------------------- segments

def _question_terms(question: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]{3,}", question.lower()) if word not in _STOP}


def split_segments(text: str, limit: int) -> list[str]:
    """Group sentences into segments of about `limit` estimated tokens. Never splits inside a word."""
    segments: list[str] = []
    current: list[str] = []
    current_tokens = 0

    def flush():
        nonlocal current, current_tokens
        if current:
            segments.append(" ".join(current))
        current, current_tokens = [], 0

    for part in _SENTENCES.split(text):
        part = part.strip()
        if not part:
            continue
        tokens = estimate_tokens(part)
        if tokens > limit:                       # one very long sentence: split on words
            flush()
            words, piece = part.split(), []
            for word in words:
                if piece and estimate_tokens(" ".join(piece + [word])) > limit:
                    segments.append(" ".join(piece))
                    piece = []
                piece.append(word)
            if piece:
                segments.append(" ".join(piece))
        elif current_tokens + tokens > limit:
            flush()
            current, current_tokens = [part], tokens
        else:
            current.append(part)
            current_tokens += tokens
    flush()
    return segments


def _assemble(segments: list[str], chosen: set[int]) -> str:
    """Chosen segments in original order, with a visible marker at every gap and at cut edges."""
    pieces: list[str] = []
    previous = -1
    for index in sorted(chosen):
        if index != previous + 1:
            pieces.append(prompt.OMISSION_MARKER)
        pieces.append(segments[index])
        previous = index
    if previous != len(segments) - 1:
        pieces.append(prompt.OMISSION_MARKER)
    return "\n".join(pieces)


def shorten(text: str, question: str, cap_tokens: int) -> tuple[str, int, int]:
    """
    Keep the segments of `text` that best match the question, within `cap_tokens`.
    Returns (shortened text with visible omission markers, segments kept, segments in total);
    the text is empty if even the best segment cannot fit.
    """
    segments = split_segments(text, min(SEGMENT_TOKENS, max(20, cap_tokens // 2)))
    terms = _question_terms(question)
    scored = []
    for index, segment in enumerate(segments):
        words = set(re.findall(r"[a-z0-9]{3,}", segment.lower()))
        scored.append((-len(terms & words), index))   # most matching question words first, then earliest
    chosen: set[int] = set()
    for _, index in sorted(scored):
        trial = chosen | {index}
        if estimate_tokens(_assemble(segments, trial)) <= cap_tokens:
            chosen = trial
    if not chosen:
        return "", 0, len(segments)
    return _assemble(segments, chosen), len(chosen), len(segments)


# ----------------------------------------------------------------------------- the plan

def _fail(reason: str, diagnostics: dict):
    diagnostics["outcome"] = "context_budget_exceeded"
    raise ContextBudgetExceeded(reason, diagnostics)


def plan_context(question: str, hits: list) -> ContextPlan:
    """Choose the evidence that fits the budget and build the messages. Raises ContextBudgetExceeded."""
    num_ctx = config.num_ctx()
    generation = config.generation_tokens()
    safety = config.safety_tokens()
    input_budget = num_ctx - generation - safety

    system_tokens = estimate_tokens(prompt.SYSTEM_PROMPT)
    shell_tokens = estimate_tokens(prompt.render_user_message(question, []))
    overhead = template_overhead()
    evidence_budget = input_budget - system_tokens - shell_tokens - overhead

    candidates = hits[: config.context_passages()]
    diagnostics = {
        "estimator": ESTIMATOR, "safety_factor": config.token_safety_factor(),
        "num_ctx": num_ctx, "generation_reserve": generation, "safety_margin": safety,
        "input_budget": input_budget, "template_overhead": overhead,
        "system_tokens": system_tokens, "question_tokens": shell_tokens, "evidence_budget": evidence_budget,
        "passages_considered": len(candidates), "passages_not_considered": len(hits) - len(candidates),
        "passages_full": 0, "passages_partial": 0, "passages_omitted": 0,
        "chars_available": 0, "chars_supplied": 0, "truncated": False, "passages": [],
    }

    if evidence_budget < MIN_PARTIAL_TOKENS:
        if system_tokens + overhead > input_budget:
            reason = (f"The context window of {num_ctx} tokens is too small for the system instructions "
                      f"({system_tokens} tokens) plus room for the answer. Raise OLLAMA_NUM_CTX.")
        elif shell_tokens > input_budget // 2:
            reason = "The question is too long to leave room for evidence within the context window."
        else:
            reason = (f"Only {max(evidence_budget, 0)} tokens remain for evidence in a {num_ctx}-token window. "
                      f"Raise OLLAMA_NUM_CTX or lower RAG_GENERATION_TOKENS.")
        _fail(reason, diagnostics)

    supplied: list[SuppliedPassage] = []
    itemised: list[dict] = []
    remaining = evidence_budget
    for rank, hit in enumerate(candidates, start=1):
        cleaned = prompt.clean_passage_text(hit.text)
        available = len(cleaned)
        number = len(supplied) + 1
        frame = SimpleNamespace(filename=hit.filename, page_number=hit.page_number, complete=False)
        frame_tokens = estimate_tokens(prompt.render_passage(number, frame, "")) + SEPARATOR_TOKENS
        body_cap = min(remaining, config.passage_tokens()) - frame_tokens

        text, complete = None, True
        if estimate_tokens(cleaned) <= body_cap:
            text = cleaned
        elif body_cap >= MIN_PARTIAL_TOKENS:
            short, kept, total = shorten(cleaned, question, body_cap)
            if short:
                text, complete = short, False
        entry = {"rank": rank, "chunk_id": getattr(hit, "chunk_id", None), "chars_available": available}
        if text is None:
            diagnostics["passages_omitted"] += 1
            itemised.append({**entry, "status": "omitted", "chars_supplied": 0, "tokens": 0})
            continue
        shown = SimpleNamespace(filename=hit.filename, page_number=hit.page_number, complete=complete)
        tokens = estimate_tokens(prompt.render_passage(number, shown, text)) + SEPARATOR_TOKENS
        remaining -= tokens
        supplied.append(SuppliedPassage(hit, number, hit.filename, hit.page_number, text, complete,
                                        tokens, available, rank))
        diagnostics["passages_full" if complete else "passages_partial"] += 1
        itemised.append({**entry, "status": "full" if complete else "partial",
                         "chars_supplied": len(text), "tokens": tokens})

    messages = _messages(question, supplied)
    # Guard: the pieces were costed separately (an over-estimate), but verify the real prompt anyway.
    while supplied and _prompt_tokens(messages) > input_budget:
        dropped = supplied.pop()
        diagnostics["passages_omitted"] += 1
        diagnostics[("passages_full" if dropped.complete else "passages_partial")] -= 1
        itemised[dropped.rank - 1].update(status="omitted", chars_supplied=0, tokens=0)
        messages = _messages(question, supplied)

    diagnostics["chars_available"] = sum(item["chars_available"] for item in itemised)
    diagnostics["chars_supplied"] = sum(item["chars_supplied"] for item in itemised)
    diagnostics["truncated"] = bool(diagnostics["passages_partial"] or diagnostics["passages_omitted"])
    diagnostics["passages"] = itemised[:MAX_LISTED_PASSAGES]

    if not supplied:
        _fail("None of the retrieved passages could be fitted into the context window "
              "together with the instructions and room for the answer.", diagnostics)

    prompt_tokens = _prompt_tokens(messages)
    diagnostics.update(evidence_tokens=sum(p.tokens for p in supplied), prompt_tokens_estimated=prompt_tokens,
                       headroom=input_budget - prompt_tokens, outcome="planned")
    return ContextPlan(messages=messages, passages=supplied, diagnostics=diagnostics)


def _messages(question: str, supplied: list[SuppliedPassage]) -> list[dict]:
    blocks = [prompt.render_passage(p.number, p, p.text) for p in supplied]
    return [{"role": "system", "content": prompt.SYSTEM_PROMPT},
            {"role": "user", "content": prompt.render_user_message(question, blocks)}]


def _prompt_tokens(messages: list[dict]) -> int:
    return sum(estimate_tokens(m["content"]) for m in messages) + template_overhead(len(messages))
