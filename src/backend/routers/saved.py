"""
Saved answers and feedback for the signed-in account.

POST   /answers/{trace_id}/save      save one of your own answers (idempotent)
DELETE /answers/{trace_id}/save      remove it from your saved list
GET    /saved-answers                your saved answers, newest first
PUT    /answers/{trace_id}/feedback  rate an answer (create or change your rating)
DELETE /answers/{trace_id}/feedback  take your rating back
GET    /answers/status               saved/rating state for some of your answers

Only answers with status "answered" are stored, and only the server's own copy can be saved, so a client cannot
invent saved content. Every operation filters on the caller's account; someone else's answer is "not found".
Feedback is stored separately from the grounding decision and holds no question or answer text.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, field_validator

from activity import repository
from auth.deps import AuthUser, current_user
from auth.errors import AuthError

router = APIRouter(tags=["Saved answers and feedback"])

def _not_found() -> AuthError:
    return AuthError(404, "answer_not_found", "No answer of yours was found for that ID. Only answered responses can be saved or rated.")


class FeedbackRequest(BaseModel):
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=500)

    @field_validator("comment", mode="before")
    @classmethod
    def clean(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


@router.post("/answers/{trace_id}/save", summary="Save one of your answers")
def save(trace_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    saved = repository.save_answer(user.user_id, str(trace_id))
    if saved is None:
        raise _not_found()
    return {"saved": True, "answer": saved, "trace_id": str(user.trace_id)}


@router.delete("/answers/{trace_id}/save", summary="Remove a saved answer")
def unsave(trace_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    if not repository.remove_saved(user.user_id, str(trace_id)):
        raise _not_found()
    return {"saved": False, "trace_id": str(user.trace_id)}


@router.get("/saved-answers", summary="Your saved answers")
def list_saved(user: AuthUser = Depends(current_user)):
    answers = repository.list_saved(user.user_id)
    return {"answers": answers, "total": len(answers), "trace_id": str(user.trace_id)}


@router.get("/answers/status", summary="Saved and rating state for your answers")
def answer_status(ids: str = Query("", max_length=2000), user: AuthUser = Depends(current_user)):
    wanted = []
    for part in ids.split(","):
        try:
            wanted.append(str(UUID(part.strip())))
        except ValueError:
            continue
    return {"states": repository.states(user.user_id, wanted), "trace_id": str(user.trace_id)}


@router.put("/answers/{trace_id}/feedback", summary="Rate an answer")
def put_feedback(body: FeedbackRequest, trace_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    saved = repository.set_feedback(user.user_id, str(trace_id), body.rating, body.comment)
    if saved is None:
        raise _not_found()
    return {"feedback": saved, "trace_id": str(user.trace_id)}


@router.delete("/answers/{trace_id}/feedback", summary="Take your rating back")
def delete_feedback(trace_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    if not repository.remove_feedback(user.user_id, str(trace_id)):
        raise _not_found()
    return {"feedback": None, "trace_id": str(user.trace_id)}
