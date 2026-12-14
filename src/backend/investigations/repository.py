"""
Stored investigation reports. Every function takes the caller's user_id and filters on it in SQL, so another
administrator's report is indistinguishable from one that does not exist.

A run is stored as a DRAFT (saved = 0). Saving only flips a flag (and may set the title): the report text always
comes from the server's own run, never from a client, so saved evidence cannot be altered or invented through the API.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import database
from investigations import view

MAX_SAVED_PER_USER = 100
MAX_TITLE_CHARS = 120
DRAFT_LIFETIME = timedelta(hours=24)
MAX_PAGE = 100


class SavedLimit(Exception):
    pass


class RoundLimit(Exception):
    pass


class RoundConflict(Exception):
    pass


MAX_ROUNDS = 10


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_title(question: str) -> str:
    text = re.sub(r"\s+", " ", question).strip()
    return text if len(text) <= 80 else text[:79].rstrip() + "…"


def _clean_title(title: str | None, fallback: str) -> str:
    clean = re.sub(r"\s+", " ", title or "").strip()[:MAX_TITLE_CHARS]
    return clean or fallback


def _summary(row, rounds: int = 0) -> dict:
    return {"rounds": rounds,
        "investigation_id": row["investigation_id"], "title": row["title"], "question": row["question"],
        "scopes": json.loads(row["scopes"]), "saved": bool(row["saved"]), "outcome": row["outcome"],
        "counts": json.loads(row["counts"]), "model": row["model"], "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def create_draft(user_id: str, question: str, scopes: list[str], report: dict, title: str | None = None) -> dict:
    now = _now()
    investigation_id = str(uuid4())
    cutoff = (datetime.now(timezone.utc) - DRAFT_LIFETIME).isoformat()
    with database.get_connection() as c:
        c.execute("DELETE FROM investigations WHERE user_id = ? AND saved = 0 AND updated_at < ?", (user_id, cutoff))
        c.execute(
            """INSERT INTO investigations (investigation_id, user_id, title, question, scopes, saved, outcome, counts, model, report,
                   created_at, updated_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)""",
            (investigation_id, user_id, _clean_title(title, default_title(question)), question, json.dumps(scopes), report["outcome"],
             json.dumps(report["counts"]), report.get("model"), json.dumps(report), now, now))
        row = c.execute("SELECT * FROM investigations WHERE investigation_id = ?", (investigation_id,)).fetchone()
    return {**_summary(row), "report": report}


def _annotate(node, present: set) -> None:
    """Mark every evidence record with whether its source document still exists. Stored quotes are kept either way."""
    if isinstance(node, dict):
        if "document_id" in node and "quote" in node:
            node["source_available"] = node["document_id"] in present
        for value in node.values():
            _annotate(value, present)
    elif isinstance(node, list):
        for value in node:
            _annotate(value, present)


def _ids(node, found: set) -> None:
    if isinstance(node, dict):
        if "document_id" in node and "quote" in node:
            found.add(node["document_id"])
        for value in node.values():
            _ids(value, found)
    elif isinstance(node, list):
        for value in node:
            _ids(value, found)


def _rounds(c, investigation_id: str, user_id: str) -> list[dict]:
    out = []
    for r in c.execute("SELECT * FROM investigation_rounds WHERE investigation_id = ? AND user_id = ? ORDER BY round_no", (investigation_id, user_id)):
        data = json.loads(r["round"])
        out.append({**data, "round_no": r["round_no"], "created_at": r["created_at"]})
    return out


def _restore_passage_text(c, lists: list[list]) -> None:
    """
    Reports made before passage text was stored list their passages without it. Read it back from the document's own chunk,
    marked as such, so the page can show it. Only memory is changed: nothing is written to the stored report.
    """
    missing = [p for passages in lists for p in passages if isinstance(p, dict) and not p.get("text") and p.get("chunk_id")]
    if not missing:
        return
    ids = list({p["chunk_id"] for p in missing})
    found = {}
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        found.update({r["chunk_id"]: r["text"] for r in c.execute(f"SELECT chunk_id, text FROM chunks WHERE chunk_id IN ({','.join('?' for _ in part)})", part)})
    for p in missing:
        if p["chunk_id"] in found:
            p["text"], p["text_source"] = found[p["chunk_id"]], "current_document"


def get(user_id: str, investigation_id: str) -> dict | None:
    """The report as first made (never edited), every follow-up round, and the merged `current` view."""
    with database.get_connection() as c:
        row = c.execute("SELECT * FROM investigations WHERE investigation_id = ? AND user_id = ?", (investigation_id, user_id)).fetchone()
        if row is None:
            return None
        report = json.loads(row["report"])
        rounds = _rounds(c, investigation_id, user_id)
        _restore_passage_text(c, [report.get("passages", [])] + [r.get("passages", []) for r in rounds])
        current = view.merge(report, rounds)
        found: set = set()
        _ids([report, rounds], found)
        present = set()
        if found:
            marks = ",".join("?" for _ in found)
            present = {r["document_id"] for r in c.execute(f"SELECT document_id FROM documents WHERE document_id IN ({marks})", list(found))}
    # A document may have been deleted since the report was made. The stored quote stays, and the report says so.
    for part in (report, rounds, current):
        _annotate(part, present)
    return {**_summary(row, len(rounds)), "report": report, "rounds": rounds, "current": current}


def add_round(user_id: str, investigation_id: str, record: dict) -> int | None:
    """Store one follow-up round. None if the investigation is not the caller's. The original report is not touched."""
    now = _now()
    with database.get_connection() as c:
        row = c.execute("SELECT investigation_id FROM investigations WHERE investigation_id = ? AND user_id = ?", (investigation_id, user_id)).fetchone()
        if row is None:
            return None
        count = c.execute("SELECT COUNT(*) FROM investigation_rounds WHERE investigation_id = ?", (investigation_id,)).fetchone()[0]
        if count >= MAX_ROUNDS:
            raise RoundLimit()
        round_no = count + 1
        stored = {**record, "round_no": round_no, "created_at": now}
        try:
            c.execute(
                """INSERT INTO investigation_rounds (round_id, investigation_id, user_id, round_no, kind, question, outcome, round, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid4()), investigation_id, user_id, round_no, record["kind"], record["question"], record["outcome"], json.dumps(stored), now))
        except sqlite3.IntegrityError:
            raise RoundConflict() from None
        c.execute("UPDATE investigations SET updated_at = ? WHERE investigation_id = ?", (now, investigation_id))
    return round_no


def list_saved(user_id: str, query: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
    limit, offset = max(1, min(limit, MAX_PAGE)), max(0, offset)
    where, args = "user_id = ? AND saved = 1", [user_id]
    term = query.strip()
    if term:
        pattern = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where += " AND (title LIKE ? ESCAPE '\\' OR question LIKE ? ESCAPE '\\')"
        args += [pattern, pattern]
    with database.get_connection() as c:
        total = c.execute(f"SELECT COUNT(*) FROM investigations WHERE {where}", args).fetchone()[0]
        rows = c.execute(f"SELECT * FROM investigations WHERE {where} ORDER BY updated_at DESC, investigation_id LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
        counts = {r["investigation_id"]: r["n"] for r in c.execute(
            f"SELECT investigation_id, COUNT(*) AS n FROM investigation_rounds WHERE user_id = ? GROUP BY investigation_id", (user_id,))}
    return [_summary(r, counts.get(r["investigation_id"], 0)) for r in rows], total


def save(user_id: str, investigation_id: str, title: str | None = None) -> dict | None:
    with database.get_connection() as c:
        row = c.execute("SELECT * FROM investigations WHERE investigation_id = ? AND user_id = ?", (investigation_id, user_id)).fetchone()
        if row is None:
            return None
        if not row["saved"] and c.execute("SELECT COUNT(*) FROM investigations WHERE user_id = ? AND saved = 1", (user_id,)).fetchone()[0] >= MAX_SAVED_PER_USER:
            raise SavedLimit()
        c.execute("UPDATE investigations SET saved = 1, title = ?, updated_at = ? WHERE investigation_id = ?",
                  (_clean_title(title, row["title"]), _now(), investigation_id))
        row = c.execute("SELECT * FROM investigations WHERE investigation_id = ?", (investigation_id,)).fetchone()
        rounds = c.execute("SELECT COUNT(*) FROM investigation_rounds WHERE investigation_id = ?", (investigation_id,)).fetchone()[0]
    return _summary(row, rounds)


def delete(user_id: str, investigation_id: str) -> bool:
    with database.get_connection() as c:
        return c.execute("DELETE FROM investigations WHERE investigation_id = ? AND user_id = ?", (investigation_id, user_id)).rowcount > 0
