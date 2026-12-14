"""
Student records, notifications, attendance suggestions and settings.

Ownership rules (enforced in SQL, never by trusting the client):
  * a student account reaches only the notifications of the student record linked to ITS OWN user_id; another student's notification is "not found";
  * the recipient of a notification is always a student_id the server looks up, never an account id taken from the request;
  * suggestions are created by the server from its own student rows; approving one copies the server's stored text, so a client cannot supply content.
"""

from __future__ import annotations

import math
import os
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

import database
from alerts.demo_data import DEMO_STUDENTS, RENAMES

CATEGORIES = ("attendance", "assignments", "examinations", "academic_performance", "timetable", "general")
PRIORITIES = ("low", "medium", "high")
DEFAULT_ATTENDANCE_THRESHOLD = 75.0
LOW_INTERNAL_MARKS_PCT = 40.0
CREDIT_WARNING_RATIO = 0.8
MAX_RECIPIENTS = 50
MAX_TITLE = 120
MAX_MESSAGE = 1000
MAX_PAGE = 100
SENDER_FALLBACK = "KLH Administration"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------- settings

def get_threshold() -> float:
    with database.get_connection() as c:
        row = c.execute("SELECT value FROM alert_settings WHERE key = 'attendance_threshold'").fetchone()
    if row:
        try:
            return float(row["value"])
        except ValueError:
            pass
    try:
        return float(os.environ.get("ATTENDANCE_ALERT_THRESHOLD", DEFAULT_ATTENDANCE_THRESHOLD))
    except ValueError:
        return DEFAULT_ATTENDANCE_THRESHOLD


def set_threshold(value: float, admin_id: str) -> float:
    with database.get_connection() as c:
        c.execute("INSERT INTO alert_settings (key, value, updated_by, updated_at) VALUES ('attendance_threshold', ?, ?, ?) "
                  "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by, updated_at = excluded.updated_at",
                  (repr(float(value)), admin_id, _now()))
    return float(value)


# ---------------------------------------------------------------------------- students

def ensure_demo_students(c: sqlite3.Connection) -> None:
    """Adds the ten synthetic records that are missing. INSERT OR IGNORE: an existing row (even an edited or linked one) is never touched."""
    now = _now()
    c.executemany(
        "INSERT OR IGNORE INTO students (student_id, full_name, email, program, section, year_of_study, attendance_pct, overdue_assignments, exam_registration, "
        "internal_marks_pct, marks_note, timetable_note, credits_earned, credits_required, is_synthetic, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        [(sid, name, f"{sid.lower()}@demo.klh.example", prog, sec, yr, att, od, reg, im, mn, tn, ce, cr, now)
         for sid, name, prog, sec, yr, att, od, reg, im, mn, tn, ce, cr in DEMO_STUDENTS])
    for sid, old, new in RENAMES:                                   # only the name, only while it is still the old one; nothing else about the record changes
        c.execute("UPDATE students SET full_name = ? WHERE student_id = ? AND full_name = ?", (new, sid, old))


def flags_for(row, threshold: float) -> list[dict]:
    """The academic alerts a record shows, derived from its own numbers. Used for display and to decide what to suggest."""
    out = []
    if row["attendance_pct"] < threshold:
        out.append({"category": "attendance", "label": f"Attendance {row['attendance_pct']:g}% is below {threshold:g}%"})
    if row["overdue_assignments"] > 0:
        out.append({"category": "assignments", "label": f"{row['overdue_assignments']} overdue assignment(s)"})
    if row["exam_registration"] == "pending":
        out.append({"category": "examinations", "label": "Exam registration pending"})
    if row["marks_note"]:
        out.append({"category": "academic_performance", "label": "New marks published"})
    if row["internal_marks_pct"] < LOW_INTERNAL_MARKS_PCT:
        out.append({"category": "academic_performance", "label": f"Internal marks {row['internal_marks_pct']:g}% (below {LOW_INTERNAL_MARKS_PCT:g}%)"})
    if row["timetable_note"]:
        out.append({"category": "timetable", "label": "Timetable change"})
    if row["credits_required"] and row["credits_earned"] < CREDIT_WARNING_RATIO * row["credits_required"]:
        out.append({"category": "academic_performance", "label": f"Credit warning: {row['credits_earned']} of {row['credits_required']} earned"})
    return out


def _student(row, threshold: float, counts: dict | None = None) -> dict:
    counts = counts or {}
    return {
        "student_id": row["student_id"], "full_name": row["full_name"], "email": row["email"], "program": row["program"], "section": row["section"],
        "year_of_study": row["year_of_study"], "attendance_pct": row["attendance_pct"], "overdue_assignments": row["overdue_assignments"],
        "exam_registration": row["exam_registration"], "internal_marks_pct": row["internal_marks_pct"], "marks_note": row["marks_note"],
        "timetable_note": row["timetable_note"], "credits_earned": row["credits_earned"], "credits_required": row["credits_required"],
        "is_synthetic": bool(row["is_synthetic"]), "linked": row["user_id"] is not None, "linked_email": row["linked_email"] if "linked_email" in row.keys() else None,
        "flags": flags_for(row, threshold), "unread": counts.get(row["student_id"], 0),
    }


def list_students() -> list[dict]:
    threshold = get_threshold()
    with database.get_connection() as c:
        ensure_demo_students(c)
        rows = c.execute("SELECT s.*, u.email AS linked_email FROM students s LEFT JOIN users u ON u.user_id = s.user_id ORDER BY s.student_id").fetchall()
        counts = {r["student_id"]: r["n"] for r in c.execute("SELECT student_id, COUNT(*) n FROM notifications WHERE read_at IS NULL GROUP BY student_id")}
    return [_student(r, threshold, counts) for r in rows]


def get_student(student_id: str) -> dict | None:
    return next((s for s in list_students() if s["student_id"] == student_id), None)


class LinkError(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def link_student(student_id: str, email: str | None) -> dict | None:
    """Links a record to an approved STUDENT account by email (or unlinks with None). One account per record, one record per account."""
    with database.get_connection() as c:
        ensure_demo_students(c)
        if c.execute("SELECT 1 FROM students WHERE student_id = ?", (student_id,)).fetchone() is None:
            return None
        user_id = None
        if email:
            u = c.execute("SELECT user_id, role, status FROM users WHERE lower(email) = lower(?)", (email,)).fetchone()
            if u is None:
                raise LinkError("account_not_found", "No account has that email address.")
            if u["role"] != "student" or u["status"] != "approved":
                raise LinkError("not_a_student_account", "Only an approved student account can be linked to a student record.")
            taken = c.execute("SELECT student_id FROM students WHERE user_id = ? AND student_id != ?", (u["user_id"], student_id)).fetchone()
            if taken:
                raise LinkError("account_already_linked", f"That account is already linked to {taken['student_id']}.")
            user_id = u["user_id"]
        c.execute("UPDATE students SET user_id = ? WHERE student_id = ?", (user_id, student_id))
    return get_student(student_id)


def student_for_account(user_id: str) -> dict | None:
    with database.get_connection() as c:
        ensure_demo_students(c)
        row = c.execute("SELECT student_id, full_name FROM students WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------- notifications

def _notification(row) -> dict:
    return {
        "notification_id": row["notification_id"], "category": row["category"], "priority": row["priority"], "title": row["title"], "message": row["message"],
        "sender_name": row["sender_name"], "source": row["source"], "created_at": row["created_at"], "read_at": row["read_at"], "read": row["read_at"] is not None,
    }


def create_notifications(student_ids: list[str], category: str, priority: str, title: str, message: str, sender_id: str, sender_name: str, source: str = "manual") -> list[str] | None:
    """Creates one notification per student. Returns None if any student_id does not exist (nothing is created then)."""
    ids = list(dict.fromkeys(student_ids))
    with database.get_connection() as c:
        ensure_demo_students(c)
        known = {r["student_id"] for r in c.execute(f"SELECT student_id FROM students WHERE student_id IN ({','.join('?' * len(ids))})", ids)}
        if known != set(ids):
            return None
        made, now = [], _now()
        for sid in ids:
            nid = str(uuid4())
            c.execute("INSERT INTO notifications (notification_id, student_id, category, priority, title, message, sender_user_id, sender_name, source, created_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (nid, sid, category, priority, title, message, sender_id, sender_name or SENDER_FALLBACK, source, now))
            made.append(nid)
    return made


def list_sent(limit: int = 50) -> list[dict]:
    with database.get_connection() as c:
        rows = c.execute("SELECT n.*, s.full_name AS student_name FROM notifications n JOIN students s ON s.student_id = n.student_id ORDER BY n.created_at DESC, n.notification_id LIMIT ?",
                         (max(1, min(limit, 200)),)).fetchall()
    return [{**_notification(r), "student_id": r["student_id"], "student_name": r["student_name"]} for r in rows]


def list_for_student(user_id: str, status: str = "all", limit: int = 50, offset: int = 0) -> dict:
    """Only rows of the record linked to `user_id`. Unlinked accounts have none."""
    where = {"all": "", "unread": " AND n.read_at IS NULL", "read": " AND n.read_at IS NOT NULL"}[status]
    limit, offset = max(1, min(limit, MAX_PAGE)), max(0, offset)
    with database.get_connection() as c:
        ensure_demo_students(c)
        base = "FROM notifications n JOIN students s ON s.student_id = n.student_id WHERE s.user_id = ?"
        rows = c.execute(f"SELECT n.* {base}{where} ORDER BY n.created_at DESC, n.notification_id LIMIT ? OFFSET ?", (user_id, limit, offset)).fetchall()
        counts = c.execute(f"SELECT COUNT(*) total, SUM(n.read_at IS NULL) unread {base}", (user_id,)).fetchone()
        linked = c.execute("SELECT 1 FROM students WHERE user_id = ?", (user_id,)).fetchone() is not None
        matching = c.execute(f"SELECT COUNT(*) n {base}{where}", (user_id,)).fetchone()["n"]
    return {"notifications": [_notification(r) for r in rows], "total": counts["total"] or 0, "unread": counts["unread"] or 0, "matching": matching, "linked": linked}


def unread_count(user_id: str) -> int:
    with database.get_connection() as c:
        return c.execute("SELECT COUNT(*) n FROM notifications n JOIN students s ON s.student_id = n.student_id WHERE s.user_id = ? AND n.read_at IS NULL", (user_id,)).fetchone()["n"]


def mark_read(user_id: str, notification_id: str) -> dict | None:
    with database.get_connection() as c:
        row = c.execute("SELECT n.* FROM notifications n JOIN students s ON s.student_id = n.student_id WHERE s.user_id = ? AND n.notification_id = ?", (user_id, notification_id)).fetchone()
        if row is None:
            return None
        if row["read_at"] is None:
            c.execute("UPDATE notifications SET read_at = ? WHERE notification_id = ?", (_now(), notification_id))
        row = c.execute("SELECT * FROM notifications WHERE notification_id = ?", (notification_id,)).fetchone()
    return _notification(row)


def mark_all_read(user_id: str) -> int:
    with database.get_connection() as c:
        cur = c.execute("UPDATE notifications SET read_at = ? WHERE read_at IS NULL AND student_id IN (SELECT student_id FROM students WHERE user_id = ?)", (_now(), user_id))
        return cur.rowcount


# ---------------------------------------------------------------------------- attendance suggestions

def _attendance_text(row, threshold: float) -> tuple[str, str, str]:
    pct = row["attendance_pct"]
    gap = threshold - pct
    title = f"Low attendance: {pct:g}%"
    message = (f"Hello {row['full_name'].split()[0]}, your attendance is {pct:g}%, which is below the required {threshold:g}%. "
               f"Please attend your upcoming classes and speak to your faculty advisor about how to recover the {gap:g} percentage point(s) you are short.")
    return title, message, "high" if gap >= 10 else "medium"


def refresh_suggestions() -> list[dict]:
    """Creates a pending suggestion for each student below the threshold who has no suggestion for this exact (student, attendance, threshold) yet; returns the pending ones."""
    threshold = get_threshold()
    with database.get_connection() as c:
        ensure_demo_students(c)
        for row in c.execute("SELECT * FROM students WHERE attendance_pct < ? ORDER BY student_id", (threshold,)).fetchall():
            title, message, priority = _attendance_text(row, threshold)
            key = f"attendance:{row['student_id']}:{row['attendance_pct']:g}:{threshold:g}"
            c.execute("UPDATE alert_suggestions SET title = ?, message = ?, priority = ? WHERE suggestion_key = ? AND status = 'pending'", (title, message, priority, key))     # an unsent suggestion always shows the current name
            c.execute("INSERT OR IGNORE INTO alert_suggestions (suggestion_id, suggestion_key, student_id, category, priority, title, message, attendance_pct, threshold_pct, created_at) "
                      "VALUES (?, ?, ?, 'attendance', ?, ?, ?, ?, ?, ?)", (str(uuid4()), key, row["student_id"], priority, title, message, row["attendance_pct"], threshold, _now()))
        rows = c.execute("SELECT g.*, s.full_name AS student_name FROM alert_suggestions g JOIN students s ON s.student_id = g.student_id "
                         "WHERE g.status = 'pending' AND g.threshold_pct = ? AND g.attendance_pct < ? AND g.attendance_pct = s.attendance_pct ORDER BY g.student_id", (threshold, threshold)).fetchall()
    return [{k: r[k] for k in ("suggestion_id", "student_id", "student_name", "category", "priority", "title", "message", "attendance_pct", "threshold_pct", "status", "created_at")} for r in rows]


def decide_suggestions(ids: list[str], approve: bool, admin_id: str, admin_name: str) -> dict | None:
    """Approve (sends the server's own stored text) or dismiss pending suggestions. None if an id is unknown or no longer pending; nothing changes then."""
    ids = list(dict.fromkeys(ids))
    with database.get_connection() as c:
        rows = c.execute(f"SELECT * FROM alert_suggestions WHERE suggestion_id IN ({','.join('?' * len(ids))})", ids).fetchall()
        if len(rows) != len(ids) or any(r["status"] != "pending" for r in rows):
            return None
        now, sent = _now(), []
        for r in rows:
            if approve:
                nid = str(uuid4())
                c.execute("INSERT INTO notifications (notification_id, student_id, category, priority, title, message, sender_user_id, sender_name, source, created_at) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'attendance_suggestion', ?)", (nid, r["student_id"], r["category"], r["priority"], r["title"], r["message"], admin_id, admin_name or SENDER_FALLBACK, now))
                sent.append(nid)
            c.execute("UPDATE alert_suggestions SET status = ?, decided_by = ?, decided_at = ? WHERE suggestion_id = ?", ("approved" if approve else "dismissed", admin_id, now, r["suggestion_id"]))
    return {"sent": sent, "decided": len(rows)}
