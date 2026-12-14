"""
SQLite table for investigation reports. Additive only (CREATE ... IF NOT EXISTS, no writes), like the other schema
scripts that run on every connection. No existing table, row, index or file is changed.

`report` is the server-built, server-validated report (JSON). It is never accepted from a client.
`saved`  0 = a draft (the result of a run that nobody has saved yet; drafts are tidied away after a day), 1 = saved.
`user_id` is the administrator who ran it. Every read and write filters on it.
"""

INVESTIGATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS investigations (
    investigation_id  TEXT PRIMARY KEY,
    user_id           TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    title             TEXT NOT NULL,
    question          TEXT NOT NULL,
    scopes            TEXT NOT NULL DEFAULT '[]',
    saved             INTEGER NOT NULL DEFAULT 0 CHECK (saved IN (0, 1)),
    outcome           TEXT NOT NULL,
    counts            TEXT NOT NULL DEFAULT '{}',
    model             TEXT,
    report            TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_investigations_user ON investigations (user_id, saved, updated_at);
"""

# Follow-up rounds. The original report in `investigations.report` is never edited; each follow-up adds one row here with its
# own question, retrieved passages, new claims, findings and re-evaluations. Additive, like the table above.
INVESTIGATION_SCHEMA += """
CREATE TABLE IF NOT EXISTS investigation_rounds (
    round_id          TEXT PRIMARY KEY,
    investigation_id  TEXT NOT NULL REFERENCES investigations(investigation_id) ON DELETE CASCADE,
    user_id           TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    round_no          INTEGER NOT NULL,
    kind              TEXT NOT NULL,
    question          TEXT NOT NULL,
    outcome           TEXT NOT NULL,
    round             TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    UNIQUE (investigation_id, round_no)
);
CREATE INDEX IF NOT EXISTS idx_investigation_rounds ON investigation_rounds (investigation_id, round_no);
"""
