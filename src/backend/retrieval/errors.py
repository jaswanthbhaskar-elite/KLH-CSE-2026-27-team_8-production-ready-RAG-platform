"""Exceptions used by the retrieval package."""


class RetrievalError(Exception):
    """
    Retrieval could not be completed (model missing, index damaged, ...).

    `code` is a short machine-readable reason. `message` is safe to show to
    API clients and never contains file paths or internal details.
    """

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class EmbeddingError(RetrievalError):
    """The embedding model is missing, failed to load, or returned bad output."""


class VectorIndexError(RetrievalError):
    """An index file is missing, damaged, or was built by a different model."""


class RetrievalAuthorizationError(Exception):
    """
    The role may not search the requested scopes for the stated purpose.

    Raised BEFORE any index is opened. `stage` is "purpose" or "scope".
    """

    def __init__(self, stage: str, reason: str):
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


class InvalidRetrievalRequest(ValueError):
    """The question or top_k is not acceptable."""
