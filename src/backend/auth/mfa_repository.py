"""SQL for authenticators, recovery codes and login challenges. Every query is parameterized."""

import database


# ----- authenticator -----

def get_mfa(user_id: str) -> dict | None:
    with database.get_connection() as connection:
        row = connection.execute("SELECT * FROM user_mfa WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def save_pending(user_id: str, secret_encrypted: str, now: str) -> bool:
    """Store a NEW pending secret. An ACTIVE authenticator is never overwritten (returns False)."""
    with database.get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO user_mfa (user_id, secret_encrypted, status, created_at, last_used_step)
            VALUES (?, ?, 'pending', ?, 0)
            ON CONFLICT(user_id) DO UPDATE SET secret_encrypted = excluded.secret_encrypted,
                created_at = excluded.created_at, last_used_step = 0
            WHERE user_mfa.status = 'pending'
            """,
            (user_id, secret_encrypted, now),
        )
        return cursor.rowcount == 1


def activate(user_id: str, step: int, now: str) -> bool:
    """pending -> active, recording the step that proved possession. Succeeds at most once."""
    with database.get_connection() as connection:
        return connection.execute(
            "UPDATE user_mfa SET status = 'active', activated_at = ?, last_used_step = ? "
            "WHERE user_id = ? AND status = 'pending' AND last_used_step < ?",
            (now, step, user_id, step),
        ).rowcount == 1


def advance_step(user_id: str, step: int) -> bool:
    """
    Remember that `step` was used. True only for the FIRST request to present a code from a
    step newer than any used before, so two simultaneous requests with the same code cannot
    both win.
    """
    with database.get_connection() as connection:
        return connection.execute(
            "UPDATE user_mfa SET last_used_step = ? WHERE user_id = ? AND status = 'active' AND last_used_step < ?",
            (step, user_id, step),
        ).rowcount == 1


def delete_mfa(user_id: str) -> bool:
    """Used by the local `reset-mfa` command: removes the authenticator and every recovery code."""
    with database.get_connection() as connection:
        connection.execute("DELETE FROM mfa_recovery_codes WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM mfa_challenges WHERE user_id = ?", (user_id,))
        return connection.execute("DELETE FROM user_mfa WHERE user_id = ?", (user_id,)).rowcount == 1


# ----- recovery codes -----

def replace_recovery_codes(user_id: str, hashes: list[str], now: str) -> None:
    """Throw away every old code (used or not) and store the new hashes, in one transaction."""
    with database.get_connection() as connection:
        connection.execute("DELETE FROM mfa_recovery_codes WHERE user_id = ?", (user_id,))
        connection.executemany(
            "INSERT INTO mfa_recovery_codes (code_hash, user_id, created_at) VALUES (?, ?, ?)",
            [(code_hash, user_id, now) for code_hash in hashes],
        )


def consume_recovery_code(user_id: str, code_hash: str, now: str) -> bool:
    """Spend a code. True only the first time, and only for the account it was issued to."""
    with database.get_connection() as connection:
        return connection.execute(
            "UPDATE mfa_recovery_codes SET used_at = ? WHERE code_hash = ? AND user_id = ? AND used_at IS NULL",
            (now, code_hash, user_id),
        ).rowcount == 1


def count_unused_recovery_codes(user_id: str) -> int:
    with database.get_connection() as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM mfa_recovery_codes WHERE user_id = ? AND used_at IS NULL", (user_id,)
        ).fetchone()[0]


# ----- challenges -----

def insert_challenge(challenge_hash: str, user_id: str, kind: str, now: str, expires_at: str) -> None:
    with database.get_connection() as connection:
        # a new sign-in replaces the user's older unfinished ones, and old rows are tidied away
        connection.execute(
            "UPDATE mfa_challenges SET consumed_at = ? WHERE user_id = ? AND consumed_at IS NULL", (now, user_id)
        )
        connection.execute("DELETE FROM mfa_challenges WHERE expires_at < ?", (now,))
        connection.execute(
            "INSERT INTO mfa_challenges (challenge_hash, user_id, kind, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (challenge_hash, user_id, kind, now, expires_at),
        )


def get_challenge(challenge_hash: str) -> dict | None:
    with database.get_connection() as connection:
        row = connection.execute("SELECT * FROM mfa_challenges WHERE challenge_hash = ?", (challenge_hash,)).fetchone()
    return dict(row) if row else None


def use_attempt(challenge_hash: str, now: str, max_attempts: int) -> bool:
    """Count one attempt. False once the challenge is spent, expired or out of attempts."""
    with database.get_connection() as connection:
        return connection.execute(
            "UPDATE mfa_challenges SET attempts = attempts + 1 "
            "WHERE challenge_hash = ? AND consumed_at IS NULL AND expires_at > ? AND attempts < ?",
            (challenge_hash, now, max_attempts),
        ).rowcount == 1


def confirm_password_stage(challenge_hash: str) -> None:
    with database.get_connection() as connection:
        connection.execute(
            "UPDATE mfa_challenges SET stage = 'password_confirmed' WHERE challenge_hash = ?", (challenge_hash,)
        )


def consume_challenge(challenge_hash: str, now: str) -> bool:
    """A challenge can end exactly one sign-in."""
    with database.get_connection() as connection:
        return connection.execute(
            "UPDATE mfa_challenges SET consumed_at = ? WHERE challenge_hash = ? AND consumed_at IS NULL",
            (now, challenge_hash),
        ).rowcount == 1
