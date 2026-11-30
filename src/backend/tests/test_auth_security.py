"""Attacks against the authentication layer: forged identities, tokens, roles and CSRF."""

import base64
import json
from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

import main
from auth import config, repository, service, tokens
from auth_helpers import make_account, open_session

QUESTION = {"question": "What are the exam rules?", "purpose": "academic", "knowledge_scope": ["course_materials"]}


@pytest.fixture
def client(isolated_database):
    with TestClient(main.app) as test_client:
        yield test_client


def as_user(role="student", status="approved"):
    account = make_account(role, status=status)
    cookies, headers = open_session(account)
    return account, {**headers, "Cookie": f"{config.COOKIE_NAME}={cookies[config.COOKIE_NAME]}"}


# ----------------------------- no identity, no access -----------------------------

@pytest.mark.parametrize("method, url", [
    ("get", "/documents"), ("delete", "/documents/3f2b8c1e-5d4a-4e7b-9a61-0c2d8e4f7a10"),
    ("get", "/admin/users"), ("get", "/admin/index/status"), ("post", "/admin/index/rebuild"),
    ("get", "/admin/llm/status"), ("get", "/auth/me"),
])
def test_protected_endpoints_require_a_session(client, method, url):
    response = getattr(client, method)(url)
    assert response.status_code == 401
    assert response.json()["error_code"] == "not_authenticated"


def test_query_and_upload_require_a_session(client):
    assert client.post("/query", json=QUESTION).status_code == 401
    upload = client.post("/documents/upload", data={"knowledge_scope": "course_materials"},
                         files={"file": ("a.txt", b"hello world", "text/plain")})
    assert upload.status_code == 401


def test_health_stays_public(client):
    assert client.get("/health").status_code == 200


# ----------------------------- the client cannot choose who it is -----------------------------

def test_user_id_in_the_body_is_ignored(client):
    student, headers = as_user("student")
    # Claims to be admin001, asks for a scope only admins have. The session decides: still a student.
    body = {**QUESTION, "user_id": "admin001", "knowledge_scope": ["administrative_documents"]}
    response = client.post("/query", json=body, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "refused"
    assert "role 'student'" in response.json()["refusal_reason"]


def test_user_id_in_the_query_string_and_form_is_ignored_by_documents(client):
    _, headers = as_user("student")
    assert client.get("/documents", params={"user_id": "admin001"}, headers=headers).status_code == 403
    upload = client.post("/documents/upload", data={"user_id": "admin001", "knowledge_scope": "course_materials"},
                         files={"file": ("a.txt", b"hello world", "text/plain")}, headers=headers)
    assert upload.status_code == 403


def test_the_old_development_names_are_not_accounts(client):
    for name in ("admin001", "student001"):
        assert client.get("/documents", params={"user_id": name}).status_code == 401


# ----------------------------- role escalation -----------------------------

@pytest.mark.parametrize("role", ["student", "researcher"])
def test_non_admins_cannot_use_admin_endpoints(client, role):
    victim = make_account("student", status="pending")
    _, headers = as_user(role)
    assert client.get("/admin/users", headers=headers).status_code == 403
    assert client.post(f"/admin/users/{victim.user_id}/approve", headers=headers).status_code == 403
    assert client.post("/admin/index/rebuild", headers=headers).status_code == 403
    assert client.get("/admin/llm/status", headers=headers).status_code == 403
    assert client.get("/documents", headers=headers).status_code == 403
    assert repository.get_user(victim.user_id).status == "pending"


def test_a_user_cannot_approve_their_own_account(client):
    pending = make_account("student", status="pending")
    cookies, headers = open_session(pending)  # would only be possible with a stolen session
    own = {**headers, "Cookie": f"{config.COOKIE_NAME}={cookies[config.COOKIE_NAME]}"}
    assert client.post(f"/admin/users/{pending.user_id}/approve", headers=own).status_code == 403
    assert repository.get_user(pending.user_id).status == "pending"


@pytest.mark.parametrize("method, url, body", [
    ("patch", "/auth/me", {"role": "admin"}), ("put", "/auth/me", {"role": "admin"}),
    ("patch", "/admin/users/x", {"role": "admin"}),
])
def test_there_is_no_endpoint_that_changes_a_role(client, method, url, body):
    _, headers = as_user("student")
    assert getattr(client, method)(url, json=body, headers=headers).status_code in (404, 405)


def test_role_comes_from_the_database_not_the_token(client):
    import database
    account, headers = as_user("student")
    body = {"question": "research methods please", "purpose": "research", "knowledge_scope": ["research_documents"]}
    assert client.post("/query", json=body, headers=headers).json()["status"] == "refused"  # students cannot

    with database.get_connection() as connection:
        connection.execute("UPDATE users SET role = 'researcher' WHERE user_id = ?", (account.user_id,))
    # same token, new database role: the next request uses the database value
    assert client.post("/query", json=body, headers=headers).json()["status"] != "refused"


# ----------------------------- tokens -----------------------------

def test_forged_token_signed_with_another_key_is_rejected(client):
    account, _ = as_user("student")
    now = tokens.utcnow()
    forged = jwt.encode({"iss": config.ISSUER, "sub": account.user_id, "sid": "x", "iat": int(now.timestamp()),
                         "exp": int((now + timedelta(hours=1)).timestamp())}, "attacker-key-attacker-key-attacker", algorithm="HS256")
    assert client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}={forged}"}).status_code == 401


def test_alg_none_token_is_rejected(client):
    account, _ = as_user("admin")
    def b64(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()
    now = int(tokens.utcnow().timestamp())
    unsigned = f'{b64({"alg": "none", "typ": "JWT"})}.{b64({"iss": config.ISSUER, "sub": account.user_id, "sid": "x", "iat": now, "exp": now + 3600})}.'
    assert client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}={unsigned}"}).status_code == 401


def test_expired_token_is_rejected(client):
    account = make_account("student")
    now = tokens.utcnow()
    session = service.start_session(account)
    expired = tokens.issue_token(user_id=account.user_id, session_id=session.session_id,
                                 issued_at=now - timedelta(hours=2), expires_at=now - timedelta(hours=1))
    assert client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}={expired}"}).status_code == 401


def test_session_expired_on_the_server_is_rejected_even_with_a_valid_token(client):
    import database
    account = make_account("student")
    session = service.start_session(account)
    with database.get_connection() as connection:
        connection.execute("UPDATE sessions SET expires_at = ? WHERE session_id = ?",
                           ((tokens.utcnow() - timedelta(minutes=1)).isoformat(), session.session_id))
    assert client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}={session.token}"}).status_code == 401


def test_token_for_a_deleted_user_is_rejected(client):
    import database
    account, headers = as_user("student")
    with database.get_connection() as connection:
        connection.execute("DELETE FROM users WHERE user_id = ?", (account.user_id,))
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_garbage_cookie_is_rejected(client):
    for value in ("", "abc", "a.b.c", "Bearer x"):
        assert client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}={value}"}).status_code == 401


def test_session_lifetime_is_configurable(client, monkeypatch):
    monkeypatch.setenv("AUTH_SESSION_MINUTES", "5")
    session = service.start_session(make_account("student"))
    claims = tokens.decode_token(session.token)
    assert claims["exp"] - claims["iat"] == 300


def test_secret_key_must_be_long_enough(monkeypatch):
    monkeypatch.setenv("AUTH_SECRET_KEY", "too-short")
    with pytest.raises(RuntimeError):
        config.get_secret_key()


def test_generated_secret_is_saved_privately_and_reused(monkeypatch, tmp_path):
    monkeypatch.delenv("AUTH_SECRET_KEY")
    monkeypatch.setenv("AUTH_SECRET_FILE", str(tmp_path / "secret.key"))
    first = config.get_secret_key()
    assert len(first) >= config.MIN_SECRET_LENGTH
    assert config.get_secret_key() == first


# ----------------------------- CSRF -----------------------------

@pytest.mark.parametrize("method, url, kwargs", [
    ("post", "/query", {"json": QUESTION}),
    ("post", "/auth/logout", {}),
    ("delete", "/documents/3f2b8c1e-5d4a-4e7b-9a61-0c2d8e4f7a10", {}),
    ("post", "/admin/index/rebuild", {}),
])
def test_unsafe_requests_without_a_csrf_token_are_refused(client, method, url, kwargs):
    _, headers = as_user("admin")
    cookie_only = {"Cookie": headers["Cookie"]}
    response = getattr(client, method)(url, headers=cookie_only, **kwargs)
    assert response.status_code == 403
    assert response.json()["error_code"] == "csrf_failed"


def test_a_csrf_token_from_another_session_is_refused(client):
    _, mine = as_user("student")
    _, other = as_user("student")
    response = client.post("/query", json=QUESTION, headers={"Cookie": mine["Cookie"], config.CSRF_HEADER: other[config.CSRF_HEADER]})
    assert response.status_code == 403


def test_get_requests_do_not_need_a_csrf_token(client):
    _, headers = as_user("admin")
    assert client.get("/documents", headers={"Cookie": headers["Cookie"]}).status_code == 200


# ----------------------------- errors do not leak -----------------------------

def test_auth_errors_never_include_internals(client):
    response = client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}=not-a-token"})
    text = response.text.lower()
    assert "traceback" not in text and "jwt" not in text and "secret" not in text
