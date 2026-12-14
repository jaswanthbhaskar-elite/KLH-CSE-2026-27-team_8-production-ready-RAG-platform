"""
Prepares a LOCAL demo database: links one designated student account to exactly one synthetic record and leaves the other records unlinked.

Additive and careful: it never deletes a notification, student record or account. It only changes `students.user_id` (the link) and, when asked,
marks the record's existing notifications as read so the newly linked account starts with a clean badge while the history stays stored.
Idempotent: running it twice changes nothing the second time.
"""

from __future__ import annotations

import database
from alerts import repository


def apply_demo_link(email: str, student_id: str, *, dry_run: bool = False, mark_existing_read: bool = False, unlink_others: bool = True) -> dict:
    """Returns a report: {"ok", "error", "actions": [...], "notifications": {...}, "attendance": ...}. Nothing is written when dry_run or on error."""
    report: dict = {"ok": False, "error": None, "actions": [], "notifications": {}, "email": email, "student_id": student_id, "dry_run": dry_run}
    with database.get_connection() as c:
        repository.ensure_demo_students(c)
        account = c.execute("SELECT user_id, role, status FROM users WHERE lower(email) = lower(?)", (email,)).fetchone()
        if account is None:
            report["error"] = f"No account with the email {email}. Register it and have an administrator approve it, then run this again."
            return report
        if account["role"] != "student" or account["status"] != "approved":
            report["error"] = f"{email} must be an APPROVED STUDENT account (it is {account['status']} {account['role']})."
            return report
        target = c.execute("SELECT student_id, full_name, attendance_pct, is_synthetic, user_id FROM students WHERE student_id = ?", (student_id,)).fetchone()
        if target is None or not target["is_synthetic"]:
            report["error"] = f"{student_id} is not a synthetic demo record."
            return report
        threshold = repository.get_threshold()
        report["attendance"] = {"record": target["full_name"], "attendance_pct": target["attendance_pct"], "threshold_pct": threshold, "below_threshold": target["attendance_pct"] < threshold}

        uid = account["user_id"]
        email_of = lambda user_id: (c.execute("SELECT email FROM users WHERE user_id = ?", (user_id,)).fetchone() or {"email": user_id})["email"]
        if unlink_others:
            for row in c.execute("SELECT student_id, user_id FROM students WHERE user_id IS NOT NULL AND student_id != ? AND user_id != ?", (student_id, uid)).fetchall():
                report["actions"].append(f"unlink {row['student_id']} from {email_of(row['user_id'])}")
                if not dry_run:
                    c.execute("UPDATE students SET user_id = NULL WHERE student_id = ?", (row["student_id"],))
        mine_elsewhere = c.execute("SELECT student_id FROM students WHERE user_id = ? AND student_id != ?", (uid, student_id)).fetchall()
        for row in mine_elsewhere:
            report["actions"].append(f"unlink {email} from {row['student_id']} (an account can have only one record)")
            if not dry_run:
                c.execute("UPDATE students SET user_id = NULL WHERE student_id = ?", (row["student_id"],))
        if target["user_id"] == uid:
            report["actions"].append(f"{student_id} is already linked to {email}")
        else:
            if target["user_id"]:
                report["actions"].append(f"replace the previous link of {student_id} ({email_of(target['user_id'])})")
            report["actions"].append(f"link {student_id} to {email}")
            if not dry_run:
                c.execute("UPDATE students SET user_id = NULL WHERE student_id = ?", (student_id,))
                c.execute("UPDATE students SET user_id = ? WHERE student_id = ?", (uid, student_id))

        n = c.execute("SELECT COUNT(*) total, SUM(read_at IS NULL) unread, SUM(category = 'attendance') attendance FROM notifications WHERE student_id = ?", (student_id,)).fetchone()
        report["notifications"] = {"total": n["total"] or 0, "unread": n["unread"] or 0, "attendance": n["attendance"] or 0, "kept": True}
        if mark_existing_read and (n["unread"] or 0):
            report["actions"].append(f"mark {n['unread']} existing notification(s) of {student_id} as read (history kept)")
            if not dry_run:
                c.execute("UPDATE notifications SET read_at = ? WHERE student_id = ? AND read_at IS NULL", (repository._now(), student_id))
        pending = c.execute("SELECT COUNT(*) n FROM alert_suggestions WHERE student_id = ? AND status = 'pending'", (student_id,)).fetchone()["n"]
        report["pending_suggestions"] = pending
        report["ok"] = True
    return report
