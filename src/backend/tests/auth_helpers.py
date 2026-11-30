"""
Test helpers for authentication.

make_account()  inserts an account directly in the temporary database (fast, no hashing)
open_session()  starts a real session for it (a real signed JWT cookie + CSRF token)
LegacyClient    a TestClient that signs requests with a real session

LegacyClient exists because the Phase 1-3 tests were written when the request
carried a "user_id". They still say who is calling with the old development
names: student001, researcher001, admin001. LegacyClient removes that field from
the request, signs in as a real approved account of that role, and sends the
real session cookie and CSRF header. Any other user_id (for example "hacker")
sends NO credentials, so the server answers 401. The server itself ignores
user_id completely; see test_auth_security.py for tests that prove that.
"""

from uuid import uuid4

from fastapi.testclient import TestClient

import database
from auth import config, repository, service, tokens
from auth.passwords import hash_password

PERSONAS = {"student001": "student", "researcher001": "researcher", "admin001": "admin"}
_LOW_COST_HASH: str | None = None


def _hash() -> str:
    global _LOW_COST_HASH
    if _LOW_COST_HASH is None:
        _LOW_COST_HASH = hash_password("Correct-Horse-9")
    return _LOW_COST_HASH


def make_account(role="student", status="approved", email=None, full_name="Test Person", password_hash=None):
    database.init_db()
    user_id = str(uuid4())
    repository.insert_user(
        user_id=user_id, email=email or f"{user_id[:8]}@klh.edu.in", full_name=full_name,
        password_hash=password_hash or _hash(), role=role, status=status,
        now=tokens.utcnow().isoformat(), decided_by="test" if status != "pending" else None,
    )
    return repository.get_user(user_id)


def open_session(user):
    """Returns (cookies, headers) for a real session of `user`."""
    # An administrator session can only exist with proof of two-step verification (see
    # service.start_session). Tests that are about something else get a session that is marked as
    # verified; test_mfa.py exercises the REAL sign-in and the bypass attempts.
    session = service.start_session(user, mfa_method="test-fixture" if user.role == "admin" else None)
    return {config.COOKIE_NAME: session.token}, {config.CSRF_HEADER: session.csrf_token}


class LegacyClient(TestClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._personas: dict[tuple, tuple] = {}

    def _credentials(self, user_id):
        role = PERSONAS.get(user_id)
        if role is None:
            return None
        key = (str(database.get_db_path()), user_id)
        if key not in self._personas:
            email = f"{user_id}@klh.edu.in"
            account = repository.get_user_by_email(email) or make_account(role, email=email)
            self._personas[key] = open_session(account)
        return self._personas[key]

    def request(self, method, url, **kwargs):
        who = None
        for field in ("json", "data", "params"):
            payload = kwargs.get(field)
            if isinstance(payload, dict) and "user_id" in payload:
                payload = dict(payload)
                who = payload.pop("user_id")
                kwargs[field] = payload
        if who is not None:
            credentials = self._credentials(who)
            if credentials is not None:
                cookies, headers = credentials
                cookie_header = "; ".join(f"{name}={value}" for name, value in cookies.items())
                kwargs["headers"] = {**(kwargs.get("headers") or {}), **headers, "Cookie": cookie_header}
        return super().request(method, url, **kwargs)
