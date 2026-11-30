"""
Ollama and answer-generation settings (environment variables, read on every call).

OLLAMA_BASE_URL     default http://127.0.0.1:11434
OLLAMA_MODEL        name of an INSTALLED model, e.g. "llama3.2:3b". If empty, the
                    backend asks Ollama which models are installed and uses one
                    only when exactly one chat model is installed. It never
                    downloads a model.
OLLAMA_TIMEOUT      seconds to wait for one answer (default 120)
OLLAMA_TEMPERATURE  default 0.1 (low = stays close to the passages)
OLLAMA_NUM_CTX      context window to request (default 4096)
RAG_MIN_SCORE       passages below this cosine similarity are not given to the
                    model (default 0.25)
RAG_CONTEXT_PASSAGES  most passages put in the prompt (default 5)
RAG_PASSAGE_CHARS   DEPRECATED and ignored. It used to cut every passage at 2000 characters and
                    silently dropped the rest. Use the token settings below instead.

Token budget (see llm/budget.py). Every prompt is planned so that
    prompt tokens + generation reserve + safety margin <= OLLAMA_NUM_CTX
RAG_GENERATION_TOKENS    tokens kept free for the answer, also sent to Ollama as num_predict
                         (default 768; never more than half the context window)
RAG_CONTEXT_SAFETY_TOKENS  extra headroom for tokenizer differences and chat-template tokens
                         (default 192; never more than an eighth of the context window)
RAG_TOKEN_SAFETY_FACTOR  the token estimate is multiplied by this (default 1.15, range 1.0 to 3.0)
RAG_PASSAGE_TOKENS       most tokens one passage may use, so one long chunk cannot crowd out the
                         others (default 1100, about 3000 characters of English). A longer chunk is shortened visibly (see budget.py).

Protecting the API while the model is slow (all read on every call):
RAG_MAX_CONCURRENT_GENERATIONS  how many answers may be generated at the same time
                                (default 2). Further queries get HTTP 503 at once.
RAG_QUERY_RATE_LIMIT            queries one account may send per window (default 20)
RAG_QUERY_RATE_WINDOW           that window in seconds (default 60). Over it: HTTP 429.
OLLAMA_MODEL_CACHE_SECONDS      how long the resolved model name is reused before
                                asking Ollama again (default 30; 0 turns the cache off)
"""

import os


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except ValueError:
        return default


def base_url() -> str:
    return os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/")


def configured_model() -> str:
    return os.environ.get("OLLAMA_MODEL", "").strip()


def timeout_seconds() -> float:
    return _float("OLLAMA_TIMEOUT", 120.0)


def temperature() -> float:
    return _float("OLLAMA_TEMPERATURE", 0.1)


def num_ctx() -> int:
    return _int("OLLAMA_NUM_CTX", 4096, minimum=512)


def min_score() -> float:
    return _float("RAG_MIN_SCORE", 0.25)


def context_passages() -> int:
    return _int("RAG_CONTEXT_PASSAGES", 5)


def max_concurrent_generations() -> int:
    return _int("RAG_MAX_CONCURRENT_GENERATIONS", 2)


def query_rate_limit() -> int:
    return _int("RAG_QUERY_RATE_LIMIT", 20)


def query_rate_window() -> float:
    return max(1.0, _float("RAG_QUERY_RATE_WINDOW", 60.0))


def model_cache_seconds() -> float:
    return max(0.0, _float("OLLAMA_MODEL_CACHE_SECONDS", 30.0))


# What clients are told to wait when every generation slot is taken.
BUSY_RETRY_AFTER_SECONDS = 5


def passage_chars() -> int:
    return _int("RAG_PASSAGE_CHARS", 2000, minimum=200)


# ---- token budget -----------------------------------------------------------------------------

def passage_tokens() -> int:
    return _int("RAG_PASSAGE_TOKENS", 1100, minimum=100)


def token_safety_factor() -> float:
    return min(3.0, max(1.0, _float("RAG_TOKEN_SAFETY_FACTOR", 1.15)))


def generation_tokens() -> int:
    """Tokens reserved for the reply. Never more than half the window, so the prompt always has room."""
    return min(_int("RAG_GENERATION_TOKENS", 768, minimum=64), num_ctx() // 2)


def safety_tokens() -> int:
    """Headroom for tokenizer differences and chat-template tokens. Never more than an eighth of the window."""
    return min(_int("RAG_CONTEXT_SAFETY_TOKENS", 192, minimum=0), num_ctx() // 8)
