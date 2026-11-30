"""SQL for users and sessions. Every query is parameterized."""

import sqlite3
from dataclasses import dataclass

import database


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    email: str
    full_name: str
    password_hash: str
    role: str
    status: str
    status_reason: str | None
    created_at: str
    updated_at: str
    decided_by: str | None
    decided_at: str | None
    last_login_at: str | None

    def public(self) -> dict:
        """Fields that may be sent to a client. Never includes the password hash."""
        return {
            "user_id": self.user_id,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "status": self.status,
            "status_reason": self.status_reason if self.status in {"rejected", "suspended"} else None,
            "created_at": self.created_at,
            "decided_at": self.decided_at,
            "last_login_at": self.last_login_at,
        }


def _user(row: sqlite3.Row | None) -> UserRecord | None:
    return UserRecord(**dict(row)) if row else None


def insert_user(*, user_id, email, full_name, password_hash, role, status, now, decided_by=None) -> None:
    with database.get_connection() as connection:
        connection.execute(
            """
            INSERT INTO users (user_id, email, full_name, password_hash, role, status,
                               created_at, updated_at, decided_by, decided_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, email, full_name, password_hash, role, status, now, now,
             decided_by, now if decided_by else None),
        )


def get_user_by_email(email: str) -> UserRecord | None:
    with database.get_connection() as connection:
        return _user(connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone())


def get_user(user_id: str) -> UserRecord | None:
    with database.get_connection() as connection:
        return _user(connection.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())


def list_users(status: str | None = None) -> list[UserRecord]:
    with database.get_connection() as connection:
        if status:
            rows = connection.execute(
                "SELECT * FROM users WHERE status = ? ORDER BY created_at DESC, user_id", (status,)
            ).fetchall()
        else:
            rows = connection.execute("SELECT * FROM users ORDER BY created_at DESC, user_id").fetchall()
    return [UserRecord(**dict(row)) for row in rows]


def count_by_status() -> dict[str, int]:
    counts = {"pending": 0, "approved": 0, "rejected": 0, "suspended": 0}
    with database.get_connection() as connection:
        for row in connection.execute("SELECT status, COUNT(*) AS n FROM users GROUP BY status"):
            counts[row["status"]] = row["n"]
    return counts


def count_admins() -> int:
    with database.get_connection() as connection:
        return connection.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]


def set_status(user_id: str, *, from_statuses: tuple[str, ...], to_status: str,
               reason: str | None, decided_by: str, now: str) -> bool:
    """Change the status only if the account is currently in one of `from_statuses`."""
    placeholders = ",".join("?" for _ in from_statuses)
    with database.get_connection() as connection:
        cursor = connection.execute(
            f"""
            UPDATE users SET status = ?, status_reason = ?, decided_by = ?, decided_at = ?, updated_at = ?
            WHERE user_id = ? AND status IN ({placeholders})
            """,
            (to_status, reason, decided_by, now, now, user_id, *from_statuses),
        )
        return cursor.rowcount == 1


def update_password_hash(user_id: str, password_hash: str, now: str) -> None:
    with database.get_connection() as connection:
        connection.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE user_id = ?",
            (password_hash, now, user_id),
        )


def touch_login(user_id: str, now: str) -> None:
    with database.get_connection() as connection:
        connection.execute("UPDATE users SET last_login_at = ? WHERE user_id = ?", (now, user_id))


# ----- sessions -----

def insert_session(session_id: str, user_id: str, created_at: str, expires_at: str,
                   mfa_method: str | None = None) -> None:
    """The session and (for administrators) its proof of two-step verification are written together."""
    with database.get_connection() as connection:
        connection.execute(
            "INSERT INTO sessions (session_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (session_id, user_id, created_at, expires_at),
        )
        if mfa_method:
            connection.execute(
                "INSERT INTO session_mfa (session_id, method, verified_at) VALUES (?, ?, ?)",
                (session_id, mfa_method, created_at),
            )


def get_session(session_id: str) -> dict | None:
    with database.get_connection() as connection:
        row = connection.execute(
            "SELECT s.*, m.verified_at AS mfa_verified_at, m.method AS mfa_method "
            "FROM sessions s LEFT JOIN session_mfa m ON m.session_id = s.session_id WHERE s.session_id = ?",
            (session_id,),
        ).fetchone()
    return dict(row) if row else None


def revoke_session(session_id: str, now: str) -> None:
    with database.get_connection() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE session_id = ? AND revoked_at IS NULL", (now, session_id)
        )


def revoke_user_sessions(user_id: str, now: str) -> int:
    with database.get_connection() as connection:
        return connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, user_id)
        ).rowcount


def delete_expired_sessions(now: str) -> None:
    with database.get_connection() as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
