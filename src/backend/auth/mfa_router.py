"""
Two-step verification endpoints (administrators).

POST /auth/mfa/verify           6-digit code or recovery code  -> session   (needs a challenge from /auth/login)
POST /auth/mfa/enroll/start     password again -> QR code + secret            (needs a challenge)
POST /auth/mfa/enroll/confirm   first code from the new app -> session + recovery codes (needs a challenge)
GET  /auth/mfa/status           is it on, how many recovery codes are left   (signed-in admin)
POST /auth/mfa/recovery-codes   password + code -> a fresh set of codes       (signed-in admin)

The first three are the ONLY ways to turn a correct administrator password into a session.
"""

from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response

from auth import config, mfa_service, repository, service
from auth.deps import AuthUser, require_admin
from auth.errors import AuthError
from auth.router import _client_key, _public, _set_cookie
from auth.schemas import (
    MfaEnrollConfirmRequest,
    MfaEnrollStartRequest,
    MfaEnrollStartResponse,
    MfaRecoveryCodesResponse,
    MfaRecoveryRegenerateRequest,
    MfaSessionResponse,
    MfaStatusResponse,
    MfaVerifyRequest,
)
from governance.audit import log_auth_event

mfa_router = APIRouter(prefix="/auth/mfa", tags=["Two-step verification (administrators)"])


def _denied(trace_id, action: str, error: AuthError):
    """Audit a refused step and attach the trace ID. Codes and tokens are never logged."""
    log_auth_event(trace_id=trace_id, action=action, decision="deny", user_id=getattr(error, "audit_user_id", None),
                   role="admin" if getattr(error, "audit_user_id", None) else None,
                   http_status=error.http_status, reason=getattr(error, "audit_reason", error.error_code))
    error.trace_id = trace_id
    return error


def _open_session(response: Response, user, method: str, trace_id, **extra) -> MfaSessionResponse:
    session = service.start_session(user, mfa_method=method)
    _set_cookie(response, session)
    response.headers["Cache-Control"] = "no-store"
    return MfaSessionResponse(
        user=_public(repository.get_user(user.user_id)), csrf_token=session.csrf_token,
        expires_at=session.expires_at, trace_id=str(trace_id), method=method, **extra,
    )


@mfa_router.post("/verify", response_model=MfaSessionResponse, summary="Finish an administrator sign-in")
def verify(body: MfaVerifyRequest, request: Request, response: Response):
    trace_id = uuid4()
    try:
        user, used, remaining = mfa_service.verify_login(
            challenge_token=body.challenge_token, method=body.method, code=body.code, client_key=_client_key(request))
    except AuthError as error:
        raise _denied(trace_id, "mfa_verify", error)
    log_auth_event(trace_id=trace_id, action="mfa_verify", decision="allow", user_id=user.user_id, role=user.role,
                   http_status=200, reason="Recovery code used" if used == "recovery_code" else "Code accepted")
    if used == "recovery_code":
        log_auth_event(trace_id=trace_id, action="mfa_recovery_used", decision="allow", user_id=user.user_id,
                       role=user.role, http_status=200, reason=f"{remaining} recovery code(s) left")
    log_auth_event(trace_id=trace_id, action="login", decision="allow", user_id=user.user_id, role=user.role,
                   http_status=200, reason="Signed in with two-step verification")
    return _open_session(response, user, used, trace_id, recovery_codes_remaining=remaining)


@mfa_router.post("/enroll/start", response_model=MfaEnrollStartResponse, summary="Begin setting up an authenticator")
def enroll_start(body: MfaEnrollStartRequest, request: Request, response: Response):
    trace_id = uuid4()
    try:
        result = mfa_service.enroll_start(
            challenge_token=body.challenge_token, password=body.password, client_key=_client_key(request))
    except AuthError as error:
        raise _denied(trace_id, "mfa_enroll_start", error)
    user = result.pop("user")
    response.headers["Cache-Control"] = "no-store"
    log_auth_event(trace_id=trace_id, action="mfa_enroll_start", decision="allow", user_id=user.user_id,
                   role=user.role, http_status=200, reason="Password confirmed, secret created (not active yet)")
    return MfaEnrollStartResponse(**result, trace_id=str(trace_id))


@mfa_router.post("/enroll/confirm", response_model=MfaSessionResponse, summary="Activate the authenticator and sign in")
def enroll_confirm(body: MfaEnrollConfirmRequest, request: Request, response: Response):
    trace_id = uuid4()
    try:
        user, codes = mfa_service.enroll_confirm(
            challenge_token=body.challenge_token, code=body.code, client_key=_client_key(request))
    except AuthError as error:
        raise _denied(trace_id, "mfa_enroll_confirm", error)
    log_auth_event(trace_id=trace_id, action="mfa_enroll_confirm", decision="allow", user_id=user.user_id,
                   role=user.role, http_status=200, reason=f"Two-step verification activated, {len(codes)} recovery codes issued")
    log_auth_event(trace_id=trace_id, action="login", decision="allow", user_id=user.user_id, role=user.role,
                   http_status=200, reason="Signed in after enrolment")
    return _open_session(response, user, "enrolment", trace_id, recovery_codes_remaining=len(codes), recovery_codes=codes)


@mfa_router.get("/status", response_model=MfaStatusResponse, summary="Two-step verification status")
def status(response: Response, admin: AuthUser = Depends(require_admin)):
    enabled, remaining = mfa_service.status_for(admin.user_id)
    response.headers["Cache-Control"] = "no-store"
    return MfaStatusResponse(enabled=enabled, recovery_codes_remaining=remaining, trace_id=str(admin.trace_id))


@mfa_router.post("/recovery-codes", response_model=MfaRecoveryCodesResponse, summary="Replace the recovery codes")
def regenerate(body: MfaRecoveryRegenerateRequest, request: Request, response: Response,
               admin: AuthUser = Depends(require_admin)):
    try:
        codes = mfa_service.regenerate_recovery_codes(
            user=admin, password=body.password, code=body.code, client_key=_client_key(request))
    except AuthError as error:
        raise _denied(admin.trace_id, "mfa_recovery_regenerate", error)
    response.headers["Cache-Control"] = "no-store"
    log_auth_event(trace_id=admin.trace_id, action="mfa_recovery_regenerate", decision="allow", user_id=admin.user_id,
                   role=admin.role, http_status=200, reason=f"{len(codes)} new recovery codes; old ones are void")
    return MfaRecoveryCodesResponse(recovery_codes=codes, trace_id=str(admin.trace_id))
