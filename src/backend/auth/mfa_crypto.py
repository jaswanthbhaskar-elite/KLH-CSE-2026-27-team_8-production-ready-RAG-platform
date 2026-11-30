"""
Cryptographic building blocks for administrator two-step verification.

  * TOTP (RFC 6238, HMAC-SHA1, 6 digits, 30 seconds) as used by Google Authenticator.
    Implemented with the standard library so it can be checked against the RFC's
    published test vectors.
  * Authenticator secrets are encrypted at rest with AES-256-GCM. The key is derived
    (HKDF-SHA256) from AUTH_MFA_ENCRYPTION_KEY, or from the session signing key when
    that is not set. The ciphertext is bound to the user ID, so a stolen row cannot
    be pasted under another account.
  * Recovery codes are random, single use, and stored only as keyed HMAC-SHA256 hashes.
  * The enrolment QR code is drawn as an SVG with the `segno` package.

Nothing here touches the database or HTTP.
"""

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from dataclasses import dataclass
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from auth import config

STEP_SECONDS = 30
DIGITS = 6
SECRET_BYTES = 20            # 160 bits, the size RFC 4226 recommends
_CODE = re.compile(r"[0-9]{6}", re.ASCII)

# No 0/O/1/I/L: easier to read from paper.
RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
RECOVERY_LENGTH = 10
_RECOVERY = re.compile(rf"[{RECOVERY_ALPHABET}]{{{RECOVERY_LENGTH}}}")

_clock = time.time           # replaced in tests


class MfaUnavailable(Exception):
    """A stored secret could not be decrypted (wrong or rotated key). Login must fail closed."""


# ----------------------------- TOTP -----------------------------

def new_secret() -> str:
    """A new random authenticator secret, base32 without padding (what authenticator apps expect)."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii").rstrip("=")


def _decode_secret(secret_b32: str) -> bytes:
    return base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)


def hotp(secret: bytes, counter: int, digits: int = DIGITS) -> str:
    """RFC 4226 HOTP."""
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def current_step(now: float | None = None) -> int:
    return int((_clock() if now is None else now) // STEP_SECONDS)


def totp(secret_b32: str, now: float | None = None) -> str:
    """The code an authenticator app shows at `now`."""
    return hotp(_decode_secret(secret_b32), current_step(now))


def normalize_code(code: str) -> str | None:
    """Accept '123456' or '123 456'; anything else is not a TOTP code."""
    cleaned = (code or "").replace(" ", "").replace("-", "")
    return cleaned if _CODE.fullmatch(cleaned) else None


@dataclass(frozen=True)
class TotpCheck:
    step: int | None       # the 30-second step the code belongs to, if it matched at all
    replayed: bool         # it matched, but that step (or a later one) was already used


def check_totp(secret_b32: str, code: str, *, last_used_step: int, now: float | None = None) -> TotpCheck:
    """
    Compare `code` with the codes for the current step and the steps either side of it
    (clock drift). Every candidate is compared in constant time and none is skipped.

    A code is only good if its step is NEWER than `last_used_step`, so a code that was
    already accepted (or any older one) can never be used again.
    """
    cleaned = normalize_code(code)
    if cleaned is None:
        return TotpCheck(None, False)
    secret = _decode_secret(secret_b32)
    centre = current_step(now)
    matched: int | None = None
    for step in range(centre - config.mfa_window_steps(), centre + config.mfa_window_steps() + 1):
        if hmac.compare_digest(hotp(secret, step), cleaned) and matched is None:
            matched = step
    if matched is None:
        return TotpCheck(None, False)
    return TotpCheck(matched, matched <= last_used_step)


def provisioning_uri(secret_b32: str, account: str) -> str:
    issuer = config.mfa_issuer()
    label = quote(f"{issuer}:{account}", safe="")
    return (f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer, safe='')}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}")


def qr_data_uri(text: str) -> str:
    """The QR code for `text` as an SVG data: URI, so the page can show it in an <img> (no HTML injection)."""
    import io

    import segno

    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="svg", scale=6, border=4, dark="#000000", light="#ffffff",
                                     xmldecl=False, svgns=True, nl=False)
    return "data:image/svg+xml;base64," + base64.b64encode(out.getvalue()).decode("ascii")


# ------------------- secret encryption (AES-256-GCM) -------------------

def _derive(label: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=label).derive(config.mfa_encryption_material())


def encrypt_secret(secret_b32: str, user_id: str) -> str:
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(_derive(b"knowledge-platform/mfa-secret/v1")).encrypt(
        nonce, secret_b32.encode("ascii"), f"mfa-secret:{user_id}".encode())
    return "v1." + base64.urlsafe_b64encode(nonce + sealed).decode("ascii")


def decrypt_secret(stored: str, user_id: str) -> str:
    try:
        version, _, blob = stored.partition(".")
        if version != "v1":
            raise ValueError("unknown format")
        raw = base64.urlsafe_b64decode(blob.encode("ascii"))
        return AESGCM(_derive(b"knowledge-platform/mfa-secret/v1")).decrypt(
            raw[:12], raw[12:], f"mfa-secret:{user_id}".encode()).decode("ascii")
    except (InvalidTag, ValueError, UnicodeError):
        raise MfaUnavailable("The stored authenticator secret cannot be read.") from None


# ----------------------------- recovery codes -----------------------------

def new_recovery_code() -> str:
    raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_LENGTH))
    return f"{raw[:5]}-{raw[5:]}"


def normalize_recovery_code(code: str) -> str | None:
    cleaned = (code or "").replace(" ", "").replace("-", "").upper()
    return cleaned if _RECOVERY.fullmatch(cleaned) else None


def hash_recovery_code(code: str) -> str:
    """Keyed hash. The codes carry about 49 bits of randomness, so a keyed fast hash is appropriate."""
    return hmac.new(_derive(b"knowledge-platform/mfa-recovery-hash/v1"), code.encode("ascii"), hashlib.sha256).hexdigest()


def hash_challenge(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
