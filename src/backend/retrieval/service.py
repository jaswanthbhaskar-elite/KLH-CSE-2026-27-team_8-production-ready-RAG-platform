"""
Governed semantic retrieval.

    retrieve(role, purpose, requested_scopes, question)

ORDER OF OPERATIONS (this order is the security design):
  1. Purpose check and scope check (the existing governance functions).
     If either fails, RetrievalAuthorizationError is raised and NOTHING else
     happens: no index is opened, no model is loaded, no SQL is run.
  2. Validate the question and top_k.
  3. Open only the indexes of the AUTHORIZED scopes.
  4. Embed the question, search each opened index.
  5. Look every hit up in SQLite and drop it unless the chunk still exists,
     belongs to the document the index says, and that document is still in
     one of the authorized scopes. Text and metadata come from SQLite only.

The service never logs question text or chunk text.
"""

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from governance.access_control import check_access
from governance.purpose_control import check_purpose
from retrieval import config, repository
from retrieval.embedder import Embedder
from retrieval.errors import (
    InvalidRetrievalRequest,
    RetrievalAuthorizationError,
    VectorIndexError,
)
from retrieval.vector_index import ScopeIndex


@dataclass(frozen=True)
class RetrievedChunk:
    """One search hit, with everything needed to cite it."""

    chunk_id: str
    document_id: str
    filename: str
    knowledge_scope: str
    page_number: int | None
    chunk_index: int
    score: float          # cosine similarity, higher is more similar
    text: str

    def to_source(self, excerpt_chars: int | None = None) -> dict:
        """Citation-style dict for API responses (excerpt only, not the whole chunk)."""
        limit = config.EXCERPT_CHARS if excerpt_chars is None else excerpt_chars
        return {
            "document_id": self.document_id,
            "filename": self.filename,
            "chunk_id": self.chunk_id,
            "page_number": self.page_number,
            "score": round(self.score, 4),
            "excerpt": self.text[:limit],
        }


@dataclass(frozen=True)
class RetrievalResult:
    hits: list[RetrievedChunk]
    scopes_searched: list[str] = field(default_factory=list)
    scopes_without_index: list[str] = field(default_factory=list)
    stale_hits_skipped: int = 0

    @property
    def index_available(self) -> bool:
        return bool(self.scopes_searched)


class RetrievalService:
    def __init__(self, embedder_provider: Callable[[], Embedder], index_dir: Path | None = None):
        """
        embedder_provider is called only when a question actually has to be
        embedded, so the model is never loaded for refused requests or for
        scopes that have no index.
        """
        self._embedder_provider = embedder_provider
        self._index_dir = Path(index_dir) if index_dir else None
        self._cache: dict[tuple, tuple[tuple, ScopeIndex]] = {}
        self._lock = threading.Lock()

    # ----- helpers -----

    def _directory(self) -> Path:
        return self._index_dir or config.get_index_dir()

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def _load_index(self, directory: Path, scope: str) -> ScopeIndex | None:
        """Load a scope's index (cached until its files change). None if it does not exist."""
        signature = ScopeIndex.file_signature(directory, scope)
        if signature is None:
            return None
        key = (str(directory), scope)
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] == signature:
                return cached[1]
        index = ScopeIndex.load(directory, scope)  # may raise VectorIndexError
        with self._lock:
            self._cache[key] = (signature, index)
        return index

    @staticmethod
    def _authorize(role: str, purpose: str, requested_scopes: list[str] | None) -> list[str]:
        purpose_check = check_purpose(role, purpose)
        if not purpose_check["allowed"]:
            raise RetrievalAuthorizationError("purpose", purpose_check["reason"])

        access_check = check_access(role, requested_scopes)
        if not access_check["allowed"]:
            raise RetrievalAuthorizationError("scope", access_check["reason"])

        return list(dict.fromkeys(requested_scopes))

    @staticmethod
    def _validate(question: str, top_k: int | None, max_top_k: int | None = None) -> tuple[str, int]:
        if not isinstance(question, str) or not question.strip():
            raise InvalidRetrievalRequest("The question must not be empty.")
        question = question.strip()
        if len(question) > config.MAX_QUESTION_CHARS:
            raise InvalidRetrievalRequest(
                f"The question is longer than {config.MAX_QUESTION_CHARS} characters."
            )
        top_k = config.DEFAULT_TOP_K if top_k is None else top_k
        ceiling = config.MAX_TOP_K if max_top_k is None else max_top_k
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= ceiling:
            raise InvalidRetrievalRequest(f"top_k must be a whole number from 1 to {ceiling}.")
        return question, top_k

    def index_chunk_ids(self, scope: str) -> set[str] | None:
        """Chunk IDs held by a scope's index, or None if the scope has no index. Used to report chunks the index does not cover. Reads no text."""
        index = self._load_index(self._directory(), scope)
        return None if index is None else {entry.chunk_id for entry in index.entries}

    # ----- main entry point -----

    def retrieve(self, *, role: str, purpose: str, requested_scopes: list[str] | None,
                 question: str, top_k: int | None = None, max_top_k: int | None = None) -> RetrievalResult:
        """`max_top_k` raises the ceiling on top_k for callers that must read deeper than a chat answer (investigations). Authorization is unchanged."""
        # 1. Authorization FIRST. Nothing below runs unless this passes.
        scopes = self._authorize(role, purpose, requested_scopes)
        allowed_scopes = set(scopes)

        # 2. Input validation
        question, top_k = self._validate(question, top_k, max_top_k)

        # 3. Open only the authorized scopes' indexes
        directory = self._directory()
        indexes: list[ScopeIndex] = []
        without_index: list[str] = []
        for scope in scopes:
            index = self._load_index(directory, scope)
            if index is None:
                without_index.append(scope)
            else:
                indexes.append(index)
        if not indexes:
            return RetrievalResult(hits=[], scopes_without_index=without_index)

        # 4. Embed the question (loads the model on first use) and search
        embedder = self._embedder_provider()
        for index in indexes:
            if index.model_name != embedder.model_name:
                raise VectorIndexError(
                    "index_model_mismatch",
                    "The index was built with a different embedding model. Rebuild it.",
                )
        query_vector = embedder.embed_query(question)

        fetch_k = top_k * config.OVERFETCH_FACTOR
        candidates = []  # (score, scope, entry)
        for index in indexes:
            for entry, score in index.search(query_vector, fetch_k):
                candidates.append((score, index.scope, entry))

        # 5. Re-check every hit against SQLite (the source of truth)
        records = repository.fetch_chunks(entry.chunk_id for _, _, entry in candidates)
        candidates.sort(key=lambda item: (-item[0], item[2].chunk_id))

        hits: list[RetrievedChunk] = []
        skipped = 0
        for score, scope, entry in candidates:
            record = records.get(entry.chunk_id)
            if (
                record is None                                # chunk or document was deleted
                or record.document_id != entry.document_id    # index no longer matches the database
                or record.knowledge_scope != scope            # document moved to another scope
                or record.knowledge_scope not in allowed_scopes
            ):
                skipped += 1
                continue
            if len(hits) < top_k:
                hits.append(RetrievedChunk(
                    chunk_id=record.chunk_id,
                    document_id=record.document_id,
                    filename=record.filename,
                    knowledge_scope=record.knowledge_scope,
                    page_number=record.page_number,
                    chunk_index=record.chunk_index,
                    score=score,
                    text=record.text,
                ))

        return RetrievalResult(
            hits=hits,
            scopes_searched=[index.scope for index in indexes],
            scopes_without_index=without_index,
            stale_hits_skipped=skipped,
        )
