"""Glue between /query and the conversation store. Recording never raises and runs after the response is sent."""

from __future__ import annotations

import json
import logging

import database
from governance.access_control import ROLE_PERMISSIONS

from . import repository
from .context import contextualize

logger = logging.getLogger("knowledge_platform")


def effective_question(user_id: str, conversation_id: str, question: str) -> str | None:
    """The question to run through the pipeline for this conversation, or None when the caller does not own it.
    Raises repository.ConversationFull."""
    prepared = repository.prepare_turn(user_id, conversation_id)
    if prepared is None:
        return None
    _, earlier = prepared
    return contextualize(question, earlier)


def _body(response) -> dict | None:
    if response is None:
        return None
    if hasattr(response, "model_dump"):
        return response.model_dump(mode="json")
    raw = getattr(response, "body", None)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


def record_turn(user, conversation_id: str, request, response) -> None:
    """Save the question and what came back. Responses that were not an outcome of the question (HTTP errors such as
    429 'too many questions' or 503 'busy') are not saved: nothing was answered, and the person simply asks again."""
    try:
        if response is None:
            return
        if int(getattr(response, "status_code", 200)) >= 400:
            return
        body = _body(response)
        if not body:
            return
        repository.append_turn(
            user.user_id, conversation_id, question=request.question, purpose=request.purpose,
            scopes=sorted(set(request.knowledge_scope or [])), body=body,
        )
    except Exception as error:   # saving history must never affect the answer
        logger.warning("conversation recording failed (%s); the response was not affected", type(error).__name__)


def apply_role_policy(role: str, conversation: dict) -> dict:
    """Hide anything the account's CURRENT role may no longer see. A demoted or reassigned account must not be able to
    reopen an old answer that quotes documents of a collection it can no longer search."""
    allowed = set(ROLE_PERMISSIONS.get(role, []))
    document_ids = {
        c.get("document_id") for m in conversation["messages"] for c in m["citations"] if isinstance(c, dict) and c.get("document_id")
    }
    scope_of: dict[str, str] = {}
    if document_ids:
        marks = ",".join("?" for _ in document_ids)
        with database.get_connection() as c:
            for row in c.execute(f"SELECT document_id, knowledge_scope FROM documents WHERE document_id IN ({marks})", list(document_ids)):
                scope_of[row["document_id"]] = row["knowledge_scope"]
    messages = []
    for m in conversation["messages"]:
        blocked = m["role"] == "assistant" and any(
            scope_of.get(c.get("document_id")) not in (None, *allowed) for c in m["citations"] if isinstance(c, dict)
        )
        if blocked:
            m = {**m, "content": "This answer used documents your account can no longer access, so it is hidden.",
                 "citations": [], "redacted": True}
        else:
            m = {**m, "redacted": False}
        messages.append(m)
    return {**conversation, "messages": messages}
