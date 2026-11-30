"""One exception type for every authentication or authorization failure."""


class AuthError(Exception):
    """
    Raised by dependencies and services. main.py turns it into the platform's
    structured error body (the shape depends on the URL, see main.error_content).

    status:      "refused" (not allowed), "rejected" (bad input) or "error"
    error_code:  short machine-readable code, e.g. "not_authenticated"
    """

    def __init__(self, http_status: int, error_code: str, reason: str,
                 status: str = "refused", headers: dict | None = None):
        super().__init__(reason)
        self.http_status = http_status
        self.error_code = error_code
        self.reason = reason
        self.status = status
        self.headers = headers or {}
