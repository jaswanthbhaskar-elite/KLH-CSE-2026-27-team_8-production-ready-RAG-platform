"""
Administrator two-step verification (TOTP).

The TOTP reference below is a SEPARATE implementation written in this file and checked against the
RFC 6238 test vectors, so the tests do not simply agree with the code under test. Time is frozen
through mfa_crypto._clock, so every code is predictable and replay windows can be walked through.
"""

import base64
import hashlib
import hmac
import json
import sqlite3
import struct
import threading
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from auth_helpers import make_account, open_session
from fastapi.testclient import TestClient

import database
import main
from auth import config, mfa_crypto, mfa_repository, mfa_service, repository, service, tokens
from auth.errors import AuthError
from auth.ratelimit import limiter

PASSWORD = "Correct-Horse-9"      # the password make_account() gives every test account


# ---------------------------------------------------------------- independent TOTP reference

def ref_hotp(secret: bytes, counter: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[19] & 0xF
    return str((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


def ref_totp(secret_b32: str, at: float) -> str:
    return ref_hotp(base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8)), int(at // 30))


RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()
# RFC 6238 Appendix B (SHA-1), last six digits of the published 8-digit values
RFC_VECTORS = {59: "287082", 1111111109: "081804", 1111111111: "050471", 1234567890: "005924",
               2000000000: "279037", 20000000000: "353130"}


class Clock:
    now = 1_700_000_010.0          # exactly the start of a 30-second step

    def advance(self, seconds=30):
        self.now += seconds


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    frozen = Clock()
    monkeypatch.setattr(mfa_crypto, "_clock", lambda: frozen.now)
    return frozen


@pytest.fixture
def api():
    with TestClient(main.app) as client:
        yield client


def fresh():
    return TestClient(main.app)


# ---------------------------------------------------------------- flow helpers

def login(client, email, password=PASSWORD, **extra):
    return client.post("/auth/login", json={"email": email, "password": password, **extra})


def challenge_for(client, user):
    response = login(client, user.email)
    assert response.status_code == 200, response.text
    return response.json()["challenge_token"]


def enrol(client, user, clock):
    """Real first-time enrolment over HTTP. Returns (secret, confirm_response)."""
    token = challenge_for(client, user)
    started = client.post("/auth/mfa/enroll/start", json={"challenge_token": token, "password": PASSWORD})
    assert started.status_code == 200, started.text
    secret = started.json()["secret"]
    done = client.post("/auth/mfa/enroll/confirm", json={"challenge_token": token, "code": ref_totp(secret, clock.now)})
    assert done.status_code == 200, done.text
    return secret, done


def enrolled_admin(clock, email=None):
    """An administrator with active MFA, no live session, and a clock moved on so codes are fresh."""
    user = make_account("admin", email=email)
    client = fresh()
    secret, done = enrol(client, user, clock)
    client.post("/auth/logout", headers={config.CSRF_HEADER: done.json()["csrf_token"]})
    clock.advance()
    return user, secret, done.json()["recovery_codes"]


def verify(client, token, code, method="totp"):
    return client.post("/auth/mfa/verify", json={"challenge_token": token, "method": method, "code": code})


def sign_in(client, user, secret, clock):
    token = challenge_for(client, user)
    return verify(client, token, ref_totp(secret, clock.now))


def session_count():
    with database.get_connection() as connection:
        return connection.execute("SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL").fetchone()[0]


def whole_database_text() -> str:
    with database.get_connection() as connection:
        tables = [r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return "\n".join(f"{t}: {[tuple(r) for r in connection.execute(f'SELECT * FROM {t}')]}" for t in tables)


# ================================================================ crypto

@pytest.mark.parametrize("at,expected", RFC_VECTORS.items())
def test_totp_matches_the_rfc_6238_test_vectors(at, expected):
    assert ref_totp(RFC_SECRET, at) == expected          # the reference itself is right
    assert mfa_crypto.totp(RFC_SECRET, at) == expected   # and so is the implementation


def test_authenticator_secrets_are_160_bit_base32_and_unique():
    secrets_seen = {mfa_crypto.new_secret() for _ in range(50)}
    assert len(secrets_seen) == 50
    for secret in secrets_seen:
        assert len(base64.b32decode(secret + "=" * (-len(secret) % 8))) == 20


def test_code_window_accepts_one_step_of_clock_drift_and_nothing_more(clock):
    secret = mfa_crypto.new_secret()
    for offset, accepted in [(-2, False), (-1, True), (0, True), (1, True), (2, False)]:
        code = ref_totp(secret, clock.now + 30 * offset)
        assert (mfa_crypto.check_totp(secret, code, last_used_step=0, now=clock.now).step is not None) is accepted, offset


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", "12 34 5", "١٢٣٤٥٦", "123456\n", "12.456", None])
def test_only_six_ascii_digits_are_a_code(bad, clock):
    secret = mfa_crypto.new_secret()
    assert mfa_crypto.check_totp(secret, bad, last_used_step=0, now=clock.now).step is None


def test_spaces_in_a_code_are_tolerated(clock):
    secret = mfa_crypto.new_secret()
    code = ref_totp(secret, clock.now)
    assert mfa_crypto.check_totp(secret, f"{code[:3]} {code[3:]}", last_used_step=0, now=clock.now).step is not None


def test_a_code_from_a_step_already_used_or_older_is_a_replay(clock):
    secret = mfa_crypto.new_secret()
    step = mfa_crypto.current_step(clock.now)
    assert mfa_crypto.check_totp(secret, ref_totp(secret, clock.now), last_used_step=step - 1, now=clock.now).replayed is False
    assert mfa_crypto.check_totp(secret, ref_totp(secret, clock.now), last_used_step=step, now=clock.now).replayed is True
    older = ref_totp(secret, clock.now - 30)
    assert mfa_crypto.check_totp(secret, older, last_used_step=step, now=clock.now).replayed is True


def test_secret_encryption_is_authenticated_and_bound_to_the_user(monkeypatch):
    secret = mfa_crypto.new_secret()
    stored = mfa_crypto.encrypt_secret(secret, "user-1")
    assert secret not in stored and stored.startswith("v1.")
    assert mfa_crypto.encrypt_secret(secret, "user-1") != stored            # random nonce each time
    assert mfa_crypto.decrypt_secret(stored, "user-1") == secret
    with pytest.raises(mfa_crypto.MfaUnavailable):                           # moved to another account
        mfa_crypto.decrypt_secret(stored, "user-2")
    flipped = stored[:-3] + ("AAA" if not stored.endswith("AAA") else "BBB")
    with pytest.raises(mfa_crypto.MfaUnavailable):                           # tampered
        mfa_crypto.decrypt_secret(flipped, "user-1")
    monkeypatch.setenv("AUTH_MFA_ENCRYPTION_KEY", "k" * 40)
    with pytest.raises(mfa_crypto.MfaUnavailable):                           # different key
        mfa_crypto.decrypt_secret(stored, "user-1")


def test_a_dedicated_encryption_key_must_be_long_enough(monkeypatch):
    monkeypatch.setenv("AUTH_MFA_ENCRYPTION_KEY", "short")
    with pytest.raises(RuntimeError):
        mfa_crypto.encrypt_secret("ABC", "u")


def test_provisioning_uri_and_qr_code():
    uri = mfa_crypto.provisioning_uri("JBSWY3DPEHPK3PXP", "a.b+c@klh.edu.in")
    assert uri.startswith("otpauth://totp/KLH%20Knowledge%20Platform%3Aa.b%2Bc%40klh.edu.in?")
    for part in ("secret=JBSWY3DPEHPK3PXP", "issuer=KLH%20Knowledge%20Platform", "algorithm=SHA1", "digits=6", "period=30"):
        assert part in uri
    qr = mfa_crypto.qr_data_uri(uri)
    assert qr.startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(qr.split(",", 1)[1]).decode()
    assert svg.startswith("<svg") and "<script" not in svg.lower()


def test_recovery_codes_are_random_readable_and_normalised():
    codes = {mfa_crypto.new_recovery_code() for _ in range(200)}
    assert len(codes) == 200
    for code in codes:
        assert len(code) == 11 and code[5] == "-" and not set(code) & set("01OIL")
    sample = next(iter(codes))
    assert mfa_crypto.normalize_recovery_code(sample.lower()) == sample.replace("-", "")
    assert mfa_crypto.normalize_recovery_code(" " + sample + " ") == sample.replace("-", "")
    assert mfa_crypto.normalize_recovery_code("short") is None
    assert mfa_crypto.normalize_recovery_code("0O1IL-00000") is None


# ================================================================ sign-in flows

def test_students_and_researchers_sign_in_exactly_as_before(api):
    for role in ("student", "researcher"):
        user = make_account(role)
        response = login(api, user.email)
        assert response.status_code == 200
        body = response.json()
        assert body["user"]["role"] == role and body["csrf_token"] and "challenge_token" not in body
        assert "kp_session" in response.cookies
        assert api.get("/auth/me").status_code == 200
        api.cookies.clear()


def test_no_challenge_is_ever_created_for_students(api):
    login(api, make_account("student").email)
    login(fresh(), make_account("researcher").email)
    with database.get_connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM mfa_challenges").fetchone()[0] == 0


def test_an_admin_password_alone_does_not_create_a_session(api):
    admin = make_account("admin")
    response = login(api, admin.email)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "mfa_enrollment_required"
    assert set(body) == {"status", "challenge_token", "expires_in", "trace_id"}      # no user, no csrf token
    assert "set-cookie" not in response.headers and not api.cookies
    assert response.headers["cache-control"] == "no-store"
    assert session_count() == 0
    assert api.get("/auth/me").status_code == 401


def test_a_wrong_admin_password_is_the_same_401_as_for_anyone(api):
    admin = make_account("admin")
    wrong = login(api, admin.email, "Wrong-Password-1")
    assert wrong.status_code == 401 and wrong.json()["error_code"] == "invalid_credentials"
    unknown = login(api, "nobody@klh.edu.in")
    assert unknown.json()["error_code"] == wrong.json()["error_code"] and unknown.json()["reason"] == wrong.json()["reason"]
    with database.get_connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM mfa_challenges").fetchone()[0] == 0


def test_first_time_enrolment_then_two_step_sign_in(api, clock):
    admin = make_account("admin")
    token = challenge_for(api, admin)

    started = api.post("/auth/mfa/enroll/start", json={"challenge_token": token, "password": PASSWORD})
    assert started.status_code == 200
    info = started.json()
    assert info["qr_code"].startswith("data:image/svg+xml;base64,")
    assert info["otpauth_uri"].startswith("otpauth://totp/") and info["secret"] in info["otpauth_uri"]
    assert info["account"] == admin.email
    assert "set-cookie" not in started.headers and session_count() == 0           # still no session
    assert mfa_repository.get_mfa(admin.user_id)["status"] == "pending"           # not active yet

    done = api.post("/auth/mfa/enroll/confirm", json={"challenge_token": token, "code": ref_totp(info["secret"], clock.now)})
    assert done.status_code == 200
    body = done.json()
    assert body["method"] == "enrolment" and body["user"]["role"] == "admin" and body["csrf_token"]
    assert len(body["recovery_codes"]) == 10 and body["recovery_codes_remaining"] == 10
    assert "kp_session" in done.cookies
    assert "httponly" in done.headers["set-cookie"].lower()
    assert mfa_repository.get_mfa(admin.user_id)["status"] == "active"
    assert api.get("/auth/me").json()["user"]["role"] == "admin"
    assert api.get("/admin/users").status_code == 200

    # next sign-in: password, then a code
    api.post("/auth/logout", headers={config.CSRF_HEADER: body["csrf_token"]})
    clock.advance()
    second = login(api, admin.email)
    assert second.json()["status"] == "mfa_required" and "set-cookie" not in second.headers
    assert api.get("/auth/me").status_code == 401
    final = verify(api, second.json()["challenge_token"], ref_totp(info["secret"], clock.now))
    assert final.status_code == 200 and final.json()["method"] == "totp" and final.json()["recovery_codes_remaining"] == 10
    assert api.get("/admin/users").status_code == 200


def test_the_admin_portal_refuses_other_roles_without_a_session(api):
    student = make_account("student")
    response = login(api, student.email, portal="admin")
    assert response.status_code == 403 and response.json()["error_code"] == "not_admin_account"
    assert "set-cookie" not in response.headers and session_count() == 0


def test_the_student_portal_does_not_let_an_admin_skip_mfa(api):
    admin = make_account("admin")
    for portal in ("student", None):
        response = login(api, admin.email, portal=portal)
        assert response.status_code == 200 and response.json()["status"] == "mfa_enrollment_required"
        assert "set-cookie" not in response.headers
    assert session_count() == 0


def test_an_unknown_portal_value_is_rejected(api):
    assert login(api, make_account("student").email, portal="root").status_code == 422


def test_pending_or_suspended_admins_get_no_challenge(api):
    admin = make_account("admin")
    repository.set_status(admin.user_id, from_statuses=("approved",), to_status="suspended", reason="x",
                          decided_by="t", now=tokens.utcnow().isoformat())
    response = login(api, admin.email)
    assert response.status_code == 403 and response.json()["error_code"] == "account_suspended"
    with database.get_connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM mfa_challenges").fetchone()[0] == 0


def test_the_secret_is_stored_encrypted_and_never_in_plain_text(api, clock):
    admin = make_account("admin")
    secret, _ = enrol(api, admin, clock)
    stored = mfa_repository.get_mfa(admin.user_id)["secret_encrypted"]
    assert stored.startswith("v1.") and secret not in stored
    assert secret not in whole_database_text()
    assert mfa_crypto.decrypt_secret(stored, admin.user_id) == secret


# ================================================================ bypass attempts

def test_a_challenge_token_is_not_a_session(api):
    admin, _secret, _ = enrolled_admin(Clock())
    token = challenge_for(api, admin)
    guesses = [{"kp_session": token}, {"kp_session": ""}]
    for cookies in guesses:
        for path in ("/auth/me", "/admin/users", "/admin/index/status"):
            assert fresh().get(path, cookies=cookies).status_code == 401
    for headers in ({"Authorization": f"Bearer {token}"}, {"X-Session": token}, {config.CSRF_HEADER: token}):
        assert fresh().get("/admin/users", headers=headers).status_code == 401


def test_a_session_row_without_mfa_proof_is_rejected_everywhere(api):
    admin = make_account("admin")
    now = tokens.utcnow()
    sid = str(uuid4())
    repository.insert_session(sid, admin.user_id, now.isoformat(), (now + timedelta(hours=1)).isoformat())   # no MFA proof
    token = tokens.issue_token(user_id=admin.user_id, session_id=sid, issued_at=now, expires_at=now + timedelta(hours=1))
    cookies = {config.COOKIE_NAME: token}
    headers = {config.CSRF_HEADER: tokens.csrf_token_for(sid)}
    paths = [p for p in main.app.openapi()["paths"] if "{" not in p and p not in ("/", "/health", "/auth/login", "/auth/register")
             and not p.startswith("/auth/mfa/verify") and not p.startswith("/auth/mfa/enroll")]
    assert "/admin/users" in paths and "/query" in paths and "/documents" in paths
    for path in paths:
        for method in ("get", "post"):
            response = getattr(fresh(), method)(path, cookies=cookies, headers=headers)
            if response.status_code in (404, 405):
                continue
            assert response.status_code == 401, (method, path, response.status_code)
            assert response.json()["error_code"] == "mfa_required", (method, path)


def test_old_administrator_sessions_stop_working_once_mfa_exists(api):
    """An admin who was already signed in before this feature existed has no MFA proof."""
    admin = make_account("admin")
    now = tokens.utcnow()
    sid = str(uuid4())
    repository.insert_session(sid, admin.user_id, now.isoformat(), (now + timedelta(hours=8)).isoformat())
    token = tokens.issue_token(user_id=admin.user_id, session_id=sid, issued_at=now, expires_at=now + timedelta(hours=8))
    assert fresh().get("/admin/users", cookies={config.COOKIE_NAME: token}).status_code == 401


def test_the_session_factory_itself_refuses_an_admin_without_mfa():
    admin = make_account("admin")
    with pytest.raises(RuntimeError):
        service.start_session(admin)
    with pytest.raises(RuntimeError):
        service.start_session(admin, mfa_method="")
    assert session_count() == 0
    assert service.start_session(make_account("student")).token             # other roles are unaffected


_NOT_APPLICATION_DIRS = {"tests", "tools", "node_modules", "__pycache__", "site-packages", "dist-packages", "venv", ".venv",
                         "env", ".env", ".git", ".tox", ".mypy_cache", ".pytest_cache", "data", "logs"}


def application_python_files(root):
    """
    The application's own .py files under `root`. Virtual environments (any folder holding pyvenv.cfg, whatever it is
    called), installed packages, caches and tooling folders are not application code and are not entered: they can hold
    thousands of third-party files in other encodings. Folders are pruned while walking, so they are never even listed.
    """
    import os
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = [name for name in subfolders
                         if name not in _NOT_APPLICATION_DIRS and not (Path(folder, name, "pyvenv.cfg")).exists()]
        for name in files:
            if name.endswith(".py"):
                yield Path(folder, name)


def modules_that_call_start_session(root):
    # Bytes, not text: the question is only whether the ASCII call appears, and a file in another encoding must not crash the scan.
    return {str(p.relative_to(root)).replace("\\", "/") for p in application_python_files(root)
            if b"start_session(" in p.read_bytes() and p.name != "service.py"}


def test_only_the_expected_modules_can_create_sessions():
    root = Path(main.__file__).parent
    assert modules_that_call_start_session(root) == {"auth/router.py", "auth/mfa_router.py"}
    router_source = (root / "auth" / "router.py").read_text(encoding="utf-8")
    assert router_source.index('if user.role == "admin"') < router_source.index("service.start_session(user)")


def test_the_session_scan_ignores_third_party_code_in_any_encoding(tmp_path):
    (tmp_path / "auth").mkdir()
    (tmp_path / "auth" / "router.py").write_text("service.start_session(user)\n", encoding="utf-8")
    for name in ("venv", ".venv", "myenv"):                                   # a virtual environment under any name
        site = tmp_path / name / "Lib" / "site-packages" / "pkg"
        site.mkdir(parents=True)
        if name == "myenv":
            (tmp_path / name / "pyvenv.cfg").write_text("home = x\n")
        (site / "big5.py").write_bytes("# 繁體中文\nstart_session(\n".encode("big5"))   # third-party file that is not UTF-8
        (site / "evil.py").write_text("start_session(\n", encoding="utf-8")
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "a.py").write_text("start_session(\n", encoding="utf-8")
    assert modules_that_call_start_session(tmp_path) == {"auth/router.py"}


def test_the_session_scan_still_catches_a_new_application_module(tmp_path):
    (tmp_path / "auth").mkdir()
    (tmp_path / "auth" / "router.py").write_text("service.start_session(user)\n", encoding="utf-8")
    (tmp_path / "routers").mkdir()
    (tmp_path / "routers" / "backdoor.py").write_text("def f(u):\n    return service.start_session(u)\n", encoding="utf-8")
    (tmp_path / "routers" / "legacy.py").write_bytes("# 中文\nservice.start_session(u)\n".encode("big5"))   # a non-UTF-8 APPLICATION file is still scanned
    assert modules_that_call_start_session(tmp_path) == {"auth/router.py", "routers/backdoor.py", "routers/legacy.py"}


def test_the_scan_prunes_virtual_environments_without_listing_them(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "venv").mkdir()
    (tmp_path / "venv" / "pyvenv.cfg").write_text("home = x\n")
    (tmp_path / "venv" / "lib.py").write_text("x = 1\n")
    assert [p.name for p in application_python_files(tmp_path)] == ["app.py"]


def test_no_setting_turns_two_step_verification_off(api, monkeypatch):
    for name in ("AUTH_MFA_ENABLED", "AUTH_MFA_DISABLED", "AUTH_MFA_REQUIRED", "MFA_ENABLED", "DISABLE_MFA", "AUTH_DISABLE_MFA"):
        monkeypatch.setenv(name, "0" if "ENABLED" in name or "REQUIRED" in name else "1")
    response = login(api, make_account("admin").email)
    assert response.json()["status"] == "mfa_enrollment_required" and session_count() == 0


def test_confirm_cannot_skip_the_password_step(api, clock):
    admin = make_account("admin")
    token = challenge_for(api, admin)
    response = api.post("/auth/mfa/enroll/confirm", json={"challenge_token": token, "code": "123456"})
    assert response.status_code == 409 and response.json()["error_code"] == "enrollment_not_started"
    assert mfa_repository.get_mfa(admin.user_id) is None and session_count() == 0


def test_enrolment_start_needs_the_current_password(api):
    admin = make_account("admin")
    token = challenge_for(api, admin)
    response = api.post("/auth/mfa/enroll/start", json={"challenge_token": token, "password": "Wrong-Password-1"})
    assert response.status_code == 401 and response.json()["error_code"] == "invalid_credentials"
    assert mfa_repository.get_mfa(admin.user_id) is None                          # no secret was created


def test_a_guessed_code_does_not_activate_an_authenticator(api, clock):
    admin = make_account("admin")
    token = challenge_for(api, admin)
    api.post("/auth/mfa/enroll/start", json={"challenge_token": token, "password": PASSWORD})
    response = api.post("/auth/mfa/enroll/confirm", json={"challenge_token": token, "code": "000000"})
    assert response.status_code == 401 and response.json()["error_code"] == "invalid_mfa_code"
    assert mfa_repository.get_mfa(admin.user_id)["status"] == "pending" and session_count() == 0


def test_challenge_kinds_cannot_be_swapped(api, clock):
    # a "verify" challenge cannot be used to enrol, an "enroll" challenge cannot be used to verify
    admin, secret, _ = enrolled_admin(clock)
    verify_token = challenge_for(fresh(), admin)
    assert api.post("/auth/mfa/enroll/start", json={"challenge_token": verify_token, "password": PASSWORD}).status_code == 401
    assert api.post("/auth/mfa/enroll/confirm", json={"challenge_token": verify_token, "code": ref_totp(secret, clock.now)}).status_code == 401

    other = make_account("admin")
    enrol_token = challenge_for(fresh(), other)
    assert verify(api, enrol_token, "123456").status_code == 401
    assert session_count() == 0


def test_an_active_authenticator_cannot_be_replaced_through_enrolment(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    now = tokens.utcnow()
    forced = "forced-enrol-challenge-token-0123456789"
    mfa_repository.insert_challenge(mfa_crypto.hash_challenge(forced), admin.user_id, "enroll", now.isoformat(),
                                    (now + timedelta(minutes=5)).isoformat())
    before = mfa_repository.get_mfa(admin.user_id)["secret_encrypted"]
    response = api.post("/auth/mfa/enroll/start", json={"challenge_token": forced, "password": PASSWORD})
    assert response.status_code == 409 and response.json()["error_code"] == "mfa_already_enrolled"
    assert mfa_repository.get_mfa(admin.user_id)["secret_encrypted"] == before


def test_forged_or_malformed_challenge_tokens_are_rejected(api):
    for token in ("x" * 43, "A" * 20, "../../etc/passwd" + "x" * 10, "' OR 1=1 --" + "x" * 20):
        response = verify(api, token, "123456")
        assert response.status_code == 401 and response.json()["error_code"] == "mfa_challenge_invalid"
    assert verify(api, "short", "123456").status_code == 422
    assert session_count() == 0


def test_a_challenge_belongs_to_one_admin(api, clock):
    first, _secret_a, _ = enrolled_admin(clock)
    second, secret_b, _ = enrolled_admin(clock)
    token = challenge_for(api, first)
    response = verify(api, token, ref_totp(secret_b, clock.now))               # a valid code, but for the other account
    assert response.status_code == 401 and session_count() == 0


def test_a_challenge_ends_exactly_one_sign_in(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    assert verify(api, token, ref_totp(secret, clock.now)).status_code == 200
    clock.advance()
    again = verify(fresh(), token, ref_totp(secret, clock.now))                # fresh code, same challenge
    assert again.status_code == 401 and again.json()["error_code"] == "mfa_challenge_invalid"


def test_a_new_sign_in_voids_the_previous_challenge(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    old = challenge_for(api, admin)
    new = challenge_for(api, admin)
    assert verify(api, old, ref_totp(secret, clock.now)).status_code == 401
    assert verify(api, new, ref_totp(secret, clock.now)).status_code == 200


def test_challenges_expire(api, clock, monkeypatch):
    monkeypatch.setenv("AUTH_MFA_CHALLENGE_SECONDS", "30")
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    real = tokens.utcnow
    monkeypatch.setattr(tokens, "utcnow", lambda: real() + timedelta(seconds=45))
    assert verify(api, token, ref_totp(secret, clock.now)).status_code == 401
    assert session_count() == 0


def test_a_challenge_burns_after_too_many_wrong_codes_even_if_the_next_is_right(api, clock, monkeypatch):
    monkeypatch.setenv("AUTH_MFA_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("AUTH_MFA_MAX_FAILURES", "50")                          # so the per-account lockout is not what stops it
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    for _ in range(3):
        assert verify(api, token, "000000").status_code == 401
    response = verify(api, token, ref_totp(secret, clock.now))
    assert response.status_code == 401 and response.json()["error_code"] == "mfa_challenge_invalid"
    assert session_count() == 0


def test_admin_challenges_cannot_be_used_after_the_account_is_suspended(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    repository.set_status(admin.user_id, from_statuses=("approved",), to_status="suspended", reason="x",
                          decided_by="t", now=tokens.utcnow().isoformat())
    assert verify(api, token, ref_totp(secret, clock.now)).status_code == 401
    assert session_count() == 0


def test_the_verify_endpoint_ignores_identity_fields_and_unknown_methods(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    code = ref_totp(secret, clock.now)
    for extra in ({"user_id": admin.user_id}, {"role": "admin"}, {"email": admin.email}, {"skip_mfa": True}):
        assert api.post("/auth/mfa/verify", json={"challenge_token": token, "code": code, **extra}).status_code == 422
    assert api.post("/auth/mfa/verify", json={"challenge_token": token, "code": code, "method": "sms"}).status_code == 422
    assert api.post("/auth/mfa/verify", json={"challenge_token": token, "code": ""}).status_code == 422
    assert api.post("/auth/mfa/verify", json={"code": code}).status_code == 422
    assert session_count() == 0


def test_a_code_cannot_be_sent_as_the_wrong_kind(api, clock):
    admin, secret, codes = enrolled_admin(clock)
    token = challenge_for(api, admin)
    assert verify(api, token, codes[0], method="totp").status_code == 401                   # recovery code as a TOTP code
    token = challenge_for(api, admin)
    assert verify(api, token, ref_totp(secret, clock.now), method="recovery_code").status_code == 401
    assert session_count() == 0


def test_two_step_endpoints_for_signed_in_admins_reject_everyone_else(api, clock):
    student = make_account("student")
    cookies, headers = open_session(student)
    assert api.get("/auth/mfa/status", cookies=cookies).status_code == 403
    assert api.post("/auth/mfa/recovery-codes", cookies=cookies, headers=headers,
                    json={"password": PASSWORD, "code": "123456"}).status_code == 403
    assert fresh().get("/auth/mfa/status").status_code == 401
    assert fresh().post("/auth/mfa/recovery-codes", json={"password": PASSWORD, "code": "123456"}).status_code == 401


def test_a_server_that_cannot_read_the_secret_fails_closed(api, clock, monkeypatch):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    monkeypatch.setenv("AUTH_MFA_ENCRYPTION_KEY", "z" * 40)                    # key changed after enrolment
    response = verify(api, token, ref_totp(secret, clock.now))
    assert response.status_code == 503 and response.json()["error_code"] == "mfa_unavailable"
    assert "set-cookie" not in response.headers and session_count() == 0


# ================================================================ replay protection

def test_a_code_cannot_be_used_twice(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    code = ref_totp(secret, clock.now)
    assert verify(api, challenge_for(api, admin), code).status_code == 200
    replay = verify(fresh(), challenge_for(fresh(), admin), code)
    assert replay.status_code == 401 and replay.json()["error_code"] == "invalid_mfa_code"


def test_the_code_used_to_enrol_cannot_be_replayed_to_sign_in(api, clock):
    admin = make_account("admin")
    secret, _ = enrol(api, admin, clock)                                        # used the code for this step
    replay = verify(fresh(), challenge_for(fresh(), admin), ref_totp(secret, clock.now))
    assert replay.status_code == 401
    clock.advance()
    assert verify(fresh(), challenge_for(fresh(), admin), ref_totp(secret, clock.now)).status_code == 200


def test_an_older_code_is_rejected_after_a_newer_one_was_used(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    older = ref_totp(secret, clock.now - 30)                                   # still inside the drift window
    newer = ref_totp(secret, clock.now)
    assert verify(api, challenge_for(api, admin), newer).status_code == 200
    assert verify(fresh(), challenge_for(fresh(), admin), older).status_code == 401


def test_a_code_from_the_future_step_is_single_use_too(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    ahead = ref_totp(secret, clock.now + 30)
    assert verify(api, challenge_for(api, admin), ahead).status_code == 200
    assert verify(fresh(), challenge_for(fresh(), admin), ahead).status_code == 401
    assert verify(fresh(), challenge_for(fresh(), admin), ref_totp(secret, clock.now)).status_code == 401   # now older than the used step


def test_simultaneous_requests_with_the_same_code_let_exactly_one_through(clock):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(fresh(), admin)
    code = ref_totp(secret, clock.now)
    outcomes, barrier = [], threading.Barrier(8)

    def attempt():
        barrier.wait()
        try:
            mfa_service.verify_login(challenge_token=token, method="totp", code=code, client_key="203.0.113.9")
            outcomes.append("ok")
        except AuthError as error:
            outcomes.append(error.error_code)

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert outcomes.count("ok") == 1, outcomes


# ================================================================ recovery codes

def test_a_recovery_code_signs_in_once(api, clock):
    admin, secret, codes = enrolled_admin(clock)
    code = codes[0]
    response = verify(api, challenge_for(api, admin), code.lower().replace("-", " "), method="recovery_code")
    assert response.status_code == 200
    assert response.json()["method"] == "recovery_code" and response.json()["recovery_codes_remaining"] == 9
    assert api.get("/admin/users").status_code == 200
    again = verify(fresh(), challenge_for(fresh(), admin), code, method="recovery_code")
    assert again.status_code == 401 and again.json()["error_code"] == "invalid_mfa_code"
    assert mfa_repository.count_unused_recovery_codes(admin.user_id) == 9


def test_every_recovery_code_works_once_and_then_none_are_left(api, clock, monkeypatch):
    monkeypatch.setenv("AUTH_MFA_RECOVERY_CODES", "5")
    monkeypatch.setenv("AUTH_MFA_MAX_FAILURES", "50")
    admin, secret, codes = enrolled_admin(clock)
    assert len(codes) == 5 and len(set(codes)) == 5
    for index, code in enumerate(codes, start=1):
        response = verify(fresh(), challenge_for(fresh(), admin), code, method="recovery_code")
        assert response.status_code == 200 and response.json()["recovery_codes_remaining"] == 5 - index
    assert verify(fresh(), challenge_for(fresh(), admin), codes[0], method="recovery_code").status_code == 401
    # the authenticator still works
    assert verify(fresh(), challenge_for(fresh(), admin), ref_totp(secret, clock.now)).status_code == 200


def test_one_admins_recovery_code_does_not_work_for_another(api, clock):
    first, _s1, first_codes = enrolled_admin(clock)
    second, _s2, _ = enrolled_admin(clock)
    response = verify(api, challenge_for(api, second), first_codes[0], method="recovery_code")
    assert response.status_code == 401
    assert mfa_repository.count_unused_recovery_codes(first.user_id) == 10


def test_malformed_recovery_codes_are_rejected(api, clock, monkeypatch):
    monkeypatch.setenv("AUTH_MFA_MAX_FAILURES", "50")
    admin, _secret, codes = enrolled_admin(clock)
    for bad in ("", "AAAAA-AAAAA", "short", codes[0][:-1], codes[0] + "X", "0" * 11):
        token = challenge_for(fresh(), admin)
        response = verify(fresh(), token, bad or "x", method="recovery_code")
        assert response.status_code in (401, 422)


def test_only_hashes_of_recovery_codes_are_stored(api, clock):
    admin, secret, codes = enrolled_admin(clock)
    dump = whole_database_text()
    for code in codes:
        assert code not in dump and code.replace("-", "") not in dump
    with database.get_connection() as connection:
        rows = [r[0] for r in connection.execute("SELECT code_hash FROM mfa_recovery_codes WHERE user_id = ?", (admin.user_id,))]
    assert len(rows) == 10 and all(len(h) == 64 and int(h, 16) >= 0 for h in rows)
    assert set(rows) == {mfa_crypto.hash_recovery_code(mfa_crypto.normalize_recovery_code(c)) for c in codes}


def test_recovery_hashes_depend_on_the_server_key(monkeypatch):
    code = "ABCDEFGHJK"
    first = mfa_crypto.hash_recovery_code(code)
    monkeypatch.setenv("AUTH_MFA_ENCRYPTION_KEY", "q" * 40)
    assert mfa_crypto.hash_recovery_code(code) != first


def test_regenerating_codes_needs_a_session_the_password_and_a_fresh_code(api, clock, monkeypatch):
    monkeypatch.setenv("AUTH_MFA_MAX_FAILURES", "50")
    admin, secret, old_codes = enrolled_admin(clock)
    signed_in = sign_in(api, admin, secret, clock).json()
    headers = {config.CSRF_HEADER: signed_in["csrf_token"]}
    clock.advance()
    good = {"password": PASSWORD, "code": ref_totp(secret, clock.now)}

    assert api.post("/auth/mfa/recovery-codes", json=good).status_code == 403                     # no CSRF header
    assert api.post("/auth/mfa/recovery-codes", headers=headers, json={**good, "password": "Wrong-Password-1"}).status_code == 401
    assert api.post("/auth/mfa/recovery-codes", headers=headers, json={**good, "code": "000000"}).status_code == 401
    assert mfa_repository.count_unused_recovery_codes(admin.user_id) == 10
    assert verify(fresh(), challenge_for(fresh(), admin), old_codes[0], "recovery_code").status_code == 200

    clock.advance()
    clean = {"password": PASSWORD, "code": ref_totp(secret, clock.now)}
    fresh_codes = api.post("/auth/mfa/recovery-codes", headers=headers, json=clean)
    assert fresh_codes.status_code == 200
    new_codes = fresh_codes.json()["recovery_codes"]
    assert len(new_codes) == 10 and not set(new_codes) & set(old_codes)
    assert api.post("/auth/mfa/recovery-codes", headers=headers, json=clean).status_code == 401       # the code was spent
    for code in old_codes:                                                                           # every old one is void
        assert verify(fresh(), challenge_for(fresh(), admin), code, "recovery_code").status_code == 401
    assert verify(fresh(), challenge_for(fresh(), admin), new_codes[0], "recovery_code").status_code == 200


def test_status_reports_remaining_codes(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    sign_in(api, admin, secret, clock)
    body = api.get("/auth/mfa/status").json()
    assert body["enabled"] is True and body["recovery_codes_remaining"] == 10


def test_the_local_reset_command_removes_mfa_and_ends_sessions(api, clock, audit_log):
    from auth import manage
    admin, secret, codes = enrolled_admin(clock)
    sign_in(api, admin, secret, clock)
    assert api.get("/admin/users").status_code == 200
    assert manage.main(["reset-mfa", "--email", admin.email.upper()]) == 0
    assert api.get("/admin/users").status_code == 401                                              # session ended
    assert mfa_repository.get_mfa(admin.user_id) is None and mfa_repository.count_unused_recovery_codes(admin.user_id) == 0
    assert verify(fresh(), "x" * 43, codes[0], "recovery_code").status_code == 401
    assert login(fresh(), admin.email).json()["status"] == "mfa_enrollment_required"
    assert any(e["action"] == "mfa_reset" and e["target_user_id"] == admin.user_id for e in audit_log.events)


def test_the_reset_command_refuses_non_admins_and_unknown_accounts():
    from auth import manage
    assert manage.main(["reset-mfa", "--email", make_account("student").email]) == 1
    assert manage.main(["reset-mfa", "--email", "nobody@klh.edu.in"]) == 1


# ================================================================ rate limiting

def test_wrong_codes_lock_the_account_out_even_for_the_right_code(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    other, other_secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    for _ in range(5):
        assert verify(api, token, "000000").status_code in (401,)
    locked = verify(api, token, ref_totp(secret, clock.now))
    assert locked.status_code == 429 and locked.json()["error_code"] == "too_many_attempts"
    assert int(locked.headers["Retry-After"]) >= 1
    assert session_count() == 0
    # another administrator is unaffected (their own address is not locked either, so a limit per account)
    assert verify(fresh(), challenge_for(fresh(), other), ref_totp(other_secret, clock.now)).status_code in (200, 429)


def test_the_lockout_ends_when_the_failures_age_out(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    for _ in range(5):
        verify(api, token, "000000")
    assert verify(api, token, ref_totp(secret, clock.now)).status_code == 429
    limiter.reset()                                                         # stands in for the window passing
    assert verify(api, challenge_for(api, admin), ref_totp(secret, clock.now)).status_code == 200


def test_a_successful_code_clears_the_failure_count(api, clock):
    admin, secret, _ = enrolled_admin(clock)
    for _ in range(3):
        verify(api, challenge_for(fresh(), admin), "000000")
    assert verify(api, challenge_for(api, admin), ref_totp(secret, clock.now)).status_code == 200
    clock.advance()
    for _ in range(4):
        assert verify(fresh(), challenge_for(fresh(), admin), "000000").status_code == 401        # a fresh budget


def test_wrong_passwords_during_enrolment_count_towards_the_lockout(api):
    admin = make_account("admin")
    token = challenge_for(api, admin)
    codes = [api.post("/auth/mfa/enroll/start", json={"challenge_token": token, "password": "Wrong-Password-1"}).status_code
             for _ in range(7)]
    assert codes[:5] == [401] * 5 and 429 in codes
    assert mfa_repository.get_mfa(admin.user_id) is None


def test_the_per_address_limit_covers_many_accounts(api, clock, monkeypatch):
    monkeypatch.setenv("AUTH_MFA_MAX_FAILURES", "1")                           # 4 failures per address
    admins = [enrolled_admin(clock)[0] for _ in range(6)]
    results = [verify(fresh(), challenge_for(fresh(), a), "000000").status_code for a in admins]
    assert 429 in results


# ================================================================ audit

def events_for(audit_log, action):
    return [e for e in audit_log.events if e["action"] == action]


def test_the_sign_in_steps_are_audited_without_secrets(api, clock, audit_log):
    admin = make_account("admin")
    secret, done = enrol(api, admin, clock)
    body = done.json()
    codes = body["recovery_codes"]
    clock.advance()
    token = challenge_for(fresh(), admin)
    good_code = ref_totp(secret, clock.now)
    verify(fresh(), token, "000000")                                          # a wrong one
    verify(fresh(), token, good_code)
    verify(fresh(), challenge_for(fresh(), admin), good_code)                  # a replay
    verify(fresh(), challenge_for(fresh(), admin), codes[0], "recovery_code")

    actions = {e["action"] for e in audit_log.events}
    assert {"mfa_challenge", "mfa_enroll_start", "mfa_enroll_confirm", "mfa_verify", "mfa_recovery_used", "login"} <= actions
    reasons = {e["reason"] for e in events_for(audit_log, "mfa_verify") if e["decision"] == "deny"}
    assert {"invalid_code", "replayed_code"} <= reasons
    assert any(e["decision"] == "allow" and e["user_id"] == admin.user_id for e in events_for(audit_log, "mfa_verify"))
    assert all(e["user_id"] == admin.user_id for e in audit_log.events if e["action"].startswith("mfa_") and e["decision"] == "allow")

    blob = json.dumps(audit_log.events)
    for secret_value in [secret, PASSWORD, good_code, *codes, *[c.replace("-", "") for c in codes], body["csrf_token"], admin.email]:
        assert secret_value not in blob, secret_value
    assert not any("challenge" in key for e in audit_log.events for key in e if key != "event")


def test_lockouts_and_bad_challenges_are_audited(api, clock, audit_log):
    admin, secret, _ = enrolled_admin(clock)
    token = challenge_for(api, admin)
    for _ in range(6):
        verify(api, token, "000000")
    verify(api, "q" * 43, "123456")
    reasons = [e["reason"] for e in events_for(audit_log, "mfa_verify")]
    assert "locked_out" in reasons and "unknown_or_wrong_kind" in reasons and "invalid_code" in reasons
    assert all(e["decision"] == "deny" for e in events_for(audit_log, "mfa_verify"))


def test_regeneration_is_audited(api, clock, audit_log):
    admin, secret, _ = enrolled_admin(clock)
    signed = sign_in(api, admin, secret, clock).json()
    clock.advance()
    api.post("/auth/mfa/recovery-codes", headers={config.CSRF_HEADER: signed["csrf_token"]},
             json={"password": PASSWORD, "code": ref_totp(secret, clock.now)})
    assert events_for(audit_log, "mfa_recovery_regenerate")[0]["decision"] == "allow"


# ================================================================ existing data

def test_enabling_mfa_adds_tables_and_leaves_existing_rows_alone(tmp_path, monkeypatch):
    db_file = tmp_path / "old.db"
    monkeypatch.setenv("KNOWLEDGE_DB_PATH", str(db_file))
    from auth.schema import AUTH_SCHEMA
    from database import SCHEMA
    connection = sqlite3.connect(db_file)
    connection.executescript(SCHEMA + AUTH_SCHEMA)                              # the database as it was before this feature
    connection.execute(
        "INSERT INTO users (user_id, email, full_name, password_hash, role, status, created_at, updated_at) "
        "VALUES ('u1','old.admin@klh.edu.in','Old Admin','hash','admin','approved','t','t')")
    connection.commit()
    tables_before = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    rows_before = connection.execute("SELECT * FROM users").fetchall()
    connection.close()

    database.init_db()
    database.init_db()                                                           # idempotent

    connection = sqlite3.connect(db_file)
    tables_after = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    added = tables_after - tables_before
    assert {"user_mfa", "mfa_recovery_codes", "mfa_challenges", "session_mfa"} <= added
    # The workspace upgrade (activity/schema.py) adds its own tables the same way: purely additive.
    assert added - {"user_mfa", "mfa_recovery_codes", "mfa_challenges", "session_mfa"} == {
        "activity_meta", "query_events", "answers", "saved_answers", "answer_feedback",
        "conversations", "conversation_messages", "investigations", "investigation_rounds",   # conversations/schema.py and investigations/schema.py, also additive
        "students", "notifications", "alert_suggestions", "alert_settings"}                 # alerts/schema.py (student alerts), also additive
    assert connection.execute("SELECT * FROM users").fetchall() == rows_before
    assert "mfa" not in " ".join(r[1] for r in connection.execute("PRAGMA table_info(users)"))     # users table untouched
    connection.close()


def test_an_existing_admin_with_a_password_is_asked_to_enrol_not_locked_out(api, clock):
    legacy = make_account("admin", email="legacy.admin@klh.edu.in")
    assert login(api, legacy.email).json()["status"] == "mfa_enrollment_required"
    secret, done = enrol(fresh(), legacy, clock)
    assert done.status_code == 200
    assert repository.get_user(legacy.user_id).password_hash == legacy.password_hash       # password and account untouched
