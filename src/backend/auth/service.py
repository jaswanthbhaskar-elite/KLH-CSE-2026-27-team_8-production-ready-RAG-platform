"""
Account and session logic (no HTTP here).

Registration -> status "pending". Only an administrator can approve.
The role is chosen from a fixed list at registration and can never be changed
through the API. Administrators are created only by the local command
`python -m auth.manage create-admin` (see auth/manage.py).
"""

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from auth import config, passwords, repository, tokens
from auth.errors import AuthError
from auth.ratelimit import limiter

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
SELF_SERVICE_ROLES = ("student", "researcher")  # admin is deliberately absent
REASON_MAX = 200

# A valid Argon2 hash of a random value: verified against when the email is
# unknown, so "unknown email" and "wrong password" take about the same time.
_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = passwords.hash_password(uuid4().hex)
    return _DUMMY_HASH


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_fingerprint(email: str) -> str:
    """Short hash for audit logs, so failed logins can be correlated without storing the email."""
    return hashlib.sha256(normalize_email(email).encode()).hexdigest()[:12]


def validate_email(email: str) -> str:
    email = normalize_email(email)
    if len(email) > 254 or not EMAIL_PATTERN.match(email):
        raise AuthError(422, "invalid_email", "Enter a valid email address.", "rejected")
    domains = config.allowed_email_domains()
    if domains and email.rsplit("@", 1)[1] not in domains:
        raise AuthError(422, "email_domain_not_allowed",
                        "Use your university email address (" + ", ".join("@" + d for d in domains) + ").",
                        "rejected")
    return email


@dataclass(frozen=True)
class Session:
    session_id: str
    token: str
    csrf_token: str
    expires_at: str


def register(*, full_name: str, email: str, password: str, requested_role: str, client_key: str):
    """Create a PENDING account. Returns the new UserRecord."""
    if requested_role not in SELF_SERVICE_ROLES:
        raise AuthError(422, "invalid_role", "Choose Student or Researcher.", "rejected")

    window = 3600
    if limiter.retry_after(f"register:{client_key}", 10, window):
        raise AuthError(429, "too_many_requests", "Too many registrations from this address. Try again later.",
                        "refused", {"Retry-After": "3600"})
    limiter.record(f"register:{client_key}", window)

    email = validate_email(email)
    full_name = " ".join(full_name.split())
    if not 2 <= len(full_name) <= 100:
        raise AuthError(422, "invalid_name", "Enter your full name (2 to 100 characters).", "rejected")
    problems = passwords.policy_problems(password, email=email, full_name=full_name)
    if problems:
        raise AuthError(422, "weak_password", " ".join(problems), "rejected")

    user_id = str(uuid4())
    now = tokens.utcnow().isoformat()
    try:
        repository.insert_user(
            user_id=user_id, email=email, full_name=full_name,
            password_hash=passwords.hash_password(password),
            role=requested_role, status="pending", now=now,
        )
    except sqlite3.IntegrityError:
        raise AuthError(409, "email_already_registered",
                        "An account with this email already exists.", "rejected")
    return repository.get_user(user_id)


def create_admin(*, full_name: str, email: str, password: str):
    """Used only by the local management command. Creates an APPROVED admin."""
    email = validate_email(email)
    problems = passwords.policy_problems(password, email=email, full_name=full_name)
    if problems:
        raise AuthError(422, "weak_password", " ".join(problems), "rejected")
    user_id = str(uuid4())
    try:
        repository.insert_user(
            user_id=user_id, email=email, full_name=" ".join(full_name.split()),
            password_hash=passwords.hash_password(password),
            role="admin", status="approved", now=tokens.utcnow().isoformat(), decided_by="bootstrap",
        )
    except sqlite3.IntegrityError:
        raise AuthError(409, "email_already_registered", "An account with this email already exists.", "rejected")
    return repository.get_user(user_id)


def reset_password(*, email: str, password: str):
    """Used only by the local management command. Revokes the user's sessions."""
    user = repository.get_user_by_email(normalize_email(email))
    if user is None:
        raise AuthError(404, "user_not_found", "No account with this email.", "rejected")
    problems = passwords.policy_problems(password, email=user.email, full_name=user.full_name)
    if problems:
        raise AuthError(422, "weak_password", " ".join(problems), "rejected")
    now = tokens.utcnow().isoformat()
    repository.update_password_hash(user.user_id, passwords.hash_password(password), now)
    repository.revoke_user_sessions(user.user_id, now)
    return user


STATUS_ERRORS = {
    "pending": (403, "account_pending", "Your account is waiting for administrator approval."),
    "rejected": (403, "account_rejected", "Your registration was not approved."),
    "suspended": (403, "account_suspended", "Your account has been suspended."),
}


def authenticate(*, email: str, password: str, client_key: str):
    """
    Check credentials and account status. Returns the UserRecord on success.

    Order matters: the password is verified FIRST, so the account status is only
    revealed to someone who knows the password.
    """
    email = normalize_email(email)
    keys = [f"login:email:{email}", f"login:ip:{client_key}"]
    window = config.login_window_seconds()
    for key in keys:
        wait = limiter.retry_after(key, config.login_max_failures() * (4 if "ip:" in key else 1), window)
        if wait:
            raise AuthError(429, "too_many_attempts",
                            "Too many failed sign-in attempts. Try again later.", "refused",
                            {"Retry-After": str(wait)})

    user = repository.get_user_by_email(email)
    stored_hash = user.password_hash if user else _dummy_hash()
    valid = passwords.verify_password(stored_hash, password)
    if user is None or not valid:
        for key in keys:
            limiter.record(key, window)
        raise AuthError(401, "invalid_credentials", "Incorrect email or password.")

    limiter.clear(keys[0])

    if user.status != "approved":
        status, code, reason = STATUS_ERRORS[user.status]
        raise AuthError(status, code, reason)

    if passwords.needs_rehash(user.password_hash):
        repository.update_password_hash(user.user_id, passwords.hash_password(password),
                                        tokens.utcnow().isoformat())
    return user


def start_session(user, *, mfa_method: str | None = None) -> Session:
    """
    Create a session. An ADMINISTRATOR session can only be created together with the method
    that proved two-step verification ("totp", "recovery_code" or "enrolment"). Anything
    else is a programming error and is refused here, at the one place sessions are made.
    """
    if user.role == "admin" and not mfa_method:
        raise RuntimeError("Refusing to create an administrator session without two-step verification.")
    now = tokens.utcnow()
    expires = now + timedelta(minutes=config.session_minutes())
    session_id = str(uuid4())
    repository.insert_session(session_id, user.user_id, now.isoformat(), expires.isoformat(), mfa_method)
    repository.touch_login(user.user_id, now.isoformat())
    return Session(
        session_id=session_id,
        token=tokens.issue_token(user_id=user.user_id, session_id=session_id, issued_at=now, expires_at=expires),
        csrf_token=tokens.csrf_token_for(session_id),
        expires_at=expires.isoformat(),
    )


def end_session(session_id: str) -> None:
    repository.revoke_session(session_id, tokens.utcnow().isoformat())


# ----- administrator decisions -----

TRANSITIONS = {
    "approve": (("pending", "rejected"), "approved"),
    "reject": (("pending",), "rejected"),
    "suspend": (("approved",), "suspended"),
    "reinstate": (("suspended",), "approved"),
}


def decide(*, action: str, target_user_id: str, admin_user_id: str, reason: str | None):
    """Apply an approve/reject/suspend/reinstate decision. Returns the updated UserRecord."""
    target = repository.get_user(target_user_id)
    if target is None:
        raise AuthError(404, "user_not_found", "User does not exist.", "not_found")
    if target.role == "admin":
        raise AuthError(403, "cannot_modify_admin", "Administrator accounts cannot be changed here.")
    if target.user_id == admin_user_id:
        raise AuthError(403, "cannot_modify_self", "You cannot change your own account.")

    from_statuses, to_status = TRANSITIONS[action]
    now = tokens.utcnow().isoformat()
    cleaned = (reason or "").strip()[:REASON_MAX] or None
    changed = repository.set_status(
        target.user_id, from_statuses=from_statuses, to_status=to_status,
        reason=cleaned if action in {"reject", "suspend"} else None,
        decided_by=admin_user_id, now=now,
    )
    if not changed:
        raise AuthError(409, "invalid_transition",
                        f"Cannot {action} an account that is {target.status}.", "rejected")
    if to_status in {"rejected", "suspended"}:
        repository.revoke_user_sessions(target.user_id, now)  # takes effect immediately
    return repository.get_user(target.user_id)
