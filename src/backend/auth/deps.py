"""
FastAPI dependencies that turn a request into a VERIFIED identity.

Nothing about identity ever comes from the request body, query string or
form fields. The only source is the signed session cookie. On every request
this module checks, in order:

  1. the cookie exists and its JWT signature, issuer and expiry are valid
  2. the session row exists, is not revoked and has not expired
  3. the user still exists and is currently "approved"  (so a suspension or
     rejection takes effect on the very next request)
  4. an administrator's session must have completed two-step verification (MFA)
  5. for POST/PUT/PATCH/DELETE: the X-CSRF-Token header matches this session

The role used for authorization is read from the database, never from the token.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import Depends, Request

from auth import config, repository, tokens
from auth.errors import AuthError
from auth.service import STATUS_ERRORS

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    role: str
    full_name: str
    email: str
    session_id: str
    trace_id: UUID


def not_authenticated(reason: str = "Sign in to continue.") -> AuthError:
    return AuthError(401, "not_authenticated", reason)


def _load_user(request: Request) -> AuthUser:
    trace_id = uuid4()
    token = request.cookies.get(config.COOKIE_NAME)
    if not token:
        raise not_authenticated()

    claims = tokens.decode_token(token)
    if claims is None:
        raise not_authenticated("Your session is invalid or has expired. Sign in again.")

    session = repository.get_session(claims["sid"])
    now = datetime.now(timezone.utc)
    if (
        session is None
        or session["revoked_at"] is not None
        or session["user_id"] != claims["sub"]
        or datetime.fromisoformat(session["expires_at"]) <= now
    ):
        raise not_authenticated("Your session has ended. Sign in again.")

    user = repository.get_user(claims["sub"])
    if user is None:
        raise not_authenticated()
    if user.status != "approved":
        status, code, reason = STATUS_ERRORS[user.status]
        raise AuthError(status, code, reason)
    # Administrators need two-step verification. This is the single gate every endpoint passes
    # through, so a session made any other way (an older session, a forged row) is useless.
    if user.role == "admin" and session["mfa_verified_at"] is None:
        raise AuthError(401, "mfa_required", "Sign in again and complete two-step verification.")

    if request.method not in SAFE_METHODS and not tokens.csrf_matches(
        session["session_id"], request.headers.get(config.CSRF_HEADER)
    ):
        raise AuthError(403, "csrf_failed", "The request could not be verified. Reload the page and try again.")

    return AuthUser(
        user_id=user.user_id,
        role=user.role,  # from the database, not from the token
        full_name=user.full_name,
        email=user.email,
        session_id=session["session_id"],
        trace_id=trace_id,
    )


def current_user(request: Request) -> AuthUser:
    """Any signed-in, approved account."""
    return _load_user(request)


def require_admin(user: AuthUser = Depends(current_user)) -> AuthUser:
    """Administrators only. Checked on the server for every admin request."""
    if user.role != "admin":
        raise AuthError(403, "not_admin", f"Role '{user.role}' is not permitted to do this.")
    return user
