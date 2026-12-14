"""
SQLite tables for query activity, saved answers and feedback.

Everything is CREATE ... IF NOT EXISTS (and one INSERT OR IGNORE), so running it on an existing database only
adds these tables. Nothing already stored is altered, moved or emptied.

query_events     metadata only (no question text, no answer text). One row per /query call of a signed-in account.
answers          the answer the server itself produced, kept so a client can never invent content to save. Only
                 rows with status "answered" exist. Unsaved rows are purged after a retention period.
saved_answers    one user's saved snapshot (question, answer, citations). Independent of `answers`.
answer_feedback  one rating per (user, answer), updatable. Holds no question or answer text.
activity_meta    `collection_started_at`: when the tables were first created, so analytics can say where they begin.
                 It is written once by `ensure_collection_start`, NOT by the schema script: this script runs on every
                 connection, and any write statement in it would take SQLite's write lock on every request.
"""

ACTIVITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS activity_meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_events (
    trace_id            TEXT PRIMARY KEY,
    user_id             TEXT NOT NULL,
    role                TEXT NOT NULL,
    purpose             TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('answered', 'refused', 'needs_review')),
    error_code          TEXT,
    http_status         INTEGER NOT NULL,
    requested_scopes    TEXT NOT NULL DEFAULT '[]',
    cited_document_ids  TEXT NOT NULL DEFAULT '[]',
    citation_count      INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_query_events_created ON query_events (created_at);
CREATE INDEX IF NOT EXISTS idx_query_events_status ON query_events (status);

CREATE TABLE IF NOT EXISTS answers (
    trace_id    TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    purpose     TEXT NOT NULL,
    answer      TEXT NOT NULL,
    citations   TEXT NOT NULL,
    model       TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_answers_user ON answers (user_id, created_at);

CREATE TABLE IF NOT EXISTS saved_answers (
    user_id      TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    trace_id     TEXT NOT NULL,
    question     TEXT NOT NULL,
    purpose      TEXT NOT NULL,
    answer       TEXT NOT NULL,
    citations    TEXT NOT NULL,
    model        TEXT,
    answered_at  TEXT NOT NULL,
    saved_at     TEXT NOT NULL,
    PRIMARY KEY (user_id, trace_id)
);
CREATE INDEX IF NOT EXISTS idx_saved_answers_user ON saved_answers (user_id, saved_at);

CREATE TABLE IF NOT EXISTS answer_feedback (
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    trace_id    TEXT NOT NULL,
    rating      TEXT NOT NULL CHECK (rating IN ('up', 'down')),
    comment     TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, trace_id)
);
CREATE INDEX IF NOT EXISTS idx_feedback_updated ON answer_feedback (updated_at);
"""


def ensure_collection_start(connection) -> None:
    """Record when analytics collection began, once. Reads first, so a normal connection never takes the write lock."""
    row = connection.execute("SELECT 1 FROM activity_meta WHERE key = 'collection_started_at'").fetchone()
    if row is None:
        connection.execute(
            "INSERT OR IGNORE INTO activity_meta (key, value) VALUES ('collection_started_at', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
        )
