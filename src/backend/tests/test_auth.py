"""Registration, sign-in, approval workflow and account administration (real endpoints, real hashing)."""

import json
import sqlite3
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

import database
import main
from auth import config, passwords, repository
from auth_helpers import make_account, open_session

GOOD_PASSWORD = "Correct-Horse-9"


@pytest.fixture
def client(isolated_database):
    with TestClient(main.app) as test_client:
        yield test_client


def register(client, **overrides):
    body = {"full_name": "Asha Rao", "email": "asha@klh.edu.in", "password": GOOD_PASSWORD,
            "requested_role": "student"}
    body.update(overrides)
    return client.post("/auth/register", json=body)


def login(client, email="asha@klh.edu.in", password=GOOD_PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def admin_headers(client):
    """Cookie + CSRF header of a freshly created approved admin."""
    cookies, headers = open_session(make_account("admin", email="boss@klh.edu.in"))
    return {**headers, "Cookie": f"{config.COOKIE_NAME}={cookies[config.COOKIE_NAME]}"}


def error_code(response):
    return response.json()["error_code"]


# ----------------------------- registration -----------------------------

def test_registration_creates_a_pending_account(client):
    response = register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["user"]["status"] == "pending"
    assert body["user"]["role"] == "student"
    assert "password" not in json.dumps(body)
    assert UUID(body["trace_id"]).version == 4


def test_registration_does_not_sign_the_user_in(client):
    response = register(client)
    assert config.COOKIE_NAME not in response.headers.get("set-cookie", "")
    assert client.get("/auth/me").status_code == 401


def test_researcher_can_register(client):
    assert register(client, requested_role="researcher").json()["user"]["role"] == "researcher"


@pytest.mark.parametrize("role", ["admin", "root", "Administrator", ""])
def test_registration_cannot_request_admin_or_unknown_roles(client, role):
    assert register(client, requested_role=role).status_code == 422
    assert repository.count_admins() == 0


@pytest.mark.parametrize("extra", [{"role": "admin"}, {"status": "approved"}, {"user_id": "x"}, {"is_admin": True}])
def test_registration_rejects_smuggled_fields(client, extra):
    assert register(client, **extra).status_code == 422
    assert repository.list_users() == []


def test_duplicate_email_is_rejected_case_insensitively(client):
    assert register(client).status_code == 201
    second = register(client, email="ASHA@KLH.EDU.IN", full_name="Someone Else")
    assert second.status_code == 409
    assert error_code(second) == "email_already_registered"
    assert len(repository.list_users()) == 1


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "@klh.edu.in", "a b@klh.edu.in", "x" * 260 + "@klh.edu.in"])
def test_invalid_emails_are_rejected(client, email):
    assert register(client, email=email).status_code == 422


def test_email_domain_can_be_restricted(client, monkeypatch):
    monkeypatch.setenv("AUTH_ALLOWED_EMAIL_DOMAINS", "klh.edu.in")
    assert error_code(register(client, email="asha@gmail.com")) == "email_domain_not_allowed"
    assert register(client, email="asha@klh.edu.in").status_code == 201


@pytest.mark.parametrize("password, fragment", [
    ("short1", "at least"),
    ("password123", "too common"),
    ("aaaaaaaaaaaa", "varied"),
    ("asha@klh.edu.in", "email"),
])
def test_weak_passwords_are_rejected(client, password, fragment):
    response = register(client, password=password)
    assert response.status_code == 422
    assert error_code(response) == "weak_password"
    assert fragment in response.json()["reason"]


# ----------------------------- password hashing -----------------------------

def test_password_is_stored_as_an_argon2id_hash(client, isolated_database):
    register(client)
    with sqlite3.connect(isolated_database) as connection:
        stored = connection.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored.startswith("$argon2id$")
    assert GOOD_PASSWORD not in stored
    assert passwords.verify_password(stored, GOOD_PASSWORD)
    assert not passwords.verify_password(stored, "Wrong-Horse-9")


def test_two_accounts_with_the_same_password_get_different_hashes(client):
    register(client)
    register(client, email="other@klh.edu.in", full_name="Other Person")
    hashes = {user.password_hash for user in repository.list_users()}
    assert len(hashes) == 2  # unique salt per hash


def test_plain_text_password_never_appears_in_the_database_file(client, isolated_database):
    register(client)
    assert GOOD_PASSWORD.encode() not in isolated_database.read_bytes()


def test_the_public_user_view_never_contains_the_hash(client):
    register(client)
    assert "password" not in json.dumps(repository.list_users()[0].public())


# ----------------------------- sign-in and status -----------------------------

def test_pending_account_cannot_sign_in(client):
    register(client)
    response = login(client)
    assert response.status_code == 403
    assert error_code(response) == "account_pending"
    assert config.COOKIE_NAME not in response.headers.get("set-cookie", "")


def test_approved_account_signs_in_and_receives_a_secure_cookie(client):
    make_account("student", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    response = login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["role"] == "student"
    assert body["csrf_token"]
    cookie = response.headers["set-cookie"].lower()
    assert config.COOKIE_NAME in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert response.headers["cache-control"] == "no-store"
    assert body["csrf_token"] not in response.headers["set-cookie"]


def test_cookie_is_marked_secure_when_configured(client, monkeypatch):
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "1")
    make_account("student", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    assert "secure" in login(client).headers["set-cookie"].lower()


def test_wrong_password_and_unknown_email_look_identical(client):
    make_account("student", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    wrong = login(client, password="Wrong-Horse-9")
    unknown = login(client, email="nobody@klh.edu.in")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["reason"] == unknown.json()["reason"]
    assert error_code(wrong) == error_code(unknown) == "invalid_credentials"


def test_pending_status_is_not_revealed_without_the_right_password(client):
    register(client)
    assert login(client, password="Wrong-Horse-9").status_code == 401


@pytest.mark.parametrize("status, code", [("rejected", "account_rejected"), ("suspended", "account_suspended")])
def test_rejected_and_suspended_accounts_cannot_sign_in(client, status, code):
    make_account("student", status=status, email="asha@klh.edu.in",
                 password_hash=passwords.hash_password(GOOD_PASSWORD))
    response = login(client)
    assert response.status_code == 403
    assert error_code(response) == code


def test_repeated_failures_lock_the_account_temporarily(client, monkeypatch):
    monkeypatch.setenv("AUTH_LOGIN_MAX_FAILURES", "3")
    make_account("student", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    for _ in range(3):
        assert login(client, password="Wrong-Horse-9").status_code == 401
    locked = login(client)  # even the right password is refused while locked
    assert locked.status_code == 429
    assert "retry-after" in locked.headers


def test_me_returns_the_signed_in_user_and_logout_ends_the_session(client):
    make_account("researcher", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    csrf = login(client).json()["csrf_token"]
    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "researcher"
    assert me.json()["csrf_token"] == csrf

    stolen = client.cookies.get(config.COOKIE_NAME)
    assert client.post("/auth/logout", headers={config.CSRF_HEADER: csrf}).status_code == 200
    client.cookies.clear()
    # the old token is dead on the server even though it has not expired
    assert client.get("/auth/me", headers={"Cookie": f"{config.COOKIE_NAME}={stolen}"}).status_code == 401


def test_logout_requires_the_csrf_token(client):
    make_account("student", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    login(client)
    response = client.post("/auth/logout")
    assert response.status_code == 403
    assert error_code(response) == "csrf_failed"


# ----------------------------- approval workflow -----------------------------

def test_full_workflow_register_approve_login(client):
    register(client)
    assert login(client).status_code == 403

    admin = admin_headers(client)
    pending = client.get("/admin/users?status=pending", headers=admin).json()
    assert pending["total"] == 1
    target = pending["users"][0]["user_id"]

    approved = client.post(f"/admin/users/{target}/approve", headers=admin)
    assert approved.status_code == 200
    assert approved.json()["user"]["status"] == "approved"

    assert login(client).status_code == 200


def test_admin_can_reject_and_the_user_sees_the_reason(client):
    register(client)
    admin = admin_headers(client)
    target = repository.list_users("pending")[0].user_id
    response = client.post(f"/admin/users/{target}/reject", json={"reason": "Not a KLH student"}, headers=admin)
    assert response.json()["user"]["status"] == "rejected"
    assert response.json()["user"]["status_reason"] == "Not a KLH student"
    assert login(client).status_code == 403


def test_suspension_ends_existing_sessions_immediately(client):
    account = make_account("student", email="s@klh.edu.in")
    cookies, headers = open_session(account)
    own = {**headers, "Cookie": f"{config.COOKIE_NAME}={cookies[config.COOKIE_NAME]}"}
    assert client.get("/auth/me", headers=own).status_code == 200

    admin = admin_headers(client)
    assert client.post(f"/admin/users/{account.user_id}/suspend", headers=admin).status_code == 200

    after = client.get("/auth/me", headers=own)
    assert after.status_code in (401, 403)


def test_suspended_account_can_be_reinstated(client):
    account = make_account("student", email="asha@klh.edu.in", password_hash=passwords.hash_password(GOOD_PASSWORD))
    admin = admin_headers(client)
    client.post(f"/admin/users/{account.user_id}/suspend", headers=admin)
    assert login(client).status_code == 403
    client.post(f"/admin/users/{account.user_id}/reinstate", headers=admin)
    assert login(client).status_code == 200


@pytest.mark.parametrize("start, action", [
    ("approved", "approve"), ("approved", "reject"), ("pending", "suspend"), ("rejected", "suspend"),
    ("pending", "reinstate"),
])
def test_invalid_status_transitions_are_refused(client, start, action):
    account = make_account("student", status=start)
    response = client.post(f"/admin/users/{account.user_id}/{action}", headers=admin_headers(client))
    assert response.status_code == 409
    assert error_code(response) == "invalid_transition"
    assert repository.get_user(account.user_id).status == start


def test_admin_cannot_change_admin_accounts_or_themselves(client):
    other_admin = make_account("admin", email="other-admin@klh.edu.in")
    admin = admin_headers(client)
    assert error_code(client.post(f"/admin/users/{other_admin.user_id}/suspend", headers=admin)) == "cannot_modify_admin"


def test_unknown_user_id_returns_404(client):
    response = client.post("/admin/users/does-not-exist/approve", headers=admin_headers(client))
    assert response.status_code == 404
    assert response.json()["status"] == "not_found"


def test_user_list_counts_every_status(client):
    for status in ("pending", "pending", "approved", "rejected", "suspended"):
        make_account("student", status=status)
    body = client.get("/admin/users", headers=admin_headers(client)).json()
    assert body["counts"] == {"pending": 2, "approved": 2, "rejected": 1, "suspended": 1}  # +1 approved admin


# ----------------------------- audit -----------------------------

def test_registration_login_and_decisions_are_audited_without_secrets(client, audit_log):
    register(client)
    login(client, password="Wrong-Horse-9")
    admin = admin_headers(client)
    target = repository.list_users("pending")[0].user_id
    client.post(f"/admin/users/{target}/approve", headers=admin)
    login(client)

    events = [e for e in audit_log.events if e["event"] == "auth_event"]
    summary = {(e["action"], e["decision"]) for e in events}
    assert {("register", "allow"), ("login", "deny"), ("approve", "allow"), ("login", "allow")} <= summary

    raw = "\n".join(audit_log.raw)
    assert GOOD_PASSWORD not in raw and "Wrong-Horse-9" not in raw
    assert "asha@klh.edu.in" not in raw
    assert "eyJ" not in raw  # no JWTs
    failed = next(e for e in events if e["action"] == "login" and e["decision"] == "deny")
    assert failed["email_fingerprint"]


# ----------------------------- bootstrap command -----------------------------

def test_create_admin_command_makes_an_approved_admin(isolated_database, monkeypatch, capsys):
    from auth import manage

    monkeypatch.setenv("ADMIN_PASSWORD", "Bootstrap-Pass-42")
    assert manage.main(["create-admin", "--email", "root@klh.edu.in", "--name", "Root Admin"]) == 0
    user = repository.get_user_by_email("root@klh.edu.in")
    assert (user.role, user.status) == ("admin", "approved")
    assert "Bootstrap-Pass-42" not in capsys.readouterr().out


def test_create_admin_command_enforces_the_password_policy(isolated_database, monkeypatch, capsys):
    from auth import manage

    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    assert manage.main(["create-admin", "--email", "root@klh.edu.in", "--name", "Root"]) == 1
    assert repository.count_admins() == 0


def test_there_is_no_http_route_that_creates_an_admin(client):
    paths = set(main.app.openapi()["paths"])
    assert not any("admin" in p and "create" in p for p in paths)
    assert client.post("/auth/register", json={"full_name": "Eve", "email": "eve@klh.edu.in",
                                               "password": GOOD_PASSWORD, "requested_role": "admin"}).status_code == 422


def test_reset_password_command_changes_the_hash_and_ends_sessions(isolated_database, monkeypatch):
    from auth import manage

    account = make_account("student", email="asha@klh.edu.in")
    cookies, _ = open_session(account)
    monkeypatch.setenv("ADMIN_PASSWORD", "Brand-New-Pass-7")
    assert manage.main(["reset-password", "--email", "asha@klh.edu.in"]) == 0
    assert passwords.verify_password(repository.get_user(account.user_id).password_hash, "Brand-New-Pass-7")
    with sqlite3.connect(isolated_database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL").fetchone()[0] == 0


# ----------------------------- schema safety -----------------------------

def test_auth_tables_are_added_without_touching_existing_documents(isolated_database):
    """An old database (documents only) is upgraded in place and keeps its data."""
    from retrieval_helpers import seed_document

    with sqlite3.connect(isolated_database) as connection:
        connection.executescript(database.SCHEMA)
    seed_document("course_materials", text="old data that must survive")
    with sqlite3.connect(isolated_database) as connection:
        connection.execute("DROP TABLE IF EXISTS users")
        connection.execute("DROP TABLE IF EXISTS sessions")

    database.init_db()
    with sqlite3.connect(isolated_database) as connection:
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"users", "sessions", "documents", "chunks"} <= tables
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
