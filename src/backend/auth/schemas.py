"""Request and response models for /auth and /admin/users."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RegisterRequest(BaseModel):
    # Unknown fields (for example "role" or "status") are rejected, so a client
    # cannot try to smuggle in a role or an approval status.
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    requested_role: Literal["student", "researcher"]


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    # Which sign-in page was used. It only chooses a clearer error message: "admin" is refused for
    # accounts that are not administrators. It never lowers any requirement; an administrator
    # always goes through two-step verification, whatever this says.
    portal: Literal["admin", "student"] | None = None


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=200)


class UserPublic(BaseModel):
    user_id: str
    email: str
    full_name: str
    role: Literal["student", "researcher", "admin"]
    status: Literal["pending", "approved", "rejected", "suspended"]
    status_reason: str | None = None
    created_at: str
    decided_at: str | None = None
    last_login_at: str | None = None


class SessionResponse(BaseModel):
    user: UserPublic
    csrf_token: str = Field(description="Send this in the X-CSRF-Token header on every POST, PUT, PATCH and DELETE.")
    expires_at: str
    trace_id: str


class RegisterResponse(BaseModel):
    status: Literal["pending"]
    message: str
    user: UserPublic
    trace_id: str


class UserListResponse(BaseModel):
    users: list[UserPublic]
    total: int
    counts: dict[str, int]
    trace_id: str


class UserDecisionResponse(BaseModel):
    user: UserPublic
    trace_id: str


class MessageResponse(BaseModel):
    status: str
    message: str
    trace_id: str


# ----- administrator two-step verification -----

class MfaChallengeResponse(BaseModel):
    """Returned INSTEAD of a session when an administrator's password was correct. No cookie is set."""

    status: Literal["mfa_required", "mfa_enrollment_required"]
    challenge_token: str = Field(description="Send this, once, to the next MFA step. It is not a session.")
    expires_in: int
    trace_id: str


class MfaVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_token: str = Field(min_length=20, max_length=200)
    method: Literal["totp", "recovery_code"] = "totp"
    code: str = Field(min_length=1, max_length=32)


class MfaEnrollStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class MfaEnrollStartResponse(BaseModel):
    issuer: str
    account: str
    secret: str = Field(description="The same secret as the QR code, for typing into the app by hand.")
    otpauth_uri: str
    qr_code: str = Field(description="An SVG image as a data: URI.")
    trace_id: str


class MfaEnrollConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_token: str = Field(min_length=20, max_length=200)
    code: str = Field(min_length=1, max_length=16)


class MfaSessionResponse(SessionResponse):
    method: Literal["totp", "recovery_code", "enrolment"]
    recovery_codes_remaining: int
    recovery_codes: list[str] | None = Field(default=None, description="Shown ONCE, when two-step verification is set up.")


class MfaRecoveryRegenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=1, max_length=16)


class MfaRecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]
    trace_id: str


class MfaStatusResponse(BaseModel):
    enabled: bool
    recovery_codes_remaining: int
    trace_id: str
