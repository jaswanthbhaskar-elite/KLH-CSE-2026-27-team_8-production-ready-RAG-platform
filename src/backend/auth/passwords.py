"""Password hashing (Argon2id) and the password policy."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from auth import config

MIN_LENGTH = 10
MAX_LENGTH = 128

# A short list of the most common passwords. Not a full breach check.
COMMON_PASSWORDS = {
    "password", "password1", "password123", "1234567890", "12345678910",
    "qwertyuiop", "qwerty12345", "iloveyou123", "welcome123", "admin12345",
    "letmein1234", "abc1234567", "klhuniversity", "university123",
}


def _hasher() -> PasswordHasher:
    return PasswordHasher(**config.argon2_params())


def hash_password(password: str) -> str:
    """Return an Argon2id hash (salt and parameters are inside the string)."""
    return _hasher().hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _hasher().verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher().check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def policy_problems(password: str, *, email: str = "", full_name: str = "") -> list[str]:
    """Return what is wrong with a password (empty list = acceptable)."""
    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        problems.append(f"Use at most {MAX_LENGTH} characters.")
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS:
        problems.append("This password is too common.")
    local_part = email.split("@")[0].lower() if email else ""
    if lowered == email.lower() or (len(local_part) >= 4 and lowered == local_part):
        problems.append("The password must not be your email address.")
    if full_name and lowered == full_name.strip().lower():
        problems.append("The password must not be your name.")
    if len(set(password)) < 4:
        problems.append("Use a more varied password.")
    return problems
