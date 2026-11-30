"""
Building and inspecting the on-disk vector indexes.

build_indexes() reads every chunk from SQLite, embeds the chunk text in
batches, and writes one index per knowledge scope. It is run on demand
(python -m retrieval.build_index), not on every upload, because loading the
model is slow. Until it is run again, new uploads are not searchable and
deleted documents are filtered out at query time (see service.py).
"""

import itertools
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from governance.access_control import ROLE_PERMISSIONS
from retrieval import config, repository
from retrieval.embedder import Embedder
from retrieval.errors import VectorIndexError
from retrieval.vector_index import IndexEntry, ScopeIndex


@dataclass(frozen=True)
class BuildReport:
    model_name: str
    dimension: int
    built: dict[str, int]      # scope -> number of vectors written
    removed: list[str]         # scopes whose old index was deleted (no chunks left)


@dataclass(frozen=True)
class ScopeStatus:
    scope: str
    state: str                 # ok | missing | stale | orphaned | damaged
    sqlite_chunks: int
    indexed_vectors: int
    model_name: str | None


def known_scopes() -> list[str]:
    """Every scope that any role can use."""
    return sorted(set(itertools.chain.from_iterable(ROLE_PERMISSIONS.values())))


def _scopes_on_disk(index_dir: Path) -> list[str]:
    if not index_dir.exists():
        return []
    return sorted(p.name[: -len(".index.json")] for p in index_dir.glob("*.index.json"))


def _embed_in_batches(embedder: Embedder, texts: list[str]) -> np.ndarray:
    parts = []
    for start in range(0, len(texts), config.EMBED_BATCH_SIZE):
        parts.append(embedder.embed_texts(texts[start:start + config.EMBED_BATCH_SIZE]))
    return np.vstack(parts)


def build_indexes(embedder: Embedder, index_dir: Path | None = None) -> BuildReport:
    """Rebuild the index of every scope that has chunks; delete indexes of empty scopes."""
    index_dir = Path(index_dir) if index_dir else config.get_index_dir()
    grouped = repository.chunks_grouped_by_scope()

    built: dict[str, int] = {}
    dimension = 0
    for scope, records in sorted(grouped.items()):
        vectors = _embed_in_batches(embedder, [record.text for record in records])
        entries = [IndexEntry(record.chunk_id, record.document_id) for record in records]
        index = ScopeIndex.build(scope, embedder.model_name, entries, vectors)
        index.save(index_dir)
        built[scope] = len(entries)
        dimension = index.dimension

    removed = [
        scope
        for scope in sorted(set(known_scopes()) | set(_scopes_on_disk(index_dir)))
        if scope not in grouped and ScopeIndex.delete(index_dir, scope)
    ]
    return BuildReport(embedder.model_name, dimension, built, removed)


def index_status(index_dir: Path | None = None) -> list[ScopeStatus]:
    """Compare each scope's index with the chunks currently in SQLite."""
    index_dir = Path(index_dir) if index_dir else config.get_index_dir()
    sqlite_ids = repository.chunk_ids_by_scope()
    statuses = []

    for scope in sorted(set(known_scopes()) | set(sqlite_ids) | set(_scopes_on_disk(index_dir))):
        expected = sqlite_ids.get(scope, set())
        if not ScopeIndex.exists(index_dir, scope):
            state = "missing" if expected else "ok"  # nothing to index is fine
            statuses.append(ScopeStatus(scope, state, len(expected), 0, None))
            continue
        try:
            index = ScopeIndex.load(index_dir, scope)
        except VectorIndexError:
            statuses.append(ScopeStatus(scope, "damaged", len(expected), 0, None))
            continue

        indexed = {entry.chunk_id for entry in index.entries}
        if not expected:
            state = "orphaned"
        elif indexed == expected:
            state = "ok"
        else:
            state = "stale"
        statuses.append(ScopeStatus(scope, state, len(expected), index.count, index.model_name))
    return statuses
