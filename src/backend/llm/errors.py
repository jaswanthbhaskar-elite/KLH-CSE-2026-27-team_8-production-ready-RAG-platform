"""Failures of answer generation. Each has a stable code the API and UI can use."""


class LLMError(Exception):
    code = "generation_failed"
    reason = "The answer could not be generated."

    def __init__(self, reason: str | None = None):
        super().__init__(reason or self.reason)
        self.reason = reason or self.reason


class LLMUnavailable(LLMError):
    code = "ollama_unavailable"
    reason = "The local language model service (Ollama) is not reachable."


class ModelNotConfigured(LLMError):
    code = "model_not_configured"
    reason = "No language model is configured. Set OLLAMA_MODEL to an installed model."


class ModelNotFound(LLMError):
    code = "model_not_found"
    reason = "The configured language model is not installed in Ollama."


class GenerationTimeout(LLMError):
    code = "generation_timeout"
    reason = "The language model took too long to answer."


class InvalidModelResponse(LLMError):
    code = "invalid_model_response"
    reason = "The language model returned a response that could not be used."


class ContextBudgetExceeded(LLMError):
    """
    The question and the evidence cannot be fitted into the model's context window with room left
    for the answer. Raised BEFORE Ollama is called: a prompt is never sent that would be cut off.
    `diagnostics` holds the token accounting for the audit log.
    """

    code = "context_budget_exceeded"
    reason = "The retrieved evidence could not be fitted into the language model's context window."

    def __init__(self, reason: str | None = None, diagnostics: dict | None = None):
        super().__init__(reason)
        self.diagnostics = diagnostics


class ContextOverflow(LLMError):
    """Ollama reported a prompt larger than the budget allowed, so the answer is withheld."""

    code = "context_overflow"
    reason = ("The language model reported a longer prompt than planned, so its answer was withheld. "
              "Raise RAG_TOKEN_SAFETY_FACTOR or OLLAMA_NUM_CTX.")

    def __init__(self, reason: str | None = None, diagnostics: dict | None = None):
        super().__init__(reason)
        self.diagnostics = diagnostics
