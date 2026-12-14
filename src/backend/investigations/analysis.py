"""
The investigation pipeline.

    1. Retrieve   the existing governed retrieval service, one collection at a time (so every selected collection
                  is represented), with the platform's own relevance threshold. Nothing about ranking is changed.
    2. Extract    the model proposes claims. A claim is kept ONLY if its quote is found word for word in the
                  passage it names. Everything else is dropped and counted.
    3. Compare    the model proposes findings (possible contradiction / exception / possibly outdated / apparent
                  agreement). A finding is kept only if it points at real claims from enough different passages.
    4. Report     evidence, citations, signals, gaps and recommendations are built by this code from stored data.
                  The model contributes only the one-sentence summaries, and each is labelled as model-proposed.

What this is NOT: it does not establish that anything is true. A finding is a lead for a person to check, and every
finding carries review_status "needs_human_review". The only automatic cross-check is structural: whether the
quoted passages contain different figures, and whether the documents were uploaded on different dates. Neither is a
semantic judgement, and the report says so.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone

import database
from governance.access_control import ROLE_PERMISSIONS
from investigations import attributes as attr
from investigations import comparison, evidence, gathering, semantic
from investigations import classify, prompts
from investigations import runtime as investigator_runtime
from llm import config as llm_config
from llm import tokens
from llm.errors import ContextBudgetExceeded, InvalidModelResponse, LLMError
from retrieval import config as retrieval_config
from retrieval import repository as retrieval_repository
from retrieval.errors import RetrievalError
from retrieval.runtime import get_retrieval_service

REPORT_VERSION = 2
MAX_SCOPES = 4
MAX_QUESTION_CHARS = retrieval_config.MAX_QUESTION_CHARS
PASSAGES_PER_SCOPE = 5
MAX_PASSAGES = 12
MAX_CLAIMS_PER_PASSAGE = 6
MAX_BATCH_UNITS = 8                 # an upper bound only; what really limits a model call is the token budget (see evidence.plan_batches)
OUTPUT_TOKENS_PER_UNIT = 220        # room reserved in the model's reply for the claims of one evidence unit
MAX_GROUP_CLAIMS = 6
MAX_COMPARE_CLAIMS = 30
MAX_CLAIMS = 40
MAX_FINDINGS = 20
MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 240
MAX_CLAIM_CHARS = 300
MAX_SUMMARY_CHARS = 400
MAX_MODEL_GAPS = 5

DISCLAIMER = ("Findings are leads proposed by a language model and are not established facts. Each claim is backed by a quote "
              "found word for word in a retrieved passage, but whether two claims really conflict has not been checked by "
              "the system. A person must read the cited passages before relying on any finding.")

MODEL_KIND_TO_CLASS = {
    "possible_contradiction": "genuine_potential_contradiction", "possible_exception": "exception_relationship",
    "possibly_outdated": "temporal_difference", "apparent_agreement": "apparent_agreement",
}


class InvestigationError(Exception):
    def __init__(self, http_status: int, code: str, reason: str):
        super().__init__(reason)
        self.http_status, self.code, self.reason = http_status, code, reason


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _plain(text) -> str:
    return _collapse(re.sub(r"<[^>]*>", " ", str(text or "")))


MAX_REJECTED_RECORDED = 30
REJECT_REASONS = {
    **semantic.REASONS,
    "invalid_passage": "The model named a passage that was not part of this request, so there is nothing to check the quote against.",
    "bad_claim_text": "The claim text was empty or too long.",
    "quote_missing": "The model gave no quote for this claim.",
    "quote_too_short": f"The quote is shorter than {12} characters, which is too short to identify a statement.",
    "quote_too_long": f"The quote is longer than {240} characters. A claim must rest on a short exact quotation.",
    "quote_not_found": "The quote was not found word for word in the retrieved passage (checked ignoring spacing and capital letters), so the claim was not accepted.",
    "duplicate": "The same quote from the same passage was already accepted.",
    "passage_limit": "The limit of claims per passage was reached.",
    "claim_limit": "The limit of claims per run was reached.",
}


def _quote_problem(item: dict, quote: str | None, passage_text: str) -> str | None:
    """Why a proposed quote failed validation, or None if it was found."""
    if quote is not None:
        return None
    wanted = _collapse(str(item.get("quote") or ""))
    if not wanted:
        return "quote_missing"
    if len(wanted) < MIN_QUOTE_CHARS:
        return "quote_too_short"
    if len(wanted) > MAX_QUOTE_CHARS:
        return "quote_too_long"
    return "quote_not_found"


_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2010": "-", "\u2011": "-", "\u2013": "-"})   # same length, so offsets stay valid


def find_quote(quote: str, passage_text: str) -> str | None:
    """The quote as it appears in the passage (whitespace-collapsed, original case), or None if it is not there."""
    wanted = _collapse(quote)
    if len(wanted) < MIN_QUOTE_CHARS or len(wanted) > MAX_QUOTE_CHARS:
        return None
    source = _collapse(passage_text)
    at = source.find(wanted)
    if at >= 0:
        return source[at:at + len(wanted)]
    lowered, target = source.lower(), wanted.lower()
    if len(lowered) == len(source):
        at = lowered.find(target)
        if at < 0:                                  # a curly apostrophe or dash in the source against a straight one in the quote (or the reverse)
            at = lowered.translate(_PUNCT).find(target.translate(_PUNCT))
        if at >= 0:
            return source[at:at + len(wanted)]
    return None


# ----------------------------------------------------------------------------- model budget

def _prompt_budget() -> int:
    return llm_config.num_ctx() - investigator_runtime.reserve_tokens() - llm_config.safety_tokens()


def _tokens(messages: list[dict]) -> int:
    return sum(tokens.estimate_tokens(m["content"]) for m in messages) + tokens.template_overhead(len(messages))


def _fits(messages: list[dict]) -> bool:
    return _tokens(messages) <= _prompt_budget()


# ----------------------------------------------------------------------------- steps

def retrieve(question: str, scopes: list[str], *, known_chunks: frozenset = frozenset(), per_scope: int = PASSAGES_PER_SCOPE) -> tuple[list, list[dict], int]:
    """
    Fast-mode passages from every selected collection, with the platform's own relevance threshold.
    Returns (new hits, gaps, number of relevant passages that were already known and left out).
    """
    gathered = gathering.gather(question, scopes, "fast", known_chunks=known_chunks, per_scope=per_scope)
    return gathered.candidates, gathered.gaps, gathered.already


def passage_record(hit, *, new: bool = True, with_text: bool = False) -> dict:
    record = {"chunk_id": hit.chunk_id, "document_id": hit.document_id, "filename": hit.filename, "knowledge_scope": hit.knowledge_scope,
              "page_number": hit.page_number, "score": round(hit.score, 4), "new": new}
    if with_text:
        record["text"] = hit.text
    return record


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


class _Probe:
    filename, page_number, text, complete = "x" * 80, 99, "", False


def unit_token_limit(question: str) -> int:
    """How many tokens one evidence unit may use: what the prompt budget leaves after the instructions, the question and one passage wrapper."""
    fixed = _tokens(prompts.extract_messages(question, [])) + tokens.estimate_tokens(prompts.render_passage(1, _Probe()))
    return evidence.unit_budget(fixed, _prompt_budget(), _env_int("INVESTIGATION_UNIT_TOKENS", 1200, 1))


def _batches(question: str, units: list) -> tuple[list[list], list]:
    """Group evidence units into model calls by token budget (prompt and reply), not by a fixed number. A unit too long even alone is returned in `skipped`."""
    return evidence.plan_batches(units, lambda group: _fits(prompts.extract_messages(question, group)), max_units=_env_int("INVESTIGATION_BATCH_UNITS", MAX_BATCH_UNITS),
                                 output_tokens_per_unit=OUTPUT_TOKENS_PER_UNIT, output_budget=investigator_runtime.reserve_tokens())


def _sentence_claims_enabled() -> bool:
    """INVESTIGATION_SENTENCE_CLAIMS=off turns off the passage-sentence claims (the model's own proposals are then the only source of claims)."""
    return os.environ.get("INVESTIGATION_SENTENCE_CLAIMS", "on").strip().lower() not in ("off", "0", "false", "no")


def _model_verify_enabled() -> bool:
    return os.environ.get("INVESTIGATION_MODEL_VERIFY", "1").strip().lower() not in {"0", "false", "no", "off"}


def verify_candidates(question: str, candidates: list[dict], investigator) -> tuple[dict, bool]:
    """
    The model's second opinion on each candidate claim: does its sentence support it? Returns ({n: verdict}, failed).
    Each claim is checked ALONE with its own sentence, so a figure from another claim or another document cannot leak into the judgement
    (a batched check once rejected a correct 75 percent claim as a "different percentage"). The question is not sent.
    Fails closed: if the check cannot be completed, no candidate is accepted, so an unchecked claim never enters the report.
    An investigator without a verify method (or the switch turned off) skips the model check; the rule checks still ran.
    """
    if not candidates or not hasattr(investigator, "verify") or not _model_verify_enabled():
        return {n: {"verdict": "supported", "reason": None, "not_run": True} for n in range(1, len(candidates) + 1)}, False
    out: dict = {}
    for n, cand in enumerate(candidates, start=1):
        item = {"n": 1, "claim": cand["text"], "sentence": cand["sentence"]}
        for attempt in (1, 2):
            try:
                raw, _ = investigator.verify(question, [item])
                found, _, _ = prompts.parse_items(raw, "verdicts")
            except InvalidModelResponse:
                if attempt == 2:
                    return {}, True
                continue
            except LLMError:
                return {}, True
            entry = next((e for e in found if isinstance(e, dict) and e.get("n") == 1 and e.get("verdict") in prompts.VERDICTS), None)
            if entry is not None:
                out[n] = {"verdict": entry["verdict"], "reason": entry.get("reason")}
            break                                # a reply that skips the claim leaves it unchecked (rejected as support_unchecked)
    return out, False


_FIGURE_COMPLAINT = re.compile(r"\b(?:number|figure|percent\w*|%|digit|value|amount)\b", re.IGNORECASE)


def model_rejects(verdict: dict | None, cand: dict) -> str | None:
    """
    The code that rejects a claim after the second model check, or None to keep it. The rules already passed, so the model may only reject
    with a concrete contradiction: the verdict "contradicted" and a stated reason. "Not supported", "vague" or "irrelevant" are recorded
    next to the claim as a disagreement, but they do not remove a claim whose quote and figures the rules confirmed. A complaint about a
    figure is ignored when the claim's figures are all in its own sentence, because that is what the rules just confirmed.
    """
    if verdict is None:
        return "support_unchecked"
    if verdict["verdict"] != "contradicted":
        return None
    reason = _plain(verdict.get("reason"))
    if len(reason) < 8:
        return None
    figures_match = semantic.numbers_in(cand["text"]) <= semantic.numbers_in(f"{cand['sentence']} {cand['quote']}")
    if figures_match and _FIGURE_COMPLAINT.search(reason) and not re.search(r"\b(?:at\s+most|at\s+least|maximum|minimum|not\s+required|opposite)\b", reason, re.IGNORECASE):
        return None
    return "model_contradicted"


def extract_claims(question: str, hits: list, investigator, *, start: int = 1, origin: str = "original", verify_sources: bool = False,
                   known_quotes: set | None = None, claim_limit: int = MAX_CLAIMS) -> tuple[list[dict], dict, list[dict]]:
    """
    Returns (claims, stats, gaps). A claim is kept only if its quote is found word for word in the ORIGINAL text of the passage it names.

    Retrieved chunks are first cut into evidence units that fit the model's context (investigations/evidence.py). The model reads units; quotes are
    validated against the whole original chunk, with `verify_sources` the chunk is re-read from the database first. Nothing is skipped silently:
    every chunk or unit that could not be analysed is recorded in stats["evidence_failures"] and in the passage's analysis_status.
    `known_quotes` is a set of (document_id, quote) pairs already accepted in earlier waves of the same investigation.
    """
    excluded = [h for h in hits if not semantic.passage_relevant(question, h.text)]
    hits = [h for h in hits if h not in excluded]
    sources = retrieval_repository.fetch_chunks([h.chunk_id for h in hits]) if verify_sources and hits else None
    units, unit_failures = evidence.prepare(hits, unit_token_limit(question), sources=sources)
    batches, too_big = _batches(question, units)
    for unit in too_big:
        unit_failures.append(evidence.UnitFailure(unit.chunk_id, unit.document_id, unit.filename, unit.unit_index, "unit_too_large", evidence.FAILURE_REASONS["unit_too_large"], unit.page_number))
    gaps, failed_chunks = [], {}
    for f in unit_failures:
        failed_chunks.setdefault(f.chunk_id, f)
    for f in failed_chunks.values():
        text = (f"A passage from '{f.filename}' is too long for the model's context window and was not analysed." if f.reason_code in ("context_too_small", "unit_too_large")
                else f"A passage from '{f.filename}' could not be analysed: {f.reason}")
        gaps.append({"source": "system", "text": text, "partial": True})
    stats = {"claims_proposed": 0, "claims_rejected": 0, "batches": len(batches), "batches_failed": 0}
    claims, seen, model, last_error = [], set(known_quotes or ()), None, None
    rejected: list[dict] = []          # what the model proposed and why it was not kept (the proposal is untrusted and shown as such)
    ustatus: dict[tuple, str] = {(f.chunk_id, f.unit_index): "not_analysed_too_long" if f.reason_code in ("context_too_small", "unit_too_large") else "not_analysed_source_unavailable"
                                 for f in unit_failures}
    for u in units:
        ustatus.setdefault((u.chunk_id, u.unit_index), "not_analysed")
    stats["passages_excluded"] = len(excluded)
    stats["evidence_units"] = len(units)
    stats["passages_split"] = len({u.chunk_id for u in units if u.split})
    stats["evidence_failures"] = [f.as_dict() for f in unit_failures][:50]

    def reject(code: str, item, hit=None, stage: str = "quote_check", detail: str | None = None):
        if len(rejected) < MAX_REJECTED_RECORDED:
            item = item if isinstance(item, dict) else {}
            rejected.append({"reason_code": code, "reason": REJECT_REASONS[code], "stage": stage, **({"model_reason": _plain(detail)[:200]} if detail else {}), "claim": _plain(item.get("claim"))[:MAX_CLAIM_CHARS],
                             "proposed_quote": _collapse(str(item.get("quote") or ""))[:MAX_QUOTE_CHARS],
                             "chunk_id": hit.chunk_id if hit else None, "filename": hit.filename if hit else None, "page_number": hit.page_number if hit else None})

    for batch in batches:
        try:
            raw, model = investigator.extract(question, batch)
            items, _, note = prompts.parse_items(raw, "claims")
            if note:
                stats.setdefault("notes", []).append(note)
        except LLMError as error:
            stats["batches_failed"] += 1
            last_error = error
            for h in batch:
                ustatus[(h.chunk_id, h.unit_index)] = "not_analysed_model_failed"
            continue
        for h in batch:
            ustatus[(h.chunk_id, h.unit_index)] = "no_claims_confirmed"
        per_passage: dict[int, int] = {}
        candidates = []                      # passed the quote and rule checks; the model checks them next
        for item in items:
            stats["claims_proposed"] += 1
            number = item.get("passage") if isinstance(item, dict) else None
            if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(batch):
                stats["claims_rejected"] += 1
                reject("invalid_passage", item)
                continue
            hit = batch[number - 1]
            text, quote = _plain(item.get("claim")), find_quote(str(item.get("quote") or ""), hit.source_text)      # against the ORIGINAL chunk, not the slice the model read
            if quote:
                whole = semantic.complete_quote(quote, hit.source_text)                  # a shortened quote is widened to its whole sentence, word for word from the chunk
                if whole != quote and find_quote(whole, hit.source_text) == whole:
                    quote = whole
                    stats["quotes_completed"] = stats.get("quotes_completed", 0) + 1
            key = (hit.document_id, quote.lower() if quote else quote)
            code = (None if text and len(text) <= MAX_CLAIM_CHARS else "bad_claim_text") or _quote_problem(item, quote, hit.source_text) or (
                "duplicate" if key in seen else "passage_limit" if per_passage.get(number, 0) >= MAX_CLAIMS_PER_PASSAGE else "claim_limit" if len(claims) + len(candidates) >= claim_limit else None)
            if not code:
                code, support = semantic.check_claim(text, quote, hit.source_text, question)
            if code:
                stats["claims_rejected"] += 1
                reject(code, item, hit, stage="rule_check" if code in semantic.REASONS else "quote_check")
                continue
            seen.add(key)
            per_passage[number] = per_passage.get(number, 0) + 1
            candidates.append({"item": item, "hit": hit, "text": text, "quote": quote, "support": support, "sentence": semantic.support_text(hit.source_text, quote)})
        # Single sentences of the passage itself (claim = quote = the sentence), offered when the model left a passage with no usable claim, and for
        # exceptions, documents to submit and approvals, which the model tends to merge or skip. They go through the same checks and the same second opinion.
        for number, hit in (enumerate(batch, start=1) if _sentence_claims_enabled() else []):
            have = [semantic.collapse(c["quote"]).lower() for c in candidates if c["hit"] is hit]
            nothing_usable = not have
            for sentence in semantic.sentences(hit.text):
                if len(sentence.split()) < 6 or not (nothing_usable or semantic.is_condition_sentence(sentence)):
                    continue                  # a fragment such as "Condonation is allowed." is too thin to be a claim on its own
                low = sentence.lower()
                key = (hit.document_id, sentence.lower())
                if per_passage.get(number, 0) >= MAX_CLAIMS_PER_PASSAGE or len(claims) + len(candidates) >= claim_limit:
                    break
                if key in seen or any(low in q or q in low for q in have):
                    continue
                if semantic.is_cut_off(sentence, hit.text):
                    stats.setdefault("sentences_cut_off", []).append(hit.chunk_id)
                    continue                  # the passage ends in the middle of this sentence: a fragment is not a claim (reported below)
                code, support = semantic.check_claim(sentence, sentence, hit.source_text, question)
                if code:
                    continue                  # not a proposal by the model, so it is not listed as a rejected claim
                requirement = semantic.requirement_phrase(sentence)
                item = {"passage": number, "claim": sentence, "quote": sentence, "attributes": {"requirement": requirement} if requirement else {}}
                seen.add(key)
                have.append(low)
                per_passage[number] = per_passage.get(number, 0) + 1
                stats["claims_from_sentences"] = stats.get("claims_from_sentences", 0) + 1
                candidates.append({"item": item, "hit": hit, "text": sentence, "quote": sentence, "support": {**support, "extraction": "passage_sentence"}, "sentence": sentence})
        verdicts, check_failed = verify_candidates(question, candidates, investigator)
        for n, cand in enumerate(candidates, start=1):
            hit, item = cand["hit"], cand["item"]
            verdict = verdicts.get(n)
            code = "support_unchecked" if check_failed else model_rejects(verdict, cand)
            if code:
                stats["claims_rejected"] += 1
                if check_failed and ustatus.get((hit.chunk_id, hit.unit_index)) != "claims_confirmed":
                    ustatus[(hit.chunk_id, hit.unit_index)] = "not_analysed_model_failed"      # retried by a follow-up instead of being treated as read
                reject(code, item, hit, stage="model_check", detail=(verdict or {}).get("reason"))
                continue
            ustatus[(hit.chunk_id, hit.unit_index)] = "claims_confirmed"
            span = evidence.locate(cand["quote"], hit.source_text)
            describe = comparison.describe({"claim": cand["text"], "quote": cand["quote"], "attributes": attr.validate(item.get("attributes"), hit.source_text, cand["quote"])})
            describe["topic"] = describe["topic"] or cand["support"].get("topic_hint")      # a rule under an "ATTENDANCE" heading keeps its topic
            claims.append({
                "claim_id": f"C{start + len(claims)}", "claim": cand["text"], "quote": cand["quote"], "quote_check": "exact_match",
                "claim_type": describe["type"], "topic": describe["topic"], "polarity": describe["polarity"],
                "support": {**cand["support"], "rules": "passed", "model": "not_run" if verdict.get("not_run") else "supported" if verdict["verdict"] == "supported" else "disagreed", "model_verdict": None if verdict.get("not_run") else verdict["verdict"], "model_reason": _plain(verdict.get("reason"))[:200] or None, "version": 1},
                "attributes": attr.validate(item.get("attributes"), hit.source_text, cand["quote"]), "origin": origin,
                "source_span": {"start": span[0], "end": span[1]} if span else None,
                "evidence_unit": {"index": hit.unit_index, "of": hit.unit_count, "start": hit.start, "end": hit.end, "quote_in_unit": find_quote(cand["quote"], hit.text) is not None},
                "document_id": hit.document_id, "filename": hit.filename, "knowledge_scope": hit.knowledge_scope,
                "chunk_id": hit.chunk_id, "page_number": hit.page_number, "score": round(hit.score, 4),
            })
    if stats["batches_failed"]:
        gaps.append({"source": "system", "text": f"{stats['batches_failed']} of {stats['batches']} model call(s) for claim extraction failed, so some passages were not analysed.", "partial": True})
    if batches and stats["batches_failed"] == len(batches) and last_error is not None:
        raise last_error
    cut = sorted(set(stats.get("sentences_cut_off", [])))
    if cut:
        gaps.append({"source": "system", "text": f"{len(cut)} passage(s) end in the middle of a sentence. That unfinished sentence was not used as a claim, because it would state only part of the rule; the neighbouring passage normally repeats it in full.", "partial": True})
    stats["model"] = model
    status, per_unit = _chunk_status(units, ustatus)
    status.update({h.chunk_id: "not_relevant" for h in excluded})          # still listed with their text; just not read by the model
    stats["rejected_claims"], stats["passage_status"], stats["passage_units"] = rejected, status, per_unit
    return claims, stats, gaps


def _chunk_status(units: list, ustatus: dict) -> tuple[dict, dict]:
    """One status per chunk from the status of each of its units. A chunk with both analysed and unanalysed units is "partly_analysed"."""
    by_chunk: dict[str, list[str]] = {}
    for (chunk_id, _), value in ustatus.items():
        by_chunk.setdefault(chunk_id, []).append(value)
    status = {}
    for chunk_id, values in by_chunk.items():
        failed = [v for v in values if v.startswith("not_analysed")]
        if not failed:
            status[chunk_id] = "claims_confirmed" if "claims_confirmed" in values else "no_claims_confirmed"
        elif len(failed) == len(values):
            status[chunk_id] = "not_analysed_model_failed" if "not_analysed_model_failed" in failed else failed[0]
        else:
            status[chunk_id] = "partly_analysed"
    per_unit = {}
    for u in units:
        if u.split:
            per_unit.setdefault(u.chunk_id, []).append({"index": u.unit_index, "of": u.unit_count, "start": u.start, "end": u.end, "status": ustatus.get((u.chunk_id, u.unit_index), "not_analysed")})
    return status, per_unit


def _claims_for_compare(question: str, claims: list[dict]) -> tuple[list[dict], list[dict]]:
    chosen = []
    for claim in claims[:MAX_COMPARE_CLAIMS]:
        if not _fits(prompts.compare_messages(question, chosen + [claim])):
            break
        chosen.append(claim)
    return chosen, [c for c in claims if c not in chosen]


def upload_dates(document_ids) -> dict[str, str]:
    ids = list(document_ids)
    if not ids:
        return {}
    with database.get_connection() as c:
        rows = c.execute(f"SELECT document_id, uploaded_at FROM documents WHERE document_id IN ({','.join('?' for _ in ids)})", ids).fetchall()
    return {r["document_id"]: r["uploaded_at"] for r in rows}


def group_claims(question: str, claims: list[dict], investigator) -> tuple[list[dict], list[str], dict, list[dict]]:
    """
    The model proposes which claims concern the same subject. Returns (groups, model_gaps, stats, gaps).
    A group is {"claim_ids", "kind", "summary"}; it is only a proposal. classify.py decides what the relationship is.
    """
    stats = {"groups_proposed": 0, "groups_rejected": 0, "claims_compared": 0}
    gaps: list[dict] = []
    # Only rules that can conflict with each other are sent for comparison. Statements of who a rule applies to, and general remarks,
    # stay in the report as evidence (and as context for a rule) but are never compared.
    comparable = [c for c in claims if comparison.describe(c)["type"] in comparison.COMPARABLE_TYPES]
    stats["claims_not_compared"] = [{"claim_id": c["claim_id"], "reason": f"{c['claim_id']} is a {comparison.TYPE_LABELS[comparison.describe(c)['type']].lower()}, not a rule that can conflict with another."}
                                    for c in claims if c not in comparable][:20]
    claims = comparable
    if len(claims) < 2:
        return [], [], stats, gaps
    chosen, left_out = _claims_for_compare(question, claims)
    stats["claims_compared"] = len(chosen)
    if left_out:
        gaps.append({"source": "system", "text": f"{len(left_out)} claim(s) did not fit the model's context window and were not compared with the others.", "partial": True})
    if len(chosen) < 2:
        return [], [], stats, gaps
    proposed, data, failure = None, {}, None
    for attempt in (1, 2):                       # one retry: a small model sometimes answers badly once and well the next time
        raw = ""
        try:
            raw, _ = investigator.compare(question, chosen)
            proposed, data, note = prompts.parse_items(raw, "findings")
            if note:
                gaps.append({"source": "system", "text": f"Comparison: {note}", "partial": True})
            failure = None
            break
        except LLMError as error:
            failure = {"code": error.code, "reason": error.reason, "attempts": attempt, "reply_excerpt": _collapse(raw)[:400] if isinstance(raw, str) else ""}
            if not isinstance(error, InvalidModelResponse):
                break                            # the model is unreachable, busy or out of budget: a retry would not help
    if failure:
        stats["comparison_failure"] = failure
        gaps.append({"source": "system", "partial": True, "text": (
            f"The comparison step could not be completed: {failure['reason']} ({failure['code']}, {failure['attempts']} attempt(s)). "
            "The claims and quotes are real, but nothing was compared and no finding was invented. Ask a follow-up to try again.")})
        return [], [], stats, gaps
    known = {c["claim_id"] for c in chosen}
    groups = []
    for item in proposed:
        stats["groups_proposed"] += 1
        kind = item.get("kind") if isinstance(item, dict) else None
        ids = []
        for raw_id in (item.get("claims") if isinstance(item, dict) and isinstance(item.get("claims"), list) else []):
            claim_id = str(raw_id).strip().upper()
            if claim_id in known and claim_id not in ids:
                ids.append(claim_id)
        summary = _plain(item.get("summary") if isinstance(item, dict) else "")[:MAX_SUMMARY_CHARS]
        if kind not in prompts.KINDS or not summary or len(ids) < 2:
            stats["groups_rejected"] += 1
            continue
        groups.append({"claim_ids": ids[:MAX_GROUP_CLAIMS], "kind": kind, "summary": summary})
    model_gaps = [t for t in (_plain(g)[:200] for g in (data.get("missing") if isinstance(data.get("missing"), list) else [])[:MAX_MODEL_GAPS]) if t]
    return groups, model_gaps, stats, gaps


_CLAIM_REF = re.compile(r"\bC\d+\b")


def own_model_summary(summary: str, claim_ids: list[str], group_size: int) -> tuple[str, str | None]:
    """
    The model's wording for a group of claims, kept for ONE finding only if it can only be about that finding's two claims: it names no other
    claim, and it is either about a group of exactly these two or names both. Otherwise it is withheld (and the reason recorded), because the
    same sentence would otherwise be attached to every pair of the group and mix in claims that were not compared.
    """
    text = (summary or "").strip()
    if not text:
        return "", None
    named = set(_CLAIM_REF.findall(text))
    if named - set(claim_ids):
        return "", "The model's wording mentions claims that are not part of this comparison, so it is not shown here."
    if group_size > 2 and not set(claim_ids) <= named:
        return "", "The model's wording was written for a larger group of claims and does not say which two it is about, so it is not shown here."
    return text, None


def make_finding(finding_id: str, a: dict, b: dict, group: dict, dates: dict, *, origin: str, supplements: dict | None = None) -> dict:
    """One finding for one pair of claims. The classification is the code's; the model's wording is kept apart."""
    result = classify.classify_pair(a, b, model_kind=group["kind"], dates=dates, supplements=supplements)
    related = [a, b]
    evidence = [{k: c[k] for k in ("claim_id", "document_id", "filename", "knowledge_scope", "chunk_id", "page_number", "quote")} for c in related]
    expected = MODEL_KIND_TO_CLASS[group["kind"]]
    model_text, withheld = own_model_summary(group["summary"], [a["claim_id"], b["claim_id"]], len(group.get("claim_ids") or (a, b)))
    return {
        "finding_id": finding_id, "kind": result["kind"], "label": result["label"], "summary": result["explanation"],
        "explanation": result["explanation"], "confidence": result["confidence"], "relations": result["relations"],
        "missing_context": result["missing_context"], "matrix": result["matrix"], "signals": result["signals"],
        "requirement_comparison": result["requirement_comparison"], "exceptions": result["exceptions"],
        "model_summary": model_text, **({"model_summary_note": withheld} if withheld else {}), "model_proposed_kind": group["kind"], "reclassified": result["kind"] != expected,
        "basis": "rule_based_on_quoted_attributes", "review_status": "needs_human_review", "classification_version": 2,
        "claim_ids": [a["claim_id"], b["claim_id"]], "evidence": evidence, "origin": origin,
        "cross_document": a["document_id"] != b["document_id"], "cross_collection": a["knowledge_scope"] != b["knowledge_scope"],
    }


def _claim_number(claim_id: str) -> int:
    return int(claim_id[1:]) if claim_id[1:].isdigit() else 10**9


def pair_findings(groups: list[dict], claims_by_id: dict, dates: dict, *, next_number: int, origin: str, must_include: set | None = None,
                  skip_pairs: set | None = None, limit: int = MAX_FINDINGS) -> tuple[list[dict], dict]:
    """
    Findings for pairs of claims from different passages in each proposed group, with three gates in code:
    - the pair must be comparable (compatible kinds of rule about the same known topic), so unrelated documents make no finding;
    - claims that say the same thing about the same rule in the same document count once (the earliest is the representative);
    - a pair already compared is never compared again; later equivalent claims are listed on the finding as corroborating.
    Pairs that were not compared are recorded with the reason, so nothing is dropped silently.
    """
    findings, seen = [], set(skip_pairs or ())
    stats = {"pairs_rejected": 0}
    skipped: list[dict] = []
    reps: dict = {}
    for claim_id in sorted(claims_by_id, key=_claim_number):               # the earliest claim of each equivalent set represents it
        c = claims_by_id[claim_id]
        reps.setdefault((c["document_id"], comparison.equivalence_key(c)), claim_id)

    def rep(c):
        return reps[(c["document_id"], comparison.equivalence_key(c))]

    by_pair: dict = {}

    def skip(first, second, code, reason):
        if len(skipped) < 20 and not any(s["claim_ids"] == [first, second] for s in skipped):
            skipped.append({"claim_ids": [first, second], "reason_code": code, "reason": reason})

    for group in groups:
        ids = [i for i in group["claim_ids"] if i in claims_by_id]
        for i, first in enumerate(ids):
            for second in ids[i + 1:]:
                a, b = claims_by_id[first], claims_by_id[second]
                if a["chunk_id"] == b["chunk_id"] or (must_include is not None and not ({first, second} & must_include)):
                    stats["pairs_rejected"] += 1
                    continue
                ok, code, why = comparison.comparable(a, b)
                if not ok:
                    stats["pairs_rejected"] += 1
                    skip(first, second, code, why)
                    continue
                ra, rb = rep(a), rep(b)
                if ra == rb:
                    stats["pairs_rejected"] += 1
                    skip(first, second, "equivalent_claims", f"{first} and {second} state the same rule in the same document, so they are one statement, not a conflict.")
                    continue
                pair = frozenset((ra, rb))
                if pair in by_pair:                                          # the same comparison, reached through an equivalent claim
                    extra = [x for x in (first, second) if x not in (ra, rb) and x not in by_pair[pair]["corroborating_claim_ids"]]
                    by_pair[pair]["corroborating_claim_ids"] += extra
                    stats["pairs_rejected"] += 1
                    continue
                if pair in seen or frozenset((first, second)) in seen or len(findings) >= limit:
                    stats["pairs_rejected"] += 1
                    if pair in seen or frozenset((first, second)) in seen:
                        skip(first, second, "already_compared", f"{first} and {second} were already compared.")
                    continue
                seen.add(pair)
                finding = make_finding(f"F{next_number + len(findings)}", claims_by_id[ra], claims_by_id[rb], group, dates, origin=origin)
                finding["corroborating_claim_ids"] = [x for x in (first, second) if x not in (ra, rb)]
                by_pair[pair] = finding
                findings.append(finding)
    stats["comparisons_skipped"] = skipped
    return findings, stats


# ----------------------------------------------------------------------------- report

REC_TEXT = {
    "genuine_potential_contradiction": "Read {w} side by side and decide which statement applies. Do not rely on either until a person has checked.",
    "scope_difference": "Confirm that {w} are meant for different groups, courses or contexts, and that readers can tell which applies to them.",
    "exception_relationship": "Confirm in {w} that the exception is meant to relax the general rule, and who may use it.",
    "temporal_difference": "Find the effective date or version of {w} in the source documents. Confirm which one is current, and retire or update the other if it is not.",
    "insufficient_evidence": "Look in {w} and their neighbouring text for the missing context (listed on the finding), or run a follow-up investigation to retrieve it.",
    "apparent_agreement": "Skim {w} to confirm they really say the same thing before treating the point as settled.",
}


# Reports saved before the scope-aware upgrade use the older kind names.
LEGACY_KINDS = {"possible_contradiction": "genuine_potential_contradiction", "possible_exception": "exception_relationship", "possibly_outdated": "temporal_difference"}


def recommendations(findings: list[dict], gaps: list[dict]) -> list[dict]:
    """Built from the findings and gaps by fixed rules. The model writes none of this."""
    def where(f):
        return " and ".join(sorted({f"'{e['filename']}'" + (f" (page {e['page_number']})" if e.get("page_number") else "") for e in f.get("evidence", [])})) or "the cited passages"
    def kind(f):
        return LEGACY_KINDS.get(f["kind"], f["kind"])
    order = {k: i for i, k in enumerate(classify.KINDS)}
    out = [{"finding_id": f["finding_id"], "text": REC_TEXT.get(kind(f), REC_TEXT["insufficient_evidence"]).format(w=where(f))}
           for f in sorted(findings, key=lambda f: order.get(kind(f), 9))]
    if any(g["source"] == "system" for g in gaps):
        out.append({"finding_id": None, "text": "Review the listed gaps. Documents that are missing, not indexed or too long for the model were not part of this analysis."})
    out.append({"finding_id": None, "text": "Treat every item in this report as a lead. Only the quoted passages come from the documents."})
    return out


def build_graph(claims: list[dict], findings: list[dict]) -> dict:
    nodes, edges, docs = [], [], {}
    for c in claims:
        docs.setdefault(c["document_id"], {"id": f"D:{c['document_id']}", "type": "document", "label": c["filename"], "scope": c["knowledge_scope"], "origin": c.get("origin", "original")})
    nodes += list(docs.values())
    for c in claims:
        nodes.append({"id": c["claim_id"], "type": "claim", "label": c["claim"], "scope": c["knowledge_scope"], "origin": c.get("origin", "original")})
        edges.append({"source": f"D:{c['document_id']}", "target": c["claim_id"], "relation": "states"})
    for f in findings:
        nodes.append({"id": f["finding_id"], "type": "finding", "kind": f["kind"], "label": f.get("explanation") or f.get("summary", ""), "origin": f.get("origin", "original")})
        for claim_id in f["claim_ids"]:
            edges.append({"source": f["finding_id"], "target": claim_id, "relation": f["kind"]})
    return {"nodes": nodes, "edges": edges}


SUM_KEYS = ("claims_proposed", "claims_rejected", "batches", "batches_failed", "passages_excluded", "evidence_units", "passages_split", "quotes_completed")


def read_passages(question: str, hits: list, investigator, gathered: "gathering.Gathering", *, start: int = 1, origin: str = "original", known_quotes: set | None = None) -> tuple[list[dict], dict, list[dict]]:
    """
    Read the selected passages. Fast mode reads them in one pass. Comprehensive mode reads them progressively in waves, best-balanced first, and
    stops (recording every passage it did not reach, with the reason) when the time budget, the claim limit or the model runs out.
    Returns (claims, stats, gaps); stats has the same shape as extract_claims' plus the passages left unread in stats["unread"].
    """
    cfg = gathered.limits
    deadline = time.monotonic() + cfg["seconds"] if cfg.get("seconds") else None
    claims, gaps, merged = [], [], {k: 0 for k in SUM_KEYS}
    merged.update(rejected_claims=[], passage_status={}, passage_units={}, evidence_failures=[], model=None)
    notes, unread, consecutive_failures = [], [], 0
    wave_list = gathering.waves(hits, cfg["wave"])
    merged["waves"], merged["waves_run"] = len(wave_list), 0
    for number, wave in enumerate(wave_list, start=1):
        stop = None
        if deadline is not None and time.monotonic() > deadline and number > 1:
            stop = "time_budget"
        elif len(claims) >= cfg["max_claims"]:
            stop = "claim_limit"
        elif consecutive_failures >= 2:
            stop = "model_unavailable"
        if stop:
            for rest in wave_list[number - 1:]:
                for hit in rest:
                    gathered.skip(hit, stop, n=cfg["max_claims"])
                    unread.append(hit)
            break
        quotes = set(known_quotes or ()) | {(c["document_id"], c["quote"].lower()) for c in claims}
        try:
            got, stats, more = extract_claims(question, wave, investigator, start=start + len(claims), origin=origin, verify_sources=True, known_quotes=quotes, claim_limit=cfg["max_claims"] - len(claims))
        except LLMError:
            if number == 1 and len(wave_list) == 1 or (number == 1 and not claims):
                raise                       # nothing could be read at all: the caller reports the model error as before
            consecutive_failures += 1
            for hit in wave:
                merged["passage_status"][hit.chunk_id] = "not_analysed_model_failed"
            gaps.append({"source": "system", "partial": True, "text": f"The model failed while reading {len(wave)} passage(s) (wave {number} of {len(wave_list)}); they were not analysed."})
            continue
        consecutive_failures = 0
        merged["waves_run"] += 1
        claims += got
        gaps += more
        for key in SUM_KEYS:
            merged[key] += stats.get(key, 0)
        merged["rejected_claims"] += stats.get("rejected_claims", [])
        merged["passage_status"].update(stats.get("passage_status", {}))
        merged["passage_units"].update(stats.get("passage_units", {}))
        merged["evidence_failures"] += stats.get("evidence_failures", [])
        merged["model"] = stats.get("model") or merged["model"]
        notes += stats.get("notes", [])
    merged["rejected_claims"] = merged["rejected_claims"][:100]
    merged["evidence_failures"] = merged["evidence_failures"][:50]
    if notes:
        merged["notes"] = notes
    merged["unread"] = unread
    if unread:
        gaps.append({"source": "system", "partial": True, "text": f"{len(unread)} selected passage(s) were not read because the run stopped early ({gathered.skipped[-1]['reason_code'].replace('_', ' ')}). They are listed with the reason."})
    return claims, merged, gaps


def retrieval_summary(gathered: "gathering.Gathering", status: dict, stats: dict) -> dict:
    """The counters of one run: what was retrieved, selected, evaluated, skipped and failed. Every number comes from records, none is estimated."""
    evaluated = [c for c, v in status.items() if v in ("claims_confirmed", "no_claims_confirmed", "partly_analysed")]
    failed = [c for c, v in status.items() if v.startswith("not_analysed")]
    reasons: dict[str, int] = {}
    for item in gathered.skipped:
        reasons[item["reason_code"]] = reasons.get(item["reason_code"], 0) + 1
    selected = len(gathered.candidates)
    return {
        "mode": gathered.mode, "limits": gathered.limits, "scopes": gathered.scopes,
        "documents_retrieved": gathered.documents_retrieved, "passages_retrieved": gathered.passages_retrieved, "passages_already_known": gathered.already,
        "passages_searched": sum(i.get("searched", 0) for i in gathered.scopes.values()), "passages_below_threshold": sum(i.get("below_threshold", 0) for i in gathered.scopes.values()),
        "passages_selected": selected, "passages_evaluated": len(evaluated), "passages_not_relevant": sum(1 for v in status.values() if v == "not_relevant"),
        "passages_failed": len(failed), "passages_skipped": len(gathered.skipped), "skipped_by_reason": reasons,
        "skipped": gathered.skipped[:gathering.MAX_SKIPPED_LISTED],
        "stale_entries_skipped": sum(i["stale_skipped"] for i in gathered.scopes.values()),
        "chunks_not_indexed": sum(i["not_indexed"] for i in gathered.scopes.values()),
        "waves": stats.get("waves", 1), "waves_run": stats.get("waves_run", 1),
        "documents_evaluated": len({h.document_id for h in gathered.candidates if status.get(h.chunk_id) in ("claims_confirmed", "no_claims_confirmed", "partly_analysed")}),
    }


def investigate(question: str, scopes: list[str], investigator=None, mode: str = gathering.DEFAULT_MODE) -> dict:
    """Run the pipeline and return the report dict. Authorization (admin) is the caller's job."""
    investigator = investigator or investigator_runtime.get_investigator()
    allowed = set(ROLE_PERMISSIONS["admin"])
    if not scopes or any(s not in allowed for s in scopes):
        raise InvestigationError(422, "invalid_scopes", "Choose one or more existing collections.")
    gathered = gathering.gather(question, scopes, mode)
    hits, gaps = gathered.candidates, list(gathered.gaps)
    rejected_claims, passage_status, passage_units = [], {}, {}
    claims, extract_stats, model = [], {"claims_proposed": 0, "claims_rejected": 0, "batches": 0, "batches_failed": 0}, None
    findings, model_gaps, compare_stats = [], [], {"groups_proposed": 0, "groups_rejected": 0, "claims_compared": 0, "pairs_rejected": 0}
    if hits:
        try:
            claims, extract_stats, more = read_passages(question, hits, investigator, gathered)
            rejected_claims = extract_stats.pop("rejected_claims", [])
            passage_status = extract_stats.pop("passage_status", {})
            passage_units = extract_stats.pop("passage_units", {})
            extract_stats.pop("unread", None)
            gaps += more
            model = extract_stats.get("model")
        except ContextBudgetExceeded as error:
            raise InvestigationError(422, error.code, error.reason) from None
        except LLMError as error:
            raise InvestigationError(503 if error.code == "ollama_unavailable" else 504 if error.code == "generation_timeout" else 502, error.code, error.reason) from None
        groups, model_gaps, compare_stats, more = group_claims(question, claims, investigator)
        gaps += more
        dates = upload_dates({c["document_id"] for c in claims})
        findings, pair_stats = pair_findings(groups, {c["claim_id"]: c for c in claims}, dates, next_number=1, origin="original")
        compare_stats.update(pair_stats)
        for document_id in {h.document_id for h in hits} - {c["document_id"] for c in claims}:
            name = next(h.filename for h in hits if h.document_id == document_id)
            gaps.append({"source": "system", "text": f"No claims could be confirmed from '{name}' (none had a quote found in its passages)."})
    else:
        gaps.append({"source": "system", "text": "No relevant passages were found, so there is nothing to analyse."})
    gaps.append({"source": "system", "text": ("Only the most relevant passages of each collection were analysed, not whole documents. Passages that were not retrieved cannot appear here."
                                              if mode == "fast" else "Every passage the search index judged relevant was considered, within the limits listed under retrieval. Whole documents were not read, and passages the index does not contain cannot appear here.")})
    gaps += [{"source": "model_suggested", "text": t} for t in model_gaps]
    outcome = "no_evidence" if not claims else "partial" if any(g.get("partial") for g in gaps) else "analysed"
    counts = {k: sum(1 for f in findings if f["kind"] == k) for k in classify.KINDS}
    counts.update(passages=len(hits), claims=len(claims), documents=len({c["document_id"] for c in claims}), findings=len(findings))
    retrieval = retrieval_summary(gathered, passage_status, extract_stats)
    return {
        "report_version": REPORT_VERSION, "question": question, "scopes": scopes, "mode": mode, "outcome": outcome, "model": model,
        "generated_at": datetime.now(timezone.utc).isoformat(), "disclaimer": DISCLAIMER, "counts": counts,
        "stats": {**extract_stats, **compare_stats, "passages_retrieved": len(hits), "retrieval": retrieval},
        "passages": [dict(passage_record(h, with_text=True), rank=n, analysis_status=passage_status.get(h.chunk_id, "not_analysed"),
                          **({"units": passage_units[h.chunk_id]} if h.chunk_id in passage_units else {})) for n, h in enumerate(hits, start=1)],
        "rejected_claims": rejected_claims,
        "claims": claims, "findings": findings, "missing_information": gaps,
        "recommendations": recommendations(findings, gaps), "graph": build_graph(claims, findings),
    }
