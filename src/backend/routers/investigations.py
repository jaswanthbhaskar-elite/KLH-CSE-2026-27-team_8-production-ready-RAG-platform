"""
Knowledge Investigation Mode. ADMINISTRATORS ONLY: every endpoint depends on require_admin, which checks the role in
the database on every request (and that the session passed two-step verification).

POST   /investigations/run          run an investigation over the chosen collections (returns a draft report)
GET    /investigations              your saved reports. ?q= searches titles and questions
GET    /investigations/{id}         one report
POST   /investigations/{id}/save    keep a draft (optionally with a title)
POST   /investigations/{id}/follow-up  continue it: search again, expand collections, re-evaluate findings (a new round)
DELETE /investigations/{id}         delete a report

The report is made and stored by the server. Nothing in it comes from the client except the question and the
collections, so evidence cannot be supplied or edited through the API. Another administrator's report is "not found".
"""

import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, StringConstraints, field_validator

from auth.deps import AuthUser, require_admin
from auth.errors import AuthError
from governance.audit import log_decision
from investigations import analysis, followup, repository
from llm import config as llm_config
from llm.limits import GenerationBusy
from llm.runtime import get_generation_gate, get_query_limiter

logger = logging.getLogger("knowledge_platform")
router = APIRouter(prefix="/investigations", tags=["Investigations"])


class RunRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=analysis.MAX_QUESTION_CHARS)]
    scopes: list[Annotated[str, StringConstraints(min_length=1, max_length=64)]] = Field(min_length=1, max_length=analysis.MAX_SCOPES)
    title: str | None = Field(default=None, max_length=repository.MAX_TITLE_CHARS)
    mode: Literal["fast", "comprehensive"] = "fast"

    @field_validator("scopes")
    @classmethod
    def unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class FollowUpRequest(BaseModel):
    """Only a question, collections and a pointer to a finding. Claims, citations and evidence are never accepted from the client."""
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=analysis.MAX_QUESTION_CHARS)] | None = None
    scopes: list[Annotated[str, StringConstraints(min_length=1, max_length=64)]] | None = Field(default=None, min_length=1, max_length=analysis.MAX_SCOPES)
    finding_id: Annotated[str, StringConstraints(pattern=r"^F\d{1,4}$")] | None = None
    focus: Annotated[str, StringConstraints(max_length=24)] | None = None


class SaveRequest(BaseModel):
    title: str | None = Field(default=None, max_length=repository.MAX_TITLE_CHARS)


def not_found() -> AuthError:
    return AuthError(404, "investigation_not_found", "No investigation of yours was found for that ID.")


@router.post("/run", summary="Run an investigation")
def run(body: RunRequest, user: AuthUser = Depends(require_admin)):
    wait = get_query_limiter().check(user.user_id, llm_config.query_rate_limit(), llm_config.query_rate_window())
    if wait:
        raise AuthError(429, "rate_limited", f"Too many requests in a short time. Try again in {wait} seconds.", status="refused", headers={"Retry-After": str(wait)})
    audit = dict(trace_id=user.trace_id, user_id=user.user_id, role=user.role, purpose="research",
                 requested_scope=body.scopes, question_length=len(body.question))
    try:
        with get_generation_gate().slot():
            report = analysis.investigate(body.question, body.scopes, mode=body.mode)
    except GenerationBusy:
        raise AuthError(503, "server_busy", "The language model is busy with other requests. Try again in a few seconds.",
                        status="needs_review", headers={"Retry-After": str(llm_config.BUSY_RETRY_AFTER_SECONDS)})
    except analysis.InvestigationError as error:
        log_decision(decision="error", stage="investigation", reason=error.code, response_status="needs_review", **audit)
        raise AuthError(error.http_status, error.code, error.reason, status="needs_review")
    log_decision(decision="allow", stage="investigation", reason=f"outcome={report['outcome']}", response_status="answered",
                 context={"findings": report["counts"]["findings"], "claims": report["counts"]["claims"]}, **audit)
    draft = repository.create_draft(user.user_id, body.question, body.scopes, report, body.title)
    return {"investigation": repository.get(user.user_id, draft["investigation_id"]), "trace_id": str(user.trace_id)}


@router.post("/{investigation_id}/follow-up", summary="Continue an investigation")
def follow_up(body: FollowUpRequest, investigation_id: UUID = Path(...), user: AuthUser = Depends(require_admin)):
    found = repository.get(user.user_id, str(investigation_id))
    if found is None:
        raise not_found()                                      # not yours, or it does not exist: the same answer, before any work
    if len(found["rounds"]) >= repository.MAX_ROUNDS:
        raise AuthError(409, "round_limit", f"This investigation already has {repository.MAX_ROUNDS} follow-ups, which is the maximum. Start a new investigation.")
    wait = get_query_limiter().check(user.user_id, llm_config.query_rate_limit(), llm_config.query_rate_window())
    if wait:
        raise AuthError(429, "rate_limited", f"Too many requests in a short time. Try again in {wait} seconds.", status="refused", headers={"Retry-After": str(wait)})
    scopes = list(dict.fromkeys(body.scopes)) if body.scopes else None
    audit = dict(trace_id=user.trace_id, user_id=user.user_id, role=user.role, purpose="research",
                 requested_scope=scopes or found["scopes"], question_length=len(body.question or ""))
    try:
        with get_generation_gate().slot():
            record = followup.run(found, question=body.question, scopes=scopes, finding_id=body.finding_id, focus=body.focus)
    except GenerationBusy:
        raise AuthError(503, "server_busy", "The language model is busy with other requests. Try again in a few seconds.",
                        status="needs_review", headers={"Retry-After": str(llm_config.BUSY_RETRY_AFTER_SECONDS)})
    except analysis.InvestigationError as error:
        log_decision(decision="error", stage="investigation_follow_up", reason=error.code, response_status="needs_review", **audit)
        raise AuthError(error.http_status, error.code, error.reason, status="needs_review")
    try:
        round_no = repository.add_round(user.user_id, str(investigation_id), record)
    except repository.RoundLimit:
        raise AuthError(409, "round_limit", f"This investigation already has {repository.MAX_ROUNDS} follow-ups, which is the maximum.")
    except repository.RoundConflict:
        raise AuthError(409, "round_conflict", "Another follow-up was saved at the same time. Reload the investigation and try again.")
    if round_no is None:
        raise not_found()
    log_decision(decision="allow", stage="investigation_follow_up", reason=f"kind={record['kind']} outcome={record['outcome']}", response_status="answered",
                 context={"round": round_no, "new_claims": len(record["claims"]), "changed": len(record["conclusions_changed"])}, **audit)
    return {"investigation": repository.get(user.user_id, str(investigation_id)), "round_no": round_no, "trace_id": str(user.trace_id)}


@router.get("", summary="Your saved investigations")
def list_saved(q: str = Query("", max_length=100), limit: int = Query(50, ge=1, le=repository.MAX_PAGE), offset: int = Query(0, ge=0),
               user: AuthUser = Depends(require_admin)):
    items, total = repository.list_saved(user.user_id, q, limit, offset)
    return {"investigations": items, "total": total, "trace_id": str(user.trace_id)}


@router.get("/{investigation_id}", summary="One investigation report")
def read(investigation_id: UUID = Path(...), user: AuthUser = Depends(require_admin)):
    found = repository.get(user.user_id, str(investigation_id))
    if found is None:
        raise not_found()
    return {"investigation": found, "trace_id": str(user.trace_id)}


@router.post("/{investigation_id}/save", summary="Save a report")
def save(body: SaveRequest | None = None, investigation_id: UUID = Path(...), user: AuthUser = Depends(require_admin)):
    try:
        saved = repository.save(user.user_id, str(investigation_id), body.title if body else None)
    except repository.SavedLimit:
        raise AuthError(409, "investigation_limit", f"You have {repository.MAX_SAVED_PER_USER} saved investigations, which is the maximum. Delete some to save more.")
    if saved is None:
        raise not_found()
    return {"investigation": saved, "trace_id": str(user.trace_id)}


@router.delete("/{investigation_id}", summary="Delete a report")
def remove(investigation_id: UUID = Path(...), user: AuthUser = Depends(require_admin)):
    if not repository.delete(user.user_id, str(investigation_id)):
        raise not_found()
    return {"deleted": True, "trace_id": str(user.trace_id)}
