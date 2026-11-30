"""Small HTTP client for Ollama's local API (uses httpx, which is already a dependency)."""

import threading
import time

import httpx

from llm import config
from llm.errors import (
    GenerationTimeout,
    InvalidModelResponse,
    LLMUnavailable,
    ModelNotConfigured,
    ModelNotFound,
)


def _client(timeout: float | None = None) -> httpx.Client:
    return httpx.Client(base_url=config.base_url(), timeout=timeout or config.timeout_seconds(), trust_env=False)


def list_models() -> list[str]:
    """Names of the models installed in Ollama (GET /api/tags)."""
    try:
        with _client(timeout=min(10.0, config.timeout_seconds())) as client:
            response = client.get("/api/tags")
    except httpx.TimeoutException:
        raise LLMUnavailable("Ollama did not respond in time.") from None
    except httpx.HTTPError:
        raise LLMUnavailable() from None
    if response.status_code != 200:
        raise LLMUnavailable(f"Ollama answered with HTTP {response.status_code}.")
    try:
        models = response.json().get("models", [])
        return [item["name"] for item in models if isinstance(item, dict) and isinstance(item.get("name"), str)]
    except (ValueError, AttributeError):
        raise InvalidModelResponse("Ollama returned an unreadable model list.") from None


def _is_embedding_only(name: str) -> bool:
    lowered = name.lower()
    return "embed" in lowered or "bge" in lowered or "minilm" in lowered


# The resolved model name is reused for a short time so that every query does not
# also ask Ollama for its model list. Only SUCCESSFUL lookups are cached, and the
# cache is dropped as soon as a chat call shows the model or Ollama has gone.
_cache_lock = threading.Lock()
_cached: dict = {"key": None, "model": None, "expires": 0.0}


def invalidate_model_cache() -> None:
    with _cache_lock:
        _cached.update(key=None, model=None, expires=0.0)


def resolve_model(installed: list[str] | None = None) -> str:
    """
    The model to use for a query.

    With no argument the answer is cached for OLLAMA_MODEL_CACHE_SECONDS. Passing
    an explicit `installed` list (the admin status page does) always works from
    that list and never reads or writes the cache.
    """
    if installed is not None:
        return _select_model(installed)

    ttl = config.model_cache_seconds()
    key = (config.base_url(), config.configured_model())
    now = time.monotonic()
    if ttl > 0:
        with _cache_lock:
            if _cached["key"] == key and now < _cached["expires"]:
                return _cached["model"]
    model = _select_model(list_models())
    if ttl > 0:
        with _cache_lock:
            _cached.update(key=key, model=model, expires=time.monotonic() + ttl)
    return model


def _select_model(installed: list[str]) -> str:
    """
    Pick the model to use. The configured name must be installed (a missing
    ":latest" tag is accepted). With no configured name, a model is chosen only
    when exactly one chat model is installed. Nothing is ever downloaded.
    """
    wanted = config.configured_model()
    if wanted:
        candidates = {wanted, wanted if ":" in wanted else f"{wanted}:latest"}
        for name in installed:
            if name in candidates:
                return name
        raise ModelNotFound(f"The model '{wanted}' is not installed in Ollama. Run 'ollama list' to see installed models.")
    chat_models = [name for name in installed if not _is_embedding_only(name)]
    if len(chat_models) == 1:
        return chat_models[0]
    if not chat_models:
        raise ModelNotFound("Ollama has no language model installed.")
    raise ModelNotConfigured("Several models are installed. Set OLLAMA_MODEL to the one to use.")


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def chat_json(model: str, messages: list[dict], schema: dict) -> str:
    """Ask for one complete (non-streamed) JSON reply and return its text."""
    return chat_json_with_usage(model, messages, schema)[0]


def chat_json_with_usage(model: str, messages: list[dict], schema: dict, *,
                         num_ctx: int | None = None, num_predict: int | None = None) -> tuple[str, dict]:
    """
    Like chat_json, but also returns the token counts Ollama reports for the call
    ({"prompt_eval_count": int | None, "eval_count": int | None}).

    num_ctx is the window the prompt was budgeted for and num_predict caps the reply at the
    generation reserve; passing them keeps the request identical to the plan.
    """
    options = {"temperature": config.temperature(), "num_ctx": config.num_ctx() if num_ctx is None else num_ctx}
    if num_predict is not None:
        options["num_predict"] = num_predict
    payload = {"model": model, "messages": messages, "stream": False, "format": schema, "options": options}
    try:
        with _client() as client:
            response = client.post("/api/chat", json=payload)
    except httpx.TimeoutException:
        raise GenerationTimeout() from None
    except httpx.HTTPError:
        invalidate_model_cache()
        raise LLMUnavailable() from None

    if response.status_code == 404:
        invalidate_model_cache()
        raise ModelNotFound(f"The model '{model}' is not installed in Ollama.")
    if response.status_code != 200:
        invalidate_model_cache()
        raise LLMUnavailable(f"Ollama answered with HTTP {response.status_code}.")
    try:
        body = response.json()
        content = body["message"]["content"]
    except (ValueError, KeyError, TypeError):
        raise InvalidModelResponse() from None
    if not isinstance(content, str):
        raise InvalidModelResponse()
    usage = {"prompt_eval_count": _count(body.get("prompt_eval_count")), "eval_count": _count(body.get("eval_count"))}
    return content, usage
