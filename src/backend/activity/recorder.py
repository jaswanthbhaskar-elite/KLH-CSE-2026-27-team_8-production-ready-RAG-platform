"""
Records one metadata event per /query call (and the answer, when there is one).

`record_query_outcome` NEVER raises: any failure is logged and swallowed, so recording can never change,
delay beyond the database write, or break the response the user gets. It only reads the response that was
already built; it does not influence retrieval, grounding or generation.

Not recorded: requests that never reach the endpoint body (no session, 401/403, malformed body, 422), because
there is no verified account to attribute them to. Those are in the audit log.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import database

logger = logging.getLogger("knowledge_platform")

MAX_CITED_DOCUMENTS = 20
DEFAULT_RETENTION_DAYS = 30
_PURGE_EVERY_SECONDS = 3600
_last_purge: float | None = None


def retention_days() -> int:
    try:
        return max(1, int(os.environ.get("ANSWER_RETENTION_DAYS", DEFAULT_RETENTION_DAYS)))
    except ValueError:
        return DEFAULT_RETENTION_DAYS


def _as_dict(response) -> dict | None:
    """The body of whatever /query returned: a QueryResponse or a JSONResponse."""
    if response is None:
        return None
    if hasattr(response, "model_dump"):
        return response.model_dump(mode="json")
    body = getattr(response, "body", None)
    if body is not None:
        try:
            return json.loads(body)
        except (ValueError, TypeError):
            return None
    return None


def _http_status(response) -> int:
    return int(getattr(response, "status_code", 200)) if not hasattr(response, "model_dump") else 200


def build_event(user, request, response, *, failed: bool = False, now: str | None = None) -> tuple[dict, dict | None]:
    """Returns (event_row, answer_row or None). Pure; touches no database."""
    created = now or datetime.now(timezone.utc).isoformat()
    body = _as_dict(response) or {}
    if failed:
        status, code, http = "refused", "internal_error", 500
    else:
        status = body.get("status") if body.get("status") in ("answered", "refused", "needs_review") else "refused"
        code = body.get("error_code")
        http = _http_status(response)

    citations = body.get("citations") or []
    doc_ids: list[str] = []
    for citation in citations:
        document_id = citation.get("document_id") if isinstance(citation, dict) else None
        if isinstance(document_id, str) and document_id and document_id not in doc_ids:
            doc_ids.append(document_id)

    event = {
        "trace_id": str(user.trace_id), "user_id": user.user_id, "role": user.role, "purpose": request.purpose,
        "status": status, "error_code": code if isinstance(code, str) else None, "http_status": http,
        "requested_scopes": json.dumps(sorted(set(request.knowledge_scope or []))),
        "cited_document_ids": json.dumps(doc_ids[:MAX_CITED_DOCUMENTS]),
        "citation_count": len(citations), "created_at": created,
    }
    answer = None
    text = body.get("answer")
    if not failed and status == "answered" and http == 200 and isinstance(text, str) and text.strip():
        answer = {
            "trace_id": str(user.trace_id), "user_id": user.user_id, "question": request.question,
            "purpose": request.purpose, "answer": text, "citations": json.dumps(citations),
            "model": body.get("model"), "created_at": created,
        }
    return event, answer


def record_query_outcome(user, request, response, *, failed: bool = False) -> None:
    try:
        event, answer = build_event(user, request, response, failed=failed)
        with database.get_connection() as connection:
            connection.execute(
                """INSERT OR IGNORE INTO query_events (trace_id, user_id, role, purpose, status, error_code, http_status,
                       requested_scopes, cited_document_ids, citation_count, created_at)
                   VALUES (:trace_id, :user_id, :role, :purpose, :status, :error_code, :http_status,
                       :requested_scopes, :cited_document_ids, :citation_count, :created_at)""",
                event,
            )
            if answer is not None:
                connection.execute(
                    """INSERT OR IGNORE INTO answers (trace_id, user_id, question, purpose, answer, citations, model, created_at)
                       VALUES (:trace_id, :user_id, :question, :purpose, :answer, :citations, :model, :created_at)""",
                    answer,
                )
        _purge_old_answers()
    except Exception as error:   # recording must never affect the response
        logger.warning("activity recording failed (%s); the response was not affected", type(error).__name__)


def _purge_old_answers() -> None:
    """Delete unsaved answers older than the retention period. Saved answers are separate snapshots and stay."""
    global _last_purge
    now = time.monotonic()
    if _last_purge is not None and now - _last_purge < _PURGE_EVERY_SECONDS:
        return
    _last_purge = now
    cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days())).isoformat()
    with database.get_connection() as connection:
        connection.execute("DELETE FROM answers WHERE created_at < ?", (cutoff,))
