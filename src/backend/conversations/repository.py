"""
Persistent conversations. Every function takes the caller's user_id and filters on it in SQL, so a conversation that
belongs to someone else is indistinguishable from one that does not exist (the router answers 404 for both).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import database

logger = logging.getLogger("knowledge_platform")

MAX_CONVERSATIONS_PER_USER = 200
MAX_MESSAGES_PER_CONVERSATION = 100
MAX_TITLE_CHARS = 120
AUTO_TITLE_CHARS = 60
DEFAULT_TITLE = "New chat"
MAX_PAGE = 100
EMPTY_CONVERSATION_GRACE = timedelta(hours=1)


class ConversationLimit(Exception):
    """The caller already has the maximum number of conversations."""


class ConversationFull(Exception):
    """The conversation already holds the maximum number of messages."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def auto_title(question: str) -> str:
    text = re.sub(r"\s+", " ", question).strip()
    if not text:
        return DEFAULT_TITLE
    return text if len(text) <= AUTO_TITLE_CHARS else text[: AUTO_TITLE_CHARS - 1].rstrip() + "…"


def _conversation(row) -> dict:
    return {
        "conversation_id": row["conversation_id"], "title": row["title"], "title_source": row["title_source"],
        "message_count": row["message_count"], "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def _message(row) -> dict:
    return {
        "message_id": row["message_id"], "seq": row["seq"], "role": row["role"], "content": row["content"],
        "status": row["status"], "error_code": row["error_code"], "purpose": row["purpose"],
        "scopes": json.loads(row["scopes"]), "citations": json.loads(row["citations"]), "model": row["model"],
        "trace_id": row["trace_id"], "created_at": row["created_at"],
    }


def create(user_id: str, title: str | None = None) -> dict:
    """Create an empty conversation. Raises ConversationLimit at the cap. Stale empty ones of the caller are tidied first."""
    now = datetime.now(timezone.utc)
    cutoff = (now - EMPTY_CONVERSATION_GRACE).isoformat()
    clean = re.sub(r"\s+", " ", title).strip()[:MAX_TITLE_CHARS] if title else ""
    conversation_id = str(uuid4())
    with database.get_connection() as c:
        c.execute("DELETE FROM conversations WHERE user_id = ? AND message_count = 0 AND created_at < ?", (user_id, cutoff))
        used = c.execute("SELECT COUNT(*) FROM conversations WHERE user_id = ?", (user_id,)).fetchone()[0]
        if used >= MAX_CONVERSATIONS_PER_USER:
            raise ConversationLimit()
        c.execute(
            """INSERT INTO conversations (conversation_id, user_id, title, title_source, message_count, created_at, updated_at)
               VALUES (?, ?, ?, ?, 0, ?, ?)""",
            (conversation_id, user_id, clean or DEFAULT_TITLE, "user" if clean else "auto", now.isoformat(), now.isoformat()),
        )
        row = c.execute("SELECT * FROM conversations WHERE conversation_id = ?", (conversation_id,)).fetchone()
    return _conversation(row)


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_for(user_id: str, query: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
    """The caller's conversations with at least one message, most recently active first. `query` matches titles and messages."""
    limit = max(1, min(limit, MAX_PAGE))
    offset = max(0, offset)
    where, args = "c.user_id = ? AND c.message_count > 0", [user_id]
    term = query.strip()
    if term:
        pattern = _like(term)
        where += (" AND (c.title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM conversation_messages m "
                  "WHERE m.conversation_id = c.conversation_id AND m.user_id = c.user_id AND m.content LIKE ? ESCAPE '\\'))")
        args += [pattern, pattern]
    with database.get_connection() as c:
        total = c.execute(f"SELECT COUNT(*) FROM conversations c WHERE {where}", args).fetchone()[0]
        rows = c.execute(
            f"SELECT c.* FROM conversations c WHERE {where} ORDER BY c.updated_at DESC, c.conversation_id LIMIT ? OFFSET ?",
            [*args, limit, offset],
        ).fetchall()
        items = []
        for row in rows:
            item = _conversation(row)
            if term:
                title_hit = term.lower() in row["title"].lower()
                item["matched"] = "title" if title_hit else "message"
            items.append(item)
    return items, total


def get(user_id: str, conversation_id: str) -> dict | None:
    with database.get_connection() as c:
        row = c.execute("SELECT * FROM conversations WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id)).fetchone()
        if row is None:
            return None
        messages = c.execute(
            "SELECT * FROM conversation_messages WHERE conversation_id = ? AND user_id = ? ORDER BY seq",
            (conversation_id, user_id),
        ).fetchall()
    return {**_conversation(row), "messages": [_message(m) for m in messages]}


def rename(user_id: str, conversation_id: str, title: str) -> dict | None:
    clean = re.sub(r"\s+", " ", title).strip()[:MAX_TITLE_CHARS]
    with database.get_connection() as c:
        changed = c.execute(
            "UPDATE conversations SET title = ?, title_source = 'user' WHERE conversation_id = ? AND user_id = ?",
            (clean, conversation_id, user_id),
        ).rowcount
        if not changed:
            return None
        row = c.execute("SELECT * FROM conversations WHERE conversation_id = ?", (conversation_id,)).fetchone()
    return _conversation(row)


def delete(user_id: str, conversation_id: str) -> bool:
    with database.get_connection() as c:
        c.execute("DELETE FROM conversation_messages WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id))
        return c.execute("DELETE FROM conversations WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id)).rowcount > 0


def delete_all(user_id: str) -> int:
    with database.get_connection() as c:
        c.execute("DELETE FROM conversation_messages WHERE user_id = ?", (user_id,))
        return c.execute("DELETE FROM conversations WHERE user_id = ?", (user_id,)).rowcount


def prepare_turn(user_id: str, conversation_id: str) -> tuple[dict, list[str]] | None:
    """For a new question: the caller's conversation and their earlier questions in it. None when it is not theirs.
    Raises ConversationFull when no more messages fit."""
    with database.get_connection() as c:
        row = c.execute("SELECT * FROM conversations WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id)).fetchone()
        if row is None:
            return None
        if row["message_count"] + 2 > MAX_MESSAGES_PER_CONVERSATION:
            raise ConversationFull()
        earlier = [
            r["content"] for r in c.execute(
                "SELECT content FROM conversation_messages WHERE conversation_id = ? AND user_id = ? AND role = 'user' "
                "ORDER BY seq DESC LIMIT 2", (conversation_id, user_id))
        ]
    return _conversation(row), list(reversed(earlier))


def append_turn(user_id: str, conversation_id: str, *, question: str, purpose: str, scopes: list[str], body: dict) -> bool:
    """Store a question and the response to it together, or neither. False when it is not the caller's conversation or it is full."""
    now = _now()
    status = body.get("status") if body.get("status") in ("answered", "refused", "needs_review") else "refused"
    text = body.get("answer") if status == "answered" and body.get("answer") else (body.get("refusal_reason") or "")
    with database.get_connection() as c:
        row = c.execute("SELECT * FROM conversations WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id)).fetchone()
        if row is None or row["message_count"] + 2 > MAX_MESSAGES_PER_CONVERSATION:
            return False
        seq = c.execute("SELECT COALESCE(MAX(seq), 0) FROM conversation_messages WHERE conversation_id = ?", (conversation_id,)).fetchone()[0]
        c.execute(
            """INSERT INTO conversation_messages (message_id, conversation_id, user_id, seq, role, content, purpose, scopes, created_at)
               VALUES (?, ?, ?, ?, 'user', ?, ?, ?, ?)""",
            (str(uuid4()), conversation_id, user_id, seq + 1, question, purpose, json.dumps(scopes), now),
        )
        c.execute(
            """INSERT INTO conversation_messages (message_id, conversation_id, user_id, seq, role, content, status, error_code,
                   purpose, scopes, citations, model, trace_id, created_at)
               VALUES (?, ?, ?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid4()), conversation_id, user_id, seq + 2, text, status, body.get("error_code"), purpose, json.dumps(scopes),
             json.dumps(body.get("citations") or []), body.get("model"), body.get("trace_id"), now),
        )
        title = auto_title(question) if row["title_source"] == "auto" and row["message_count"] == 0 else row["title"]
        c.execute("UPDATE conversations SET message_count = message_count + 2, updated_at = ?, title = ? WHERE conversation_id = ?",
                  (now, title, conversation_id))
    return True
