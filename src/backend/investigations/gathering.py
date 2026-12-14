"""
Evidence gathering for investigations: which retrieved passages will be read, in what order, and what happens to the rest.

Two modes:
  fast           the strongest relevant passages, bounded: at most FAST_PER_SCOPE per collection and FAST_MAX_PASSAGES in total, read in
                 one pass. The slots are filled round-robin across documents, so a document with many strong chunks cannot take them all
                 while other documents have relevant ones; if only one document is relevant it may use every slot.
  comprehensive  every relevant passage the search index returns for the chosen collections (up to a deep per-collection pool and a
                 safety ceiling), read progressively in waves, best-balanced first. There is no 12-passage cap.

Both use the platform's existing retrieval (the same FAISS indexes, the same embedding model, and the SQLite re-check of every hit). Ranking
and the relevance threshold are not changed. What this module adds is selection and bookkeeping:
  * document diversity: passages are taken round-robin across documents (each document's best passage first, then each one's second best),
    so one document's run of overlapping chunks cannot crowd out the others; near-duplicate chunks of one document are set aside;
  * counters for everything retrieved, selected, skipped (with a reason) and failed, so nothing disappears without a record;
  * index coverage: chunks the search index does not contain, and index entries whose chunk is gone, are counted and reported.

"Comprehensive" means: every passage in the index that scored above the relevance threshold, within the stated pool depth and ceiling. It does not
mean whole documents were read, and the report says which limits applied.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from llm import config as llm_config
from retrieval import config as retrieval_config
from retrieval import repository as retrieval_repository
from retrieval.errors import RetrievalError
from retrieval.runtime import get_retrieval_service

MODES = ("fast", "comprehensive")
DEFAULT_MODE = "fast"

FAST_PER_SCOPE = 5
FAST_MAX_PASSAGES = 12
WAVE_PASSAGES = 12
FAST_POOL_MAX = 200            # fast mode never widens its candidate pool beyond this many passages per collection
FAST_POOL_FACTOR = 4           # fast mode looks this many times deeper than it reads, so that diversity can choose from a real pool (searching is cheap, reading is not)
OVERLAP_THRESHOLD = 0.6        # share of a chunk's 6-word phrases already present in a better chunk of the same document
MAX_SKIPPED_LISTED = 100

SKIP_REASONS = {
    "already_known": "The passage was already part of this investigation.",
    "overlaps_selected_passage": "The passage largely repeats a stronger passage of the same document that was selected.",
    "passage_limit": "Fast mode reads at most {n} passages in total, and this one ranked below them.",
    "ceiling": "The safety ceiling of {n} passages for one comprehensive run was reached before this passage.",
    "time_budget": "The time budget for this run ran out before this passage was read. Ask a follow-up to continue.",
    "claim_limit": "The limit of {n} claims for one run was reached before this passage was read.",
    "model_unavailable": "The language model stopped answering during this run, so this passage was not read.",
}


def _int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def limits(mode: str) -> dict:
    """The limits that apply to a mode. Read each time, so they can be changed with environment variables and in tests."""
    if mode == "comprehensive":
        return {"depth_per_scope": _int("INVESTIGATION_DEPTH", 300), "max_passages": _int("INVESTIGATION_MAX_PASSAGES", 150), "wave": _int("INVESTIGATION_WAVE", WAVE_PASSAGES),
                "max_claims": _int("INVESTIGATION_MAX_CLAIMS", 120), "seconds": _int("INVESTIGATION_SECONDS", 600)}
    return {"depth_per_scope": FAST_PER_SCOPE, "max_passages": FAST_MAX_PASSAGES, "wave": FAST_MAX_PASSAGES, "max_claims": 40, "seconds": 0}


def skip_reason(code: str, **values) -> str:
    return SKIP_REASONS[code].format(**values)


@dataclass
class Gathering:
    mode: str
    candidates: list = field(default_factory=list)        # what will be read, in reading order
    skipped: list = field(default_factory=list)           # metadata only: chunk_id, document_id, filename, scope, page, score, reason_code, reason
    already: int = 0
    gaps: list = field(default_factory=list)
    scopes: dict = field(default_factory=dict)            # per collection: relevant, stale_skipped, not_indexed, ...
    documents_retrieved: int = 0
    passages_retrieved: int = 0                           # relevant passages found (new ones), before selection
    limits: dict = field(default_factory=dict)

    def skip(self, hit, code: str, **values) -> None:
        self.skipped.append({"chunk_id": hit.chunk_id, "document_id": hit.document_id, "filename": hit.filename, "knowledge_scope": hit.knowledge_scope,
                             "page_number": hit.page_number, "score": round(hit.score, 4), "reason_code": code, "reason": skip_reason(code, **values)})


# ----------------------------------------------------------------------------- selection

_WORDS = re.compile(r"\w+")


def _shingles(text: str, size: int = 6) -> set:
    words = _WORDS.findall(text.lower())
    return {" ".join(words[i:i + size]) for i in range(max(1, len(words) - size + 1))}


def diversify(hits: list) -> tuple[list, list]:
    """
    (ordered, repeats). `ordered` takes each document's best passage first, then each document's second best, and so on (ties and order within a level
    follow the score), so no document can fill the front of the list. `repeats` are passages that largely repeat a stronger passage of the same
    document; they are returned with the stronger passage's id and are not in `ordered`.
    """
    ranked = sorted(hits, key=lambda h: (-h.score, h.chunk_id))
    per_document: dict[str, list] = {}
    kept_shingles: dict[str, list[set]] = {}
    repeats = []
    for hit in ranked:
        shingles = _shingles(hit.text)
        repeated = next((hit_id for hit_id, other in kept_shingles.get(hit.document_id, []) if shingles and len(shingles & other) / len(shingles) >= OVERLAP_THRESHOLD), None)
        if repeated:
            repeats.append((hit, repeated))
            continue
        per_document.setdefault(hit.document_id, []).append(hit)
        kept_shingles.setdefault(hit.document_id, []).append((hit.chunk_id, shingles))
    ordered, level = [], 0
    while True:
        row = [chunks[level] for chunks in per_document.values() if len(chunks) > level]
        if not row:
            break
        ordered += sorted(row, key=lambda h: (-h.score, h.chunk_id))
        level += 1
    return ordered, repeats


# ----------------------------------------------------------------------------- gathering

def gather(question: str, scopes: list[str], mode: str = DEFAULT_MODE, *, known_chunks: frozenset = frozenset(), per_scope: int | None = None) -> Gathering:
    """
    Search every chosen collection and choose what to read. Raises InvestigationError-compatible RetrievalError only through the caller
    (analysis.retrieve / investigate translate it). `known_chunks` are passages an earlier round already holds.
    """
    from investigations.analysis import InvestigationError               # local import: analysis imports this module

    if mode not in MODES:
        raise InvestigationError(422, "invalid_mode", "Mode must be 'fast' or 'comprehensive'.")
    cfg = limits(mode)
    depth = per_scope if per_scope is not None else cfg["depth_per_scope"]
    service = get_retrieval_service()
    out = Gathering(mode=mode, limits=cfg)
    usable_all: dict[str, object] = {}
    db_ids = None
    fast_unread: list[tuple] = []
    for scope in scopes:
        info = out.scopes[scope] = {"relevant": 0, "new": 0, "stale_skipped": 0, "index_available": True, "not_indexed": 0, "index_entries_without_chunk": 0, "pool_limited": False, "searched": 0, "below_threshold": 0}
        try:
            if mode == "fast":
                # Start with a pool a few times deeper than what is read. While the search comes back full (so more relevant passages may exist) the pool is
                # doubled, up to FAST_POOL_MAX, so that one document's strong chunks cannot fill it before diversity gets to choose.
                top_k = min(FAST_POOL_MAX, depth * FAST_POOL_FACTOR + len(known_chunks))
                while True:
                    result = service.retrieve(role="admin", purpose="research", requested_scopes=[scope], question=question, top_k=top_k, max_top_k=FAST_POOL_MAX)
                    if len(result.hits) < top_k or top_k >= FAST_POOL_MAX:
                        break
                    top_k = min(FAST_POOL_MAX, top_k * 2)
            else:
                top_k = depth + len(known_chunks)
                result = service.retrieve(role="admin", purpose="research", requested_scopes=[scope], question=question, top_k=top_k, max_top_k=top_k)
        except RetrievalError as error:
            raise InvestigationError(503, "retrieval_unavailable", f"Search is unavailable ({error.code}).") from None
        if scope in result.scopes_without_index:
            info["index_available"] = False
            out.gaps.append({"source": "system", "text": f"Collection '{scope}' has no search index, so nothing from it was analysed.", "partial": True})
            continue
        info["stale_skipped"] = result.stale_hits_skipped
        usable = [h for h in result.hits if h.score >= llm_config.min_score()]
        fresh = [h for h in usable if h.chunk_id not in known_chunks]
        info["relevant"], info["new"] = len(usable), len(fresh)
        info["searched"], info["below_threshold"] = len(result.hits), len(result.hits) - len(usable)        # what the search returned, and how much of it scored under RAG_MIN_SCORE
        out.already += len(usable) - len(fresh)
        if not usable:
            out.gaps.append({"source": "system", "text": f"No passages in collection '{scope}' were relevant enough to the question."})
        elif mode == "comprehensive" and len(result.hits) >= depth + len(known_chunks) and len(usable) == len(result.hits):
            info["pool_limited"] = True
            out.gaps.append({"source": "system", "text": f"Collection '{scope}' has more relevant passages than the search depth of {cfg['depth_per_scope']}, so the weakest ones were not considered.", "partial": True})
        if result.stale_hits_skipped:
            out.gaps.append({"source": "system", "text": f"{result.stale_hits_skipped} search result(s) in collection '{scope}' pointed at passages that no longer exist or moved, and were left out.", "partial": True})
        try:
            if db_ids is None:
                db_ids = retrieval_repository.chunk_ids_by_scope()
            indexed = service.index_chunk_ids(scope) or set()
            info["not_indexed"] = len(db_ids.get(scope, set()) - indexed)
            info["index_entries_without_chunk"] = len(indexed - db_ids.get(scope, set()))
        except RetrievalError:
            pass
        if info["not_indexed"]:
            out.gaps.append({"source": "system", "text": f"{info['not_indexed']} passage(s) in collection '{scope}' are not in its search index (the index is out of date), so they could not be retrieved. Rebuild the index to include them.", "partial": True})
        if mode == "fast":
            # this collection's best passages by document diversity; the rest of its pool is recorded as not read
            ordered_scope, repeats_scope = diversify(fresh)
            for h in ordered_scope[:depth]:
                usable_all.setdefault(h.chunk_id, h)
            fast_unread += [(h, "passage_limit", {"n": depth}) for h in ordered_scope[depth:]] + [(h, "overlaps_selected_passage", {}) for h, _ in repeats_scope]
        else:
            for h in fresh:
                usable_all.setdefault(h.chunk_id, h)

    pool = list(usable_all.values())
    out.passages_retrieved = len(pool) + len(fast_unread)
    out.documents_retrieved = len({h.document_id for h in pool} | {h.document_id for h, _, _ in fast_unread})
    ordered, repeats = diversify(pool)

    if mode == "fast":
        taken = ordered[:cfg["max_passages"]]
        for hit in ordered[cfg["max_passages"]:]:
            out.skip(hit, "passage_limit", n=cfg["max_passages"])
        for hit, _ in repeats:
            out.skip(hit, "overlaps_selected_passage")
        for hit, code, values in fast_unread:
            out.skip(hit, code, **values)
        out.candidates = taken
    else:
        # repeats are still read, last: their text is mostly already covered, but a condition near the edge of a chunk may only appear in them
        sequence = ordered + [h for h, _ in repeats]
        out.candidates = sequence[:cfg["max_passages"]]
        for hit in sequence[cfg["max_passages"]:]:
            out.skip(hit, "ceiling", n=cfg["max_passages"])
    if len(out.skipped) and mode == "fast":
        out.gaps.append({"source": "system", "text": f"{len(out.skipped)} further relevant passage(s) were not analysed in fast mode. Run a comprehensive investigation to read them.", "partial": True})
    if mode == "comprehensive" and len(pool) > cfg["max_passages"]:
        out.gaps.append({"source": "system", "text": f"{len(pool) - cfg['max_passages']} further relevant passage(s) were not analysed (safety ceiling {cfg['max_passages']}).", "partial": True})
    return out


def waves(candidates: list, size: int) -> list[list]:
    return [candidates[i:i + size] for i in range(0, len(candidates), size)]
