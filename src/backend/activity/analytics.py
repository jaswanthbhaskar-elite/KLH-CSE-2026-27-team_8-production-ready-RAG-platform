"""
Aggregate analytics for administrators, computed from the database only.

Honesty rules: nothing is estimated. A metric that cannot be known says so (`available: false` plus a reason),
which is different from a real zero. Query and feedback figures begin at `collection_started_at`; days before that
are reported as null, never as zero. No question, answer, user id or e-mail is ever returned.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import database

DAYS = 14
RECENT = 10
TOP = 8
COMMENT_CHARS = 200
ALL_SCOPES = "(all authorized scopes)"
NO_DATA_SINCE = "Collected from {since}; earlier activity was not recorded."


def collection_started_at(c) -> str | None:
    row = c.execute("SELECT value FROM activity_meta WHERE key = 'collection_started_at'").fetchone()
    return row["value"] if row else None


def _meta(c) -> dict:
    return {"collection_started_at": collection_started_at(c),
            "note": "Query and feedback figures count only activity from this date."}


def knowledge() -> dict:
    with database.get_connection() as c:
        total = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        by_scope = [{"scope": r[0], "documents": r[1]} for r in c.execute(
            "SELECT knowledge_scope, COUNT(*) FROM documents GROUP BY knowledge_scope ORDER BY COUNT(*) DESC, knowledge_scope")]
        by_status = [{"status": r[0], "documents": r[1]} for r in c.execute(
            "SELECT status, COUNT(*) FROM documents GROUP BY status ORDER BY COUNT(*) DESC")]
        chunks = c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        recent = [{"document_id": r["document_id"], "filename": r["original_filename"], "scope": r["knowledge_scope"],
                   "uploaded_at": r["uploaded_at"], "status": r["status"], "chunks": r["chunk_count"]}
                  for r in c.execute("SELECT * FROM documents ORDER BY uploaded_at DESC LIMIT ?", (RECENT,))]
    return {
        "total_documents": total, "documents_by_scope": by_scope,
        "indexed_chunks": {"available": True, "value": chunks,
                           "note": "Chunks stored in the database. Whether each scope's search index is current is shown on the Documents page."},
        "ingestion_status": {"available": True, "counts": by_status},
        "recent_documents": recent,
    }


def _daily(c, start_iso: str | None, today: date) -> list[dict]:
    first = today - timedelta(days=DAYS - 1)
    rows = {r["day"]: r for r in c.execute(
        """SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS total,
                  SUM(status = 'answered') AS answered, SUM(status = 'refused') AS refused,
                  SUM(status = 'needs_review') AS needs_review
           FROM query_events WHERE substr(created_at, 1, 10) >= ? GROUP BY day""", (first.isoformat(),))}
    began = start_iso[:10] if start_iso else None
    out = []
    for offset in range(DAYS):
        day = (first + timedelta(days=offset)).isoformat()
        if began is None or day < began:
            out.append({"date": day, "total": None, "answered": None, "refused": None, "needs_review": None})
            continue
        r = rows.get(day)
        out.append({"date": day, "total": r["total"] if r else 0, "answered": r["answered"] if r else 0,
                    "refused": r["refused"] if r else 0, "needs_review": r["needs_review"] if r else 0})
    return out


def queries(today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    with database.get_connection() as c:
        counts = {r[0]: r[1] for r in c.execute("SELECT status, COUNT(*) FROM query_events GROUP BY status")}
        by_reason = [{"reason": r[0], "count": r[1]} for r in c.execute(
            """SELECT COALESCE(error_code, CASE status WHEN 'refused' THEN 'access_denied' ELSE 'none' END) AS reason, COUNT(*)
               FROM query_events WHERE status != 'answered' GROUP BY reason ORDER BY COUNT(*) DESC""")]
        by_purpose = [{"purpose": r[0], "count": r[1]} for r in c.execute(
            "SELECT purpose, COUNT(*) FROM query_events GROUP BY purpose ORDER BY COUNT(*) DESC")]
        started = collection_started_at(c)
        daily = _daily(c, started, today)
        meta = _meta(c)
    answered, refused, review = counts.get("answered", 0), counts.get("refused", 0), counts.get("needs_review", 0)
    return {**meta, "total_queries": answered + refused + review, "answered": answered, "refused": refused,
            "needs_review": review, "not_answered_by_reason": by_reason, "by_purpose": by_purpose, "daily": daily,
            "reason_note": "access_denied = refused by purpose or scope rules; insufficient_context = documents did not support an answer."}


def feedback() -> dict:
    with database.get_connection() as c:
        counts = {r[0]: r[1] for r in c.execute("SELECT rating, COUNT(*) FROM answer_feedback GROUP BY rating")}
        recent = [{"rating": r["rating"], "comment": (r["comment"] or "")[:COMMENT_CHARS] or None, "updated_at": r["updated_at"]}
                  for r in c.execute("SELECT rating, comment, updated_at FROM answer_feedback ORDER BY updated_at DESC LIMIT ?", (RECENT,))]
        meta = _meta(c)
    up, down = counts.get("up", 0), counts.get("down", 0)
    total = up + down
    ratio = ({"available": True, "value": round(up / total, 4)} if total
             else {"available": False, "reason": "No feedback has been given yet."})
    return {**meta, "positive": up, "negative": down, "total": total, "positive_ratio": ratio, "recent": recent,
            "recent_note": "Feedback comments are written by users for administrators. No user is identified."}


def usage() -> dict:
    with database.get_connection() as c:
        scopes = [{"scope": r[0], "queries": r[1]} for r in c.execute(
            "SELECT je.value, COUNT(*) FROM query_events q, json_each(q.requested_scopes) je GROUP BY je.value")]
        all_scopes = c.execute("SELECT COUNT(*) FROM query_events WHERE requested_scopes = '[]'").fetchone()[0]
        if all_scopes:
            scopes.append({"scope": ALL_SCOPES, "queries": all_scopes})
        scopes.sort(key=lambda s: (-s["queries"], s["scope"]))
        docs = [{"document_id": r["document_id"], "filename": r["original_filename"], "scope": r["knowledge_scope"],
                 "times_cited": r["n"]} for r in c.execute(
            """SELECT je.value AS document_id, COUNT(*) AS n, d.original_filename, d.knowledge_scope
               FROM query_events q, json_each(q.cited_document_ids) je
               LEFT JOIN documents d ON d.document_id = je.value
               WHERE q.status = 'answered' GROUP BY je.value ORDER BY n DESC, je.value LIMIT ?""", (TOP,))]
        for d in docs:
            if d["filename"] is None:
                d["filename"], d["scope"] = "(deleted document)", None
        recent = [{"at": r["created_at"], "status": r["status"], "reason": r["error_code"], "purpose": r["purpose"],
                   "role": r["role"], "scopes": r["requested_scopes"]}
                  for r in c.execute("SELECT created_at, status, error_code, purpose, role, requested_scopes FROM query_events "
                                     "ORDER BY created_at DESC LIMIT ?", (RECENT,))]
        meta = _meta(c)
    import json
    for r in recent:
        r["scopes"] = json.loads(r["scopes"]) or [ALL_SCOPES]
    return {**meta, "top_scopes": scopes[:TOP], "top_documents": docs, "recent_activity": recent,
            "top_scopes_note": "Counts the scopes users asked to search (all authorized scopes when none were chosen).",
            "top_documents_note": "Counts answered queries whose citations include the document."}
