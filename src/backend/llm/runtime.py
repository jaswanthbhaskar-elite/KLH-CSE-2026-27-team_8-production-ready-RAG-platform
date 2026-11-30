"""The shared generator, generation gate and query limiter. Tests plug in a stub with set_generator_override()."""

import threading

from llm import client, config
from llm.limits import GenerationGate, QueryRateLimiter
from llm.service import OllamaGenerator

_override = None
_default = OllamaGenerator()

_limits_lock = threading.Lock()
_gate: GenerationGate | None = None
_query_limiter = QueryRateLimiter()


def get_generator():
    return _override if _override is not None else _default


def set_generator_override(generator) -> None:
    global _override
    _override = generator


def get_generation_gate() -> GenerationGate:
    """
    The gate for the configured number of slots. If the setting changes while the
    server runs (only tests do that), a new gate is made; requests that already
    hold a slot finish on the old one.
    """
    global _gate
    limit = config.max_concurrent_generations()
    with _limits_lock:
        if _gate is None or _gate.limit != limit:
            _gate = GenerationGate(limit)
        return _gate


def get_query_limiter() -> QueryRateLimiter:
    return _query_limiter


def reset_limits() -> None:
    """Forget all counters, slots and the cached model name (used between tests)."""
    global _gate
    with _limits_lock:
        _gate = None
    _query_limiter.reset()
    client.invalidate_model_cache()


def reset() -> None:
    set_generator_override(None)
    reset_limits()
