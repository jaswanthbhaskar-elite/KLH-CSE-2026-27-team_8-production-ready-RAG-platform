"""Signed session tokens (JWT, HS256) and CSRF tokens."""

import hashlib
import hmac
from datetime import datetime, timezone

import jwt

from auth import config


def issue_token(*, user_id: str, session_id: str, issued_at: datetime, expires_at: datetime) -> str:
    claims = {
        "iss": config.ISSUER,
        "sub": user_id,
        "sid": session_id,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(claims, config.get_secret_key(), algorithm=config.ALGORITHM)


def decode_token(token: str) -> dict | None:
    """Return the claims, or None if the token is forged, malformed or expired."""
    try:
        claims = jwt.decode(
            token,
            config.get_secret_key(),
            algorithms=[config.ALGORITHM],  # never trust the algorithm named in the token
            issuer=config.ISSUER,
            options={"require": ["exp", "iat", "sub", "sid", "iss"]},
        )
    except jwt.PyJWTError:
        return None
    if not isinstance(claims.get("sub"), str) or not isinstance(claims.get("sid"), str):
        return None
    return claims


def csrf_token_for(session_id: str) -> str:
    """A CSRF token that is bound to one session and cannot be guessed without the key."""
    return hmac.new(config.get_secret_key(), f"csrf:{session_id}".encode(), hashlib.sha256).hexdigest()


def csrf_matches(session_id: str, supplied: str | None) -> bool:
    if not supplied:
        return False
    return hmac.compare_digest(csrf_token_for(session_id), supplied)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
