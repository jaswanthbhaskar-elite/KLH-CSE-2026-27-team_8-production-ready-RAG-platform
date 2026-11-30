"""
A persistent FAISS index for ONE knowledge scope.

Why one index per scope? A user may only search scopes their role is allowed
to see. If every chunk lived in one big index we would have to search
everything and filter afterwards, which can leak through ranking and can
starve the real results. With one index per scope, vectors from scopes the
user cannot access are never even opened.

On disk, for a scope called "course_materials":
    course_materials.index.faiss   the vectors (FAISS "flat inner product" index)
    course_materials.index.json    metadata: model, dimension, SHA-256 of the
                                   .faiss file, and one entry per vector
                                   (chunk_id and document_id, in vector order)

"Flat" means exact search (no approximation). It is simple and fast enough
for tens of thousands of chunks.

Files are written through Python file I/O (faiss.serialize_index) rather than
faiss.write_index, because FAISS can fail on non-ASCII Windows paths.
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import faiss
import numpy as np

from retrieval import config
from retrieval.errors import VectorIndexError

# Scope names become part of file names, so only a safe alphabet is allowed.
_SAFE_SCOPE = re.compile(r"^[a-z0-9_]{1,64}$")


@dataclass(frozen=True)
class IndexEntry:
    """Maps one vector (by its position in the index) back to SQLite rows."""

    chunk_id: str
    document_id: str


def _paths(directory: Path, scope: str) -> tuple[Path, Path]:
    if not _SAFE_SCOPE.match(scope):
        raise VectorIndexError("invalid_scope_name", "Invalid knowledge scope name.")
    base = Path(directory)
    return base / f"{scope}.index.faiss", base / f"{scope}.index.json"


def _fail(code: str, message: str = "The vector index is unavailable or damaged. Rebuild it.") -> VectorIndexError:
    return VectorIndexError(code, message)


def _write_atomically(path: Path, data: bytes) -> Path:
    """Write to a temporary file next to the target (replaced into place later)."""
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return temporary


class ScopeIndex:
    """Vectors and their chunk references for a single knowledge scope."""

    def __init__(self, scope: str, model_name: str, dimension: int,
                 entries: list[IndexEntry], faiss_index, built_at: str):
        self.scope = scope
        self.model_name = model_name
        self.dimension = dimension
        self.entries = entries
        self.built_at = built_at
        self._index = faiss_index

    @property
    def count(self) -> int:
        return len(self.entries)

    # ----- building -----

    @classmethod
    def build(cls, scope: str, model_name: str, entries: list[IndexEntry],
              vectors: np.ndarray) -> "ScopeIndex":
        """Create an index from unit-length vectors (one per entry, same order)."""
        _paths(Path("."), scope)  # validates the scope name
        vectors = np.ascontiguousarray(vectors, dtype=np.float32)
        if vectors.ndim != 2 or vectors.shape[0] == 0:
            raise _fail("index_build_empty", "There are no vectors to index.")
        if vectors.shape[0] != len(entries):
            raise _fail("index_build_mismatch", "Vector count does not match chunk count.")
        if not np.isfinite(vectors).all():
            raise _fail("index_build_bad_vectors", "Vectors contain invalid numbers.")

        dimension = int(vectors.shape[1])
        index = faiss.IndexFlatIP(dimension)  # inner product == cosine for unit vectors
        index.add(vectors)
        return cls(scope, model_name, dimension, list(entries), index,
                   datetime.now(timezone.utc).isoformat())

    # ----- searching -----

    def search(self, query_vector: np.ndarray, k: int) -> list[tuple[IndexEntry, float]]:
        """Return up to k (entry, similarity) pairs, best first."""
        query = np.ascontiguousarray(query_vector, dtype=np.float32).reshape(1, -1)
        if query.shape[1] != self.dimension:
            raise _fail("index_dimension_mismatch",
                        "The question embedding does not match this index. Rebuild the index.")
        if k < 1 or self.count == 0:
            return []

        scores, positions = self._index.search(query, min(k, self.count))
        results = []
        for score, position in zip(scores[0], positions[0]):
            if position < 0:  # FAISS pads with -1 when fewer results exist
                continue
            results.append((self.entries[int(position)], float(score)))
        return results

    # ----- saving and loading -----

    def save(self, directory: Path) -> None:
        """Write the index and its metadata. Replaces any older index for this scope."""
        faiss_path, meta_path = _paths(directory, self.scope)
        Path(directory).mkdir(parents=True, exist_ok=True)

        index_bytes = faiss.serialize_index(self._index).tobytes()
        metadata = {
            "format_version": config.INDEX_FORMAT_VERSION,
            "scope": self.scope,
            "model_name": self.model_name,
            "dimension": self.dimension,
            "count": self.count,
            "metric": "inner_product",
            "normalized": True,
            "built_at": self.built_at,
            "index_sha256": hashlib.sha256(index_bytes).hexdigest(),
            "entries": [{"chunk_id": e.chunk_id, "document_id": e.document_id}
                        for e in self.entries],
        }
        meta_bytes = json.dumps(metadata).encode("utf-8")

        tmp_faiss = _write_atomically(faiss_path, index_bytes)
        tmp_meta = _write_atomically(meta_path, meta_bytes)
        os.replace(tmp_faiss, faiss_path)
        os.replace(tmp_meta, meta_path)

    @classmethod
    def load(cls, directory: Path, scope: str) -> "ScopeIndex":
        """
        Load and VERIFY an index. Any problem raises VectorIndexError.

        Checks: both files exist, metadata is valid JSON of the right version
        and scope, the .faiss file matches its recorded SHA-256, and the
        vector count and dimension agree with the metadata.
        """
        faiss_path, meta_path = _paths(directory, scope)
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            index_bytes = faiss_path.read_bytes()
        except FileNotFoundError:
            raise _fail("index_missing", "No vector index exists for this scope.") from None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise _fail("index_corrupt") from None

        try:
            if (meta["format_version"] != config.INDEX_FORMAT_VERSION
                    or meta["scope"] != scope):
                raise _fail("index_version_mismatch")
            if hashlib.sha256(index_bytes).hexdigest() != meta["index_sha256"]:
                raise _fail("index_corrupt")

            entries = [IndexEntry(str(e["chunk_id"]), str(e["document_id"]))
                       for e in meta["entries"]]
            dimension, count = int(meta["dimension"]), int(meta["count"])
            if count != len(entries) or count < 1 or dimension < 1:
                raise _fail("index_corrupt")

            faiss_index = faiss.deserialize_index(np.frombuffer(index_bytes, dtype=np.uint8))
            if faiss_index.ntotal != count or faiss_index.d != dimension:
                raise _fail("index_corrupt")

            return cls(scope, str(meta["model_name"]), dimension, entries,
                       faiss_index, str(meta["built_at"]))
        except VectorIndexError:
            raise
        except Exception:  # noqa: BLE001 - missing keys, wrong types, FAISS errors
            raise _fail("index_corrupt") from None

    # ----- file helpers -----

    @staticmethod
    def exists(directory: Path, scope: str) -> bool:
        faiss_path, meta_path = _paths(directory, scope)
        return faiss_path.exists() and meta_path.exists()

    @staticmethod
    def delete(directory: Path, scope: str) -> bool:
        """Remove a scope's index files. Returns True if anything was removed."""
        removed = False
        for path in _paths(directory, scope):
            try:
                path.unlink()
                removed = True
            except FileNotFoundError:
                pass
        return removed

    @staticmethod
    def file_signature(directory: Path, scope: str) -> tuple | None:
        """Cheap change detector (mtime and size of both files), or None if missing."""
        try:
            return tuple(
                (stat.st_mtime_ns, stat.st_size)
                for stat in (p.stat() for p in _paths(directory, scope))
            )
        except FileNotFoundError:
            return None
