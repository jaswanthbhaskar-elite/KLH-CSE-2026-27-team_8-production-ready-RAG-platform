"""
The shared, lazily created retrieval service used by the API.

The embedding model is created once and reused. Tests call
set_embedder_override() to plug in a fake embedder, then reset().
"""

import threading

from retrieval.embedder import Embedder, SentenceTransformerEmbedder
from retrieval.service import RetrievalService

_lock = threading.Lock()
_embedder: Embedder | None = None
_override: Embedder | None = None
_service: RetrievalService | None = None


def get_embedder() -> Embedder:
    """The embedder to use: a test override, or the real model (created once)."""
    global _embedder
    if _override is not None:
        return _override
    with _lock:
        if _embedder is None:
            _embedder = SentenceTransformerEmbedder()
        return _embedder


def get_retrieval_service() -> RetrievalService:
    global _service
    with _lock:
        if _service is None:
            _service = RetrievalService(embedder_provider=get_embedder)
        return _service


def set_embedder_override(embedder: Embedder | None) -> None:
    """Use `embedder` instead of the real model (None removes the override)."""
    global _override
    _override = embedder
    get_retrieval_service().clear_cache()


def reset() -> None:
    """Forget the override and cached indexes (used between tests)."""
    set_embedder_override(None)
