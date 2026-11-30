"""
SQLite tables for administrator two-step verification.

All CREATE TABLE IF NOT EXISTS: running this on an existing database adds the new
tables and leaves users, sessions, documents and chunks exactly as they were.
No existing table is altered.
"""

MFA_SCHEMA = """
-- One authenticator per administrator. The secret is stored ENCRYPTED (AES-256-GCM).
CREATE TABLE IF NOT EXISTS user_mfa (
    user_id           TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    secret_encrypted  TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('pending', 'active')),
    created_at        TEXT NOT NULL,
    activated_at      TEXT,
    last_used_step    INTEGER NOT NULL DEFAULT 0     -- replay protection: newest 30-second step already used
);

-- Recovery codes are stored only as keyed hashes. used_at marks a spent code.
CREATE TABLE IF NOT EXISTS mfa_recovery_codes (
    code_hash   TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    used_at     TEXT
);

-- The short step between "password correct" and "session issued". The token itself is
-- never stored, only its SHA-256.
CREATE TABLE IF NOT EXISTS mfa_challenges (
    challenge_hash  TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    kind            TEXT NOT NULL CHECK (kind IN ('verify', 'enroll')),
    stage           TEXT NOT NULL DEFAULT 'issued' CHECK (stage IN ('issued', 'password_confirmed')),
    created_at      TEXT NOT NULL,
    expires_at      TEXT NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    consumed_at     TEXT
);

-- Which sessions completed two-step verification. An administrator session without a
-- row here is rejected on every request.
CREATE TABLE IF NOT EXISTS session_mfa (
    session_id   TEXT PRIMARY KEY REFERENCES sessions(session_id) ON DELETE CASCADE,
    method       TEXT NOT NULL,
    verified_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mfa_codes_user ON mfa_recovery_codes (user_id);
CREATE INDEX IF NOT EXISTS idx_mfa_challenges_user ON mfa_challenges (user_id);
"""
