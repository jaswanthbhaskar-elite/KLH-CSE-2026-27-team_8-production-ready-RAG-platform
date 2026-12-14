"""
Persistent conversations for the signed-in account.

POST   /conversations              start a conversation (optionally with a title)
GET    /conversations              your conversations, most recent first. ?q= searches titles and messages
GET    /conversations/{id}         one conversation with all its messages
PATCH  /conversations/{id}         rename it
DELETE /conversations/{id}         delete it and its messages
DELETE /conversations              delete all of your conversations

Questions are added by sending `conversation_id` with POST /query; the server saves the question and its answer.
Every operation filters on the caller's account. Someone else's conversation is "not found", the same as one that does
not exist, so IDs cannot be probed. Administrators have no access to other people's conversations.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, field_validator

from auth.deps import AuthUser, current_user
from auth.errors import AuthError
from conversations import repository
from conversations.service import apply_role_policy

router = APIRouter(tags=["Conversations"])


def not_found() -> AuthError:
    return AuthError(404, "conversation_not_found", "No conversation of yours was found for that ID.")


class CreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=repository.MAX_TITLE_CHARS)


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=repository.MAX_TITLE_CHARS)

    @field_validator("title")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The title cannot be blank.")
        return value


@router.post("/conversations", status_code=201, summary="Start a conversation")
def create(body: CreateRequest | None = None, user: AuthUser = Depends(current_user)):
    try:
        conversation = repository.create(user.user_id, body.title if body else None)
    except repository.ConversationLimit:
        raise AuthError(
            409, "conversation_limit",
            f"You have {repository.MAX_CONVERSATIONS_PER_USER} conversations, which is the maximum. Delete some to start a new one.",
        )
    return {"conversation": conversation, "trace_id": str(user.trace_id)}


@router.get("/conversations", summary="Your conversations")
def list_conversations(
    q: str = Query("", max_length=100), limit: int = Query(50, ge=1, le=repository.MAX_PAGE), offset: int = Query(0, ge=0),
    user: AuthUser = Depends(current_user),
):
    items, total = repository.list_for(user.user_id, q, limit, offset)
    return {"conversations": items, "total": total, "query": q.strip(), "trace_id": str(user.trace_id)}


@router.get("/conversations/{conversation_id}", summary="One conversation with its messages")
def read(conversation_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    conversation = repository.get(user.user_id, str(conversation_id))
    if conversation is None:
        raise not_found()
    return {"conversation": apply_role_policy(user.role, conversation), "trace_id": str(user.trace_id)}


@router.patch("/conversations/{conversation_id}", summary="Rename a conversation")
def rename(body: RenameRequest, conversation_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    conversation = repository.rename(user.user_id, str(conversation_id), body.title)
    if conversation is None:
        raise not_found()
    return {"conversation": conversation, "trace_id": str(user.trace_id)}


@router.delete("/conversations/{conversation_id}", summary="Delete a conversation")
def remove(conversation_id: UUID = Path(...), user: AuthUser = Depends(current_user)):
    if not repository.delete(user.user_id, str(conversation_id)):
        raise not_found()
    return {"deleted": True, "trace_id": str(user.trace_id)}


@router.delete("/conversations", summary="Delete all of your conversations")
def remove_all(user: AuthUser = Depends(current_user)):
    return {"deleted": repository.delete_all(user.user_id), "trace_id": str(user.trace_id)}
