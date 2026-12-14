"""Saved answers and feedback. Every function takes the caller's user_id and filters on it in SQL, so a row that
belongs to someone else is indistinguishable from a row that does not exist."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import database

MAX_SAVED_LIST = 200
MAX_STATE_IDS = 50


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _saved_row(row) -> dict:
    return {
        "trace_id": row["trace_id"], "question": row["question"], "purpose": row["purpose"],
        "answer": row["answer"], "citations": json.loads(row["citations"]), "model": row["model"],
        "answered_at": row["answered_at"], "saved_at": row["saved_at"],
    }


def save_answer(user_id: str, trace_id: str) -> dict | None:
    """Copy the caller's own server-stored answer into their saved list. None when they have no such answer."""
    with database.get_connection() as c:
        existing = c.execute("SELECT * FROM saved_answers WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).fetchone()
        if existing:
            return _saved_row(existing)
        answer = c.execute("SELECT * FROM answers WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).fetchone()
        if answer is None:
            return None
        c.execute(
            """INSERT OR IGNORE INTO saved_answers (user_id, trace_id, question, purpose, answer, citations, model, answered_at, saved_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, trace_id, answer["question"], answer["purpose"], answer["answer"], answer["citations"],
             answer["model"], answer["created_at"], _now()),
        )
        row = c.execute("SELECT * FROM saved_answers WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).fetchone()
        return _saved_row(row)


def remove_saved(user_id: str, trace_id: str) -> bool:
    with database.get_connection() as c:
        return c.execute("DELETE FROM saved_answers WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).rowcount > 0


def list_saved(user_id: str) -> list[dict]:
    with database.get_connection() as c:
        rows = c.execute("SELECT * FROM saved_answers WHERE user_id = ? ORDER BY saved_at DESC LIMIT ?",
                         (user_id, MAX_SAVED_LIST)).fetchall()
    return [_saved_row(r) for r in rows]


def owns_answer(c, user_id: str, trace_id: str) -> bool:
    """The caller produced this answer (still stored, or kept as one of their saved snapshots)."""
    return (
        c.execute("SELECT 1 FROM answers WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).fetchone() is not None
        or c.execute("SELECT 1 FROM saved_answers WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).fetchone() is not None
    )


def set_feedback(user_id: str, trace_id: str, rating: str, comment: str | None) -> dict | None:
    """Create or update the caller's one rating for this answer. None when it is not their answer."""
    now = _now()
    with database.get_connection() as c:
        if not owns_answer(c, user_id, trace_id):
            return None
        c.execute(
            """INSERT INTO answer_feedback (user_id, trace_id, rating, comment, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, trace_id) DO UPDATE SET rating = excluded.rating, comment = excluded.comment,
                                                             updated_at = excluded.updated_at""",
            (user_id, trace_id, rating, comment, now, now),
        )
        row = c.execute("SELECT * FROM answer_feedback WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).fetchone()
    return {"trace_id": trace_id, "rating": row["rating"], "comment": row["comment"], "updated_at": row["updated_at"]}


def remove_feedback(user_id: str, trace_id: str) -> bool:
    with database.get_connection() as c:
        return c.execute("DELETE FROM answer_feedback WHERE user_id = ? AND trace_id = ?", (user_id, trace_id)).rowcount > 0


def states(user_id: str, trace_ids: list[str]) -> dict:
    """For the caller's own answers only: whether each is saved and how it was rated."""
    ids = list(dict.fromkeys(trace_ids))[:MAX_STATE_IDS]
    out = {i: {"saved": False, "rating": None, "comment": None} for i in ids}
    if not ids:
        return out
    marks = ",".join("?" for _ in ids)
    with database.get_connection() as c:
        for row in c.execute(f"SELECT trace_id FROM saved_answers WHERE user_id = ? AND trace_id IN ({marks})", (user_id, *ids)):
            out[row["trace_id"]]["saved"] = True
        for row in c.execute(f"SELECT trace_id, rating, comment FROM answer_feedback WHERE user_id = ? AND trace_id IN ({marks})",
                             (user_id, *ids)):
            out[row["trace_id"]].update(rating=row["rating"], comment=row["comment"])
    return out
