"""
A small, dependency-free token ESTIMATOR.

Why an estimate? The real tokenizer belongs to whichever Ollama model the person installed
(llama, qwen, phi ... each differ), and loading it would need an extra dependency or a download.
So the platform counts tokens itself, on purpose a little HIGH, and then:

  * multiplies by RAG_TOKEN_SAFETY_FACTOR (default 1.15) and keeps a separate safety margin;
  * after each answer compares the estimate with the count Ollama reports (prompt_eval_count)
    and records the ratio in the audit log, so the factor can be tuned from real data;
  * withholds an answer if Ollama reports a prompt larger than the budget allowed.

How tokens are counted (modern BPE tokenizers split text roughly like this):
  * a run of letters costs 1 token per 4 characters, at least 1  ("tuition" = 2, "fee" = 1)
  * a run of digits costs 1 token per 2 digits ("2026" = 2)
  * every punctuation or symbol character costs 1
  * every non-ASCII character costs 2 (CJK, accents inside words, emoji are often 2 or more)
  * a run of spaces costs 0 (merged into the next word); a line break costs 1

The raw count is an integer sum, and the factor is applied once at the end with rounding UP, so
count(a) + count(b) >= count(a + b): adding up pieces can only over-estimate, never under-estimate.
"""

import math
import re

from llm import config

_PIECES = re.compile(r"[A-Za-z]+|\d+|\n+|[ \t\r\f\v]+|[^\x00-\x7f]|.", re.DOTALL)

# Special tokens and role headers a chat template adds around each message.
TEMPLATE_TOKENS_PER_MESSAGE = 12
TEMPLATE_TOKENS_BASE = 16


def raw_tokens(text: str) -> int:
    total = 0
    for piece in _PIECES.findall(text):
        first = piece[0]
        if first.isspace():
            total += 1 if "\n" in piece else 0
        elif piece.isascii() and first.isalpha():
            total += max(1, math.ceil(len(piece) / 4))
        elif piece.isascii() and first.isdigit():
            total += math.ceil(len(piece) / 2)
        elif not piece.isascii():
            total += 2
        else:
            total += 1
    return total


def estimate_tokens(text: str, factor: float | None = None) -> int:
    """Estimated tokens for `text`, safety factor included, rounded up."""
    factor = config.token_safety_factor() if factor is None else factor
    return math.ceil(raw_tokens(text) * factor)


def template_overhead(message_count: int = 2) -> int:
    return TEMPLATE_TOKENS_BASE + TEMPLATE_TOKENS_PER_MESSAGE * message_count
