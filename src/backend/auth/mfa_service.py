"""
Two-step verification for administrators (no HTTP here).

The whole sign-in for an administrator:

  1. password + account status are checked by service.authenticate()   -> a CHALLENGE, not a session
  2a. enrolled:      verify_login()    one 6-digit code (or a recovery code)  -> session
  2b. not enrolled:  enroll_start()    password again, then a QR code
                     enroll_confirm()  a code from the new authenticator      -> session + recovery codes

A challenge is a random token (only its SHA-256 is stored). It is short lived, allows a few
attempts, ends exactly one sign-in, and is useless as a session. Wrong codes are rate limited
per account and per address, and a code can be used only once (replay protection).
"""

import secrets
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

from auth import config, mfa_crypto, mfa_repository as store, passwords, repository, tokens
from auth.errors import AuthError
from auth.ratelimit import limiter

INVALID_CODE = ("invalid_mfa_code", "That code is incorrect or has already been used.")


# ---------------- helpers ----------------

def _fail(http_status: int, code: str, reason: str, audit_reason: str | None = None, headers: dict | None = None):
    error = AuthError(http_status, code, reason, "refused", headers)
    error.audit_reason = audit_reason or code     # more precise than the code the client sees
    error.audit_user_id = None                    # filled in once we know whose challenge it was
    return error


@contextmanager
def _acting_as(user_id: str):
    """Attach the account to any failure raised inside, so the audit event names it."""
    try:
        yield
    except AuthError as error:
        if getattr(error, "audit_user_id", None) is None:
            error.audit_user_id = user_id
        raise


def _keys(user_id: str, client_key: str) -> list[tuple[str, int]]:
    return [(f"mfa:user:{user_id}", config.mfa_max_failures()), (f"mfa:ip:{client_key}", config.mfa_max_failures() * 4)]


def _check_lockout(user_id: str, client_key: str) -> None:
    window = config.login_window_seconds()
    for key, limit in _keys(user_id, client_key):
        wait = limiter.retry_after(key, limit, window)
        if wait:
            raise _fail(429, "too_many_attempts", "Too many incorrect codes. Try again later.",
                        "locked_out", {"Retry-After": str(wait)})


def _record_failure(user_id: str, client_key: str) -> None:
    for key, _ in _keys(user_id, client_key):
        limiter.record(key, config.login_window_seconds())


def _challenge_error(audit_reason: str):
    return _fail(401, "mfa_challenge_invalid",
                 "This verification step has expired or was already used. Sign in again.", audit_reason)


def issue_challenge(user) -> tuple[str, str, int]:
    """After a correct password for an administrator: (token, 'verify' | 'enroll', seconds valid)."""
    mfa = store.get_mfa(user.user_id)
    kind = "verify" if mfa and mfa["status"] == "active" else "enroll"
    token = secrets.token_urlsafe(32)
    now = tokens.utcnow()
    seconds = config.mfa_challenge_seconds()
    store.insert_challenge(mfa_crypto.hash_challenge(token), user.user_id, kind, now.isoformat(),
                           (now + timedelta(seconds=seconds)).isoformat())
    return token, kind, seconds


def _open_challenge(token: str, kind: str, client_key: str, *, need_password_stage: bool = False):
    """
    Look up the challenge, make sure it is the right kind and the account is still allowed,
    and spend one attempt. Returns (challenge_hash, user, challenge_row).
    """
    challenge_hash = mfa_crypto.hash_challenge(token)
    row = store.get_challenge(challenge_hash)
    if row is None or row["kind"] != kind:
        raise _challenge_error("unknown_or_wrong_kind")
    with _acting_as(row["user_id"]):
        _check_lockout(row["user_id"], client_key)
        user = repository.get_user(row["user_id"])
        if user is None or user.role != "admin" or user.status != "approved":
            raise _challenge_error("account_no_longer_eligible")
        max_attempts = config.mfa_max_attempts() * (2 if kind == "enroll" else 1)
        if not store.use_attempt(challenge_hash, tokens.utcnow().isoformat(), max_attempts):
            raise _challenge_error("expired_spent_or_out_of_attempts")
        if need_password_stage and row["stage"] != "password_confirmed":
            raise _fail(409, "enrollment_not_started", "Confirm your password and scan the QR code first.")
    return challenge_hash, user, row


def _load_secret(user) -> tuple[dict, str]:
    mfa = store.get_mfa(user.user_id)
    if mfa is None:
        raise _fail(409, "mfa_not_set_up", "Two-step verification is not set up for this account.")
    try:
        return mfa, mfa_crypto.decrypt_secret(mfa["secret_encrypted"], user.user_id)
    except mfa_crypto.MfaUnavailable:
        # Fail closed: nobody gets in when the secret cannot be read (for example a changed key).
        raise _fail(503, "mfa_unavailable",
                    "Two-step verification is unavailable. Ask the server administrator.", "secret_unreadable")


def _consume(challenge_hash: str) -> None:
    if not store.consume_challenge(challenge_hash, tokens.utcnow().isoformat()):
        raise _challenge_error("already_consumed")


# ---------------- sign-in with an existing authenticator ----------------

def verify_login(*, challenge_token: str, method: str, code: str, client_key: str):
    """Returns (user, method_used, recovery_codes_remaining) or raises AuthError. No session is made here."""
    challenge_hash, user, _ = _open_challenge(challenge_token, "verify", client_key)
    with _acting_as(user.user_id):
        return _verify_login(challenge_hash, user, method, code, client_key)


def _verify_login(challenge_hash, user, method, code, client_key):
    mfa, secret = _load_secret(user)
    if mfa["status"] != "active":
        raise _fail(409, "mfa_not_set_up", "Two-step verification is not set up for this account.")

    if method == "recovery_code":
        normalized = mfa_crypto.normalize_recovery_code(code)
        ok = normalized is not None and store.consume_recovery_code(
            user.user_id, mfa_crypto.hash_recovery_code(normalized), tokens.utcnow().isoformat())
        audit_reason = "recovery_code_used" if ok else "invalid_recovery_code"
    else:
        check = mfa_crypto.check_totp(secret, code, last_used_step=mfa["last_used_step"])
        ok = check.step is not None and not check.replayed and store.advance_step(user.user_id, check.step)
        if check.step is not None and (check.replayed or not ok):
            audit_reason = "replayed_code"
        else:
            audit_reason = "totp_ok" if ok else "invalid_code"

    if not ok:
        _record_failure(user.user_id, client_key)
        raise _fail(401, *INVALID_CODE, audit_reason=audit_reason)

    _consume(challenge_hash)
    limiter.clear(f"mfa:user:{user.user_id}")
    used = "recovery_code" if method == "recovery_code" else "totp"
    return user, used, store.count_unused_recovery_codes(user.user_id)


# ---------------- first-time enrolment ----------------

def enroll_start(*, challenge_token: str, password: str, client_key: str) -> dict:
    """The current password is required AGAIN before a secret is created."""
    challenge_hash, user, _ = _open_challenge(challenge_token, "enroll", client_key)
    with _acting_as(user.user_id):
        return _enroll_start(challenge_hash, user, password, client_key)


def _enroll_start(challenge_hash, user, password, client_key) -> dict:
    if not passwords.verify_password(user.password_hash, password):
        _record_failure(user.user_id, client_key)
        raise _fail(401, "invalid_credentials", "Incorrect password.", "wrong_password")

    secret = mfa_crypto.new_secret()
    stored = store.save_pending(user.user_id, mfa_crypto.encrypt_secret(secret, user.user_id),
                                tokens.utcnow().isoformat())
    if not stored:
        raise _fail(409, "mfa_already_enrolled", "Two-step verification is already set up for this account.")
    store.confirm_password_stage(challenge_hash)
    uri = mfa_crypto.provisioning_uri(secret, user.email)
    return {"issuer": config.mfa_issuer(), "account": user.email, "secret": secret,
            "otpauth_uri": uri, "qr_code": mfa_crypto.qr_data_uri(uri), "user": user}


def enroll_confirm(*, challenge_token: str, code: str, client_key: str):
    """A correct code from the NEW authenticator activates it. Returns (user, plaintext recovery codes)."""
    challenge_hash, user, _ = _open_challenge(challenge_token, "enroll", client_key, need_password_stage=True)
    with _acting_as(user.user_id):
        return _enroll_confirm(challenge_hash, user, code, client_key)


def _enroll_confirm(challenge_hash, user, code, client_key):
    mfa, secret = _load_secret(user)
    if mfa["status"] != "pending":
        raise _fail(409, "mfa_already_enrolled", "Two-step verification is already set up for this account.")

    check = mfa_crypto.check_totp(secret, code, last_used_step=mfa["last_used_step"])
    now = tokens.utcnow().isoformat()
    if check.step is None or check.replayed or not store.activate(user.user_id, check.step, now):
        _record_failure(user.user_id, client_key)
        raise _fail(401, *INVALID_CODE, audit_reason="invalid_code")

    codes = new_recovery_codes(user.user_id)
    _consume(challenge_hash)
    limiter.clear(f"mfa:user:{user.user_id}")
    return user, codes


# ---------------- recovery codes ----------------

def new_recovery_codes(user_id: str) -> list[str]:
    codes = [mfa_crypto.new_recovery_code() for _ in range(config.mfa_recovery_code_count())]
    store.replace_recovery_codes(
        user_id, [mfa_crypto.hash_recovery_code(mfa_crypto.normalize_recovery_code(c)) for c in codes],
        tokens.utcnow().isoformat())
    return codes


def regenerate_recovery_codes(*, user, password: str, code: str, client_key: str) -> list[str]:
    """Signed-in administrator: password AND a fresh authenticator code, then new codes replace all old ones."""
    with _acting_as(user.user_id):
        return _regenerate(user, password, code, client_key)


def _regenerate(user, password: str, code: str, client_key: str) -> list[str]:
    _check_lockout(user.user_id, client_key)
    record = repository.get_user(user.user_id)
    if record is None or not passwords.verify_password(record.password_hash, password):
        _record_failure(user.user_id, client_key)
        raise _fail(401, "invalid_credentials", "Incorrect password.", "wrong_password")
    mfa, secret = _load_secret(user)
    check = mfa_crypto.check_totp(secret, code, last_used_step=mfa["last_used_step"])
    if check.step is None or check.replayed or mfa["status"] != "active" or not store.advance_step(user.user_id, check.step):
        _record_failure(user.user_id, client_key)
        raise _fail(401, *INVALID_CODE, audit_reason="replayed_code" if check.replayed else "invalid_code")
    limiter.clear(f"mfa:user:{user.user_id}")
    return new_recovery_codes(user.user_id)


def status_for(user_id: str) -> tuple[bool, int]:
    mfa = store.get_mfa(user_id)
    return bool(mfa and mfa["status"] == "active"), store.count_unused_recovery_codes(user_id)


def reset_for_user(email: str):
    """Local command only: remove the authenticator and recovery codes and end every session."""
    user = repository.get_user_by_email(service_normalize(email))
    if user is None:
        raise AuthError(404, "user_not_found", "No account with this email.", "rejected")
    if user.role != "admin":
        raise AuthError(422, "not_admin", "Only administrator accounts use two-step verification.", "rejected")
    store.delete_mfa(user.user_id)
    repository.revoke_user_sessions(user.user_id, tokens.utcnow().isoformat())
    return user


def service_normalize(email: str) -> str:
    return email.strip().lower()
