"""
Authentication settings. All values come from environment variables and are
read on every call, so tests and scripts can change them.

AUTH_SECRET_KEY            signing key for session tokens (32+ characters).
                           If not set, a random key is created once and saved to
                           backend/data/auth_secret.key (Git-ignored).
AUTH_SESSION_MINUTES       session lifetime (default 480 = 8 hours)
AUTH_COOKIE_SECURE         "1" to mark the cookie Secure (REQUIRED behind HTTPS).
                           Default "0" so http://localhost works in development.
AUTH_COOKIE_SAMESITE       lax (default), strict or none
AUTH_ALLOWED_EMAIL_DOMAINS comma-separated list, e.g. "klh.edu.in". Empty = any.
AUTH_ARGON2_TIME_COST / AUTH_ARGON2_MEMORY_KIB / AUTH_ARGON2_PARALLELISM
                           password-hash cost (defaults are the RFC 9106 low-memory profile)
AUTH_LOGIN_MAX_FAILURES / AUTH_LOGIN_WINDOW_SECONDS
                           lockout after too many failed logins (default 5 per 900 s)

Administrator two-step verification (TOTP, RFC 6238). It is mandatory for admins
and has no off switch.
AUTH_MFA_ENCRYPTION_KEY    key that protects the stored authenticator secrets (32+ characters).
                           Recommended: keep it OUTSIDE the data folder. If unset, a key is
                           derived from the session signing key (AUTH_SECRET_KEY / key file).
AUTH_MFA_ISSUER            name shown in the authenticator app (default "KLH Knowledge Platform")
AUTH_MFA_CHALLENGE_SECONDS how long the step between password and code stays valid (default 300)
AUTH_MFA_MAX_ATTEMPTS      code attempts allowed per challenge (default 5)
AUTH_MFA_MAX_FAILURES      wrong codes per account (and 4x per address) per login window
                           before a lockout (default 5)
AUTH_MFA_WINDOW_STEPS      30-second steps accepted either side of "now" for clock drift (default 1)
AUTH_MFA_RECOVERY_CODES    one-time recovery codes created at enrolment (default 10)
"""

import os
import secrets
from pathlib import Path

COOKIE_NAME = "kp_session"
CSRF_HEADER = "X-CSRF-Token"
ALGORITHM = "HS256"
ISSUER = "knowledge-platform"
MIN_SECRET_LENGTH = 32

DEFAULT_SECRET_FILE = Path(__file__).resolve().parent.parent / "data" / "auth_secret.key"


def _int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except ValueError:
        return default


def session_minutes() -> int:
    return _int("AUTH_SESSION_MINUTES", 480)


def cookie_secure() -> bool:
    return os.environ.get("AUTH_COOKIE_SECURE", "0") == "1"


def cookie_samesite() -> str:
    value = os.environ.get("AUTH_COOKIE_SAMESITE", "lax").lower()
    return value if value in {"lax", "strict", "none"} else "lax"


def allowed_email_domains() -> list[str]:
    raw = os.environ.get("AUTH_ALLOWED_EMAIL_DOMAINS", "")
    return [item.strip().lower().lstrip("@") for item in raw.split(",") if item.strip()]


def argon2_params() -> dict:
    return {
        "time_cost": _int("AUTH_ARGON2_TIME_COST", 3),
        "memory_cost": _int("AUTH_ARGON2_MEMORY_KIB", 65536, minimum=8),
        "parallelism": _int("AUTH_ARGON2_PARALLELISM", 4),
    }


def login_max_failures() -> int:
    return _int("AUTH_LOGIN_MAX_FAILURES", 5)


def login_window_seconds() -> int:
    return _int("AUTH_LOGIN_WINDOW_SECONDS", 900)


def _bounded(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        return min(maximum, max(minimum, int(os.environ.get(name, default))))
    except ValueError:
        return default


def mfa_issuer() -> str:
    return os.environ.get("AUTH_MFA_ISSUER", "").strip()[:60] or "KLH Knowledge Platform"


def mfa_challenge_seconds() -> int:
    return _bounded("AUTH_MFA_CHALLENGE_SECONDS", 300, 30, 1800)


def mfa_max_attempts() -> int:
    return _bounded("AUTH_MFA_MAX_ATTEMPTS", 5, 1, 20)


def mfa_max_failures() -> int:
    return _bounded("AUTH_MFA_MAX_FAILURES", 5, 1, 50)


def mfa_window_steps() -> int:
    return _bounded("AUTH_MFA_WINDOW_STEPS", 1, 0, 2)


def mfa_recovery_code_count() -> int:
    return _bounded("AUTH_MFA_RECOVERY_CODES", 10, 5, 20)


def mfa_encryption_material() -> bytes:
    """The secret the authenticator-secret and recovery-code keys are derived from."""
    configured = os.environ.get("AUTH_MFA_ENCRYPTION_KEY", "").strip()
    if configured:
        if len(configured) < MIN_SECRET_LENGTH:
            raise RuntimeError(f"AUTH_MFA_ENCRYPTION_KEY must be at least {MIN_SECRET_LENGTH} characters.")
        return configured.encode("utf-8")
    return get_secret_key()


def get_secret_key() -> bytes:
    """
    The signing key. Taken from AUTH_SECRET_KEY, otherwise generated once and
    stored in a private file. It is never logged and never sent to a client.
    """
    configured = os.environ.get("AUTH_SECRET_KEY", "").strip()
    if configured:
        if len(configured) < MIN_SECRET_LENGTH:
            raise RuntimeError(f"AUTH_SECRET_KEY must be at least {MIN_SECRET_LENGTH} characters.")
        return configured.encode("utf-8")

    path = Path(os.environ.get("AUTH_SECRET_FILE", str(DEFAULT_SECRET_FILE)))
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if len(value) >= MIN_SECRET_LENGTH:
            return value.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(64)
    path.write_text(value, encoding="utf-8")
    try:
        os.chmod(path, 0o600)  # ignored on Windows
    except OSError:
        pass
    return value.encode("utf-8")
