"""
SQLite tables for persistent conversations. Additive only: CREATE ... IF NOT EXISTS, so running it on an existing
database adds these two tables and nothing else. No existing table, row, index or file is altered, moved or emptied.
Like the other schema scripts it runs on every connection, so it contains no write statements.

conversations          one row per conversation. `user_id` is the owner; every read and write filters on it.
conversation_messages  the turns, in `seq` order. `user_id` is repeated here so ownership is checked on the message row
                       itself and not only through its parent. Citations are the server's own response, stored as JSON.

Deleting an account deletes its conversations (ON DELETE CASCADE); deleting a conversation deletes its messages.
"""

CONVERSATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    conversation_id  TEXT PRIMARY KEY,
    user_id          TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    title            TEXT NOT NULL,
    title_source     TEXT NOT NULL DEFAULT 'auto' CHECK (title_source IN ('auto', 'user')),
    message_count    INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations (user_id, updated_at);

CREATE TABLE IF NOT EXISTS conversation_messages (
    message_id       TEXT PRIMARY KEY,
    conversation_id  TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    user_id          TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    seq              INTEGER NOT NULL,
    role             TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content          TEXT NOT NULL,
    status           TEXT CHECK (status IN ('answered', 'refused', 'needs_review')),
    error_code       TEXT,
    purpose          TEXT,
    scopes           TEXT NOT NULL DEFAULT '[]',
    citations        TEXT NOT NULL DEFAULT '[]',
    model            TEXT,
    trace_id         TEXT,
    created_at       TEXT NOT NULL,
    UNIQUE (conversation_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_conv_messages_conversation ON conversation_messages (conversation_id, seq);
"""
