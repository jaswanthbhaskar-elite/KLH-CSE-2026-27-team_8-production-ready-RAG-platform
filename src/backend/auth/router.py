"""
Account endpoints.

POST /auth/register   create a PENDING account (no access yet)
POST /auth/login      verify credentials, set the session cookie
POST /auth/logout     end the session
GET  /auth/me         who am I (also used to restore a session after a page reload)

GET  /admin/users                      list accounts (admin)
POST /admin/users/{id}/approve         pending/rejected -> approved
POST /admin/users/{id}/reject          pending -> rejected
POST /admin/users/{id}/suspend         approved -> suspended
POST /admin/users/{id}/reinstate       suspended -> approved
"""

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from auth import config, mfa_service, repository, service, tokens
from auth.deps import AuthUser, current_user, require_admin
from auth.errors import AuthError
from auth.schemas import (
    DecisionRequest,
    LoginRequest,
    MessageResponse,
    MfaChallengeResponse,
    RegisterRequest,
    RegisterResponse,
    SessionResponse,
    UserDecisionResponse,
    UserListResponse,
    UserPublic,
)
from governance.audit import log_auth_event

auth_router = APIRouter(prefix="/auth", tags=["Authentication"])
admin_users_router = APIRouter(prefix="/admin/users", tags=["User management"])


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _public(user) -> UserPublic:
    return UserPublic(**user.public())


def _set_cookie(response: Response, session: service.Session) -> None:
    response.set_cookie(
        key=config.COOKIE_NAME,
        value=session.token,
        max_age=config.session_minutes() * 60,
        httponly=True,                      # JavaScript cannot read it
        secure=config.cookie_secure(),      # set AUTH_COOKIE_SECURE=1 behind HTTPS
        samesite=config.cookie_samesite(),
        path="/",
    )


# ---------------------------------------------------------------------------
# Public endpoints
# ---------------------------------------------------------------------------

@auth_router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=201,
    summary="Request an account",
    description="Creates an account with status `pending`. It cannot sign in until an administrator approves it. "
    "Only the roles `student` and `researcher` can be requested.",
)
def register(body: RegisterRequest, request: Request):
    trace_id = uuid4()
    try:
        user = service.register(
            full_name=body.full_name, email=body.email, password=body.password,
            requested_role=body.requested_role, client_key=_client_key(request),
        )
    except AuthError as error:
        log_auth_event(trace_id=trace_id, action="register", decision="reject",
                       email_fingerprint=service.email_fingerprint(body.email),
                       http_status=error.http_status, reason=error.error_code)
        error.trace_id = trace_id
        raise
    log_auth_event(trace_id=trace_id, action="register", decision="allow", user_id=user.user_id,
                   role=user.role, http_status=201, reason="Registered, waiting for approval")
    return RegisterResponse(
        status="pending",
        message="Registration received. An administrator must approve your account before you can sign in.",
        user=_public(user), trace_id=str(trace_id),
    )


@auth_router.post(
    "/login",
    response_model=SessionResponse | MfaChallengeResponse,
    summary="Sign in",
    description="Students and researchers: sets an HttpOnly session cookie. Only `approved` accounts can sign in; "
    "the error code tells the client whether the account is `account_pending`, `account_rejected` or "
    "`account_suspended`.\n\n"
    "Administrators: a correct password does NOT start a session. The response is `mfa_required` (or "
    "`mfa_enrollment_required` the first time) with a short-lived `challenge_token`, and no cookie is set. "
    "The session is created only by `/auth/mfa/verify` or `/auth/mfa/enroll/confirm`.",
)
def login(body: LoginRequest, request: Request, response: Response):
    trace_id = uuid4()
    fingerprint = service.email_fingerprint(body.email)
    try:
        user = service.authenticate(email=body.email, password=body.password, client_key=_client_key(request))
        if body.portal == "admin" and user.role != "admin":
            raise AuthError(403, "not_admin_account",
                            "This sign-in is for administrators. Use the student sign-in.")
    except AuthError as error:
        log_auth_event(trace_id=trace_id, action="login", decision="deny", email_fingerprint=fingerprint,
                       http_status=error.http_status, reason=error.error_code)
        error.trace_id = trace_id
        raise
    response.headers["Cache-Control"] = "no-store"
    if user.role == "admin":
        # Password was right, but an administrator gets NO session until two-step verification is done.
        token, kind, seconds = mfa_service.issue_challenge(user)
        log_auth_event(trace_id=trace_id, action="mfa_challenge", decision="allow", user_id=user.user_id,
                       role=user.role, http_status=200,
                       reason="Password accepted, code required" if kind == "verify"
                       else "Password accepted, authenticator not set up yet")
        return MfaChallengeResponse(
            status="mfa_required" if kind == "verify" else "mfa_enrollment_required",
            challenge_token=token, expires_in=seconds, trace_id=str(trace_id))
    session = service.start_session(user)
    _set_cookie(response, session)
    log_auth_event(trace_id=trace_id, action="login", decision="allow", user_id=user.user_id,
                   role=user.role, http_status=200, reason="Signed in")
    return SessionResponse(user=_public(repository.get_user(user.user_id)), csrf_token=session.csrf_token,
                           expires_at=session.expires_at, trace_id=str(trace_id))


# ---------------------------------------------------------------------------
# Signed-in endpoints
# ---------------------------------------------------------------------------

@auth_router.get("/me", response_model=SessionResponse, summary="Current account")
def me(response: Response, user: AuthUser = Depends(current_user)):
    session = repository.get_session(user.session_id)
    response.headers["Cache-Control"] = "no-store"
    return SessionResponse(
        user=_public(repository.get_user(user.user_id)),
        csrf_token=tokens.csrf_token_for(user.session_id),
        expires_at=session["expires_at"],
        trace_id=str(user.trace_id),
    )


@auth_router.post("/logout", response_model=MessageResponse, summary="Sign out")
def logout(response: Response, user: AuthUser = Depends(current_user)):
    service.end_session(user.session_id)
    response.delete_cookie(config.COOKIE_NAME, path="/")
    log_auth_event(trace_id=user.trace_id, action="logout", decision="allow", user_id=user.user_id,
                   role=user.role, http_status=200, reason="Signed out")
    return MessageResponse(status="signed_out", message="You have been signed out.", trace_id=str(user.trace_id))


# ---------------------------------------------------------------------------
# Administrator: user management
# ---------------------------------------------------------------------------

@admin_users_router.get("", response_model=UserListResponse, summary="List accounts")
def list_users(
    status: str | None = Query(default=None, pattern="^(pending|approved|rejected|suspended)$"),
    admin: AuthUser = Depends(require_admin),
):
    users = repository.list_users(status)
    log_auth_event(trace_id=admin.trace_id, action="list_users", decision="allow", user_id=admin.user_id,
                   role=admin.role, http_status=200, reason=f"{len(users)} account(s)")
    return UserListResponse(users=[_public(u) for u in users], total=len(users),
                            counts=repository.count_by_status(), trace_id=str(admin.trace_id))


def _decision(action: str):
    def endpoint(
        body: DecisionRequest | None = None,
        user_id: str = Path(min_length=1, max_length=64),
        admin: AuthUser = Depends(require_admin),
    ):
        try:
            updated = service.decide(action=action, target_user_id=user_id, admin_user_id=admin.user_id,
                                     reason=body.reason if body else None)
        except AuthError as error:
            log_auth_event(trace_id=admin.trace_id, action=action, decision="deny", user_id=admin.user_id,
                           role=admin.role, target_user_id=user_id, http_status=error.http_status,
                           reason=error.error_code)
            error.trace_id = admin.trace_id
            raise
        log_auth_event(trace_id=admin.trace_id, action=action, decision="allow", user_id=admin.user_id,
                       role=admin.role, target_user_id=user_id, http_status=200, reason=f"Now {updated.status}")
        return UserDecisionResponse(user=_public(updated), trace_id=str(admin.trace_id))

    endpoint.__name__ = f"{action}_user"
    return endpoint


for _action, _summary in {
    "approve": "Approve an account",
    "reject": "Reject a pending registration",
    "suspend": "Suspend an approved account",
    "reinstate": "Reinstate a suspended account",
}.items():
    admin_users_router.add_api_route(
        f"/{{user_id}}/{_action}", _decision(_action), methods=["POST"],
        response_model=UserDecisionResponse, summary=_summary,
    )
