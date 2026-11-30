"""
Turning text into embedding vectors.

An embedding is a list of numbers (384 for MiniLM) that captures the meaning
of a text. Texts with similar meaning get vectors that point in similar
directions. We normalize every vector to length 1, so the dot product of two
vectors equals their cosine similarity (1.0 = same direction, 0 = unrelated).

`Embedder` is a small interface. The real implementation uses
sentence-transformers. Tests use a tiny fake that needs no download.
"""

import threading
from typing import Protocol, Sequence

import numpy as np

from retrieval import config
from retrieval.errors import EmbeddingError


class Embedder(Protocol):
    """Anything that can turn texts into unit-length float32 vectors."""

    model_name: str

    @property
    def dimension(self) -> int: ...

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        """Return a (len(texts), dimension) float32 matrix."""
        ...

    def embed_query(self, text: str) -> np.ndarray:
        """Return one (dimension,) float32 vector."""
        ...


def to_unit_matrix(vectors, expected_dimension: int | None = None) -> np.ndarray:
    """
    Validate model output and scale each row to length 1.

    Rejects wrong shapes, NaN/infinite numbers, and (optionally) a wrong
    dimension. All-zero rows stay zero instead of becoming NaN.
    """
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[0] == 0 or matrix.shape[1] == 0:
        raise EmbeddingError("embedding_bad_output", "The embedding model returned unusable output.")
    if expected_dimension is not None and matrix.shape[1] != expected_dimension:
        raise EmbeddingError("embedding_bad_output", "The embedding model returned unusable output.")
    if not np.isfinite(matrix).all():
        raise EmbeddingError("embedding_bad_output", "The embedding model returned unusable output.")

    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return np.ascontiguousarray(matrix / norms, dtype=np.float32)


class SentenceTransformerEmbedder:
    """
    Local embeddings with sentence-transformers (default: all-MiniLM-L6-v2).

    - Runs on CPU. No API key, no paid service.
    - The model is downloaded once from Hugging Face and cached on disk.
      Set HF_HUB_OFFLINE=1 afterwards to forbid any network use.
    - It is loaded lazily, on first use, so importing this module is cheap.
    - trust_remote_code stays False: no code from the model repo is executed.
    """

    def __init__(self, model_name: str | None = None, batch_size: int | None = None):
        self.model_name = model_name or config.get_model_name()
        self.batch_size = batch_size or config.EMBED_BATCH_SIZE
        self._model = None
        self._dimension: int | None = None
        self._load_lock = threading.Lock()

    def _load(self):
        with self._load_lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError:
                raise EmbeddingError(
                    "embedding_dependency_missing",
                    "The embedding library is not installed.",
                ) from None
            try:
                model = SentenceTransformer(self.model_name, device="cpu", trust_remote_code=False)
            except Exception:  # noqa: BLE001 - download, cache and format errors vary widely
                raise EmbeddingError(
                    "embedding_model_unavailable",
                    "The embedding model could not be loaded.",
                ) from None
            self._model = model
            self._dimension = int(model.get_sentence_embedding_dimension())
            return model

    @property
    def dimension(self) -> int:
        self._load()
        return int(self._dimension)

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if len(texts) == 0:
            raise EmbeddingError("embedding_bad_input", "There is no text to embed.")
        model = self._load()
        try:
            vectors = model.encode(
                list(texts),
                batch_size=self.batch_size,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception:  # noqa: BLE001
            raise EmbeddingError("embedding_failed", "The embedding model failed.") from None
        return to_unit_matrix(vectors, expected_dimension=self._dimension)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_texts([text])[0]
