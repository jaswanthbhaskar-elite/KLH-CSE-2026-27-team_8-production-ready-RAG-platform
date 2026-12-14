"""
SQLite tables for Student Academic Alerts. Additive only (CREATE ... IF NOT EXISTS); nothing existing is altered.

students            Student academic records. The 10 shipped records are SYNTHETIC DEMO DATA (`is_synthetic` = 1). `user_id` is the
                    platform account the record is linked to (NULL until an administrator links one), which is how a real student
                    integration plugs in later: import real rows with is_synthetic = 0 and link them to accounts.
notifications       One row per student per notification. Ownership is `student_id`; a student account reaches only the rows of the
                    record linked to it. `read_at` NULL = unread.
alert_suggestions   Attendance alerts the server proposed. Nothing is sent until an administrator approves a row.
alert_settings      Key/value settings (the attendance threshold).
"""

ALERTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    student_id            TEXT PRIMARY KEY,
    full_name             TEXT NOT NULL,
    email                 TEXT NOT NULL,
    program               TEXT NOT NULL,
    section               TEXT NOT NULL,
    year_of_study         INTEGER NOT NULL,
    attendance_pct        REAL NOT NULL CHECK (attendance_pct BETWEEN 0 AND 100),
    overdue_assignments   INTEGER NOT NULL DEFAULT 0 CHECK (overdue_assignments >= 0),
    exam_registration     TEXT NOT NULL DEFAULT 'complete' CHECK (exam_registration IN ('complete', 'pending')),
    internal_marks_pct    REAL NOT NULL CHECK (internal_marks_pct BETWEEN 0 AND 100),
    marks_note            TEXT,
    timetable_note        TEXT,
    credits_earned        INTEGER NOT NULL DEFAULT 0,
    credits_required      INTEGER NOT NULL DEFAULT 0,
    is_synthetic          INTEGER NOT NULL DEFAULT 1 CHECK (is_synthetic IN (0, 1)),
    user_id               TEXT REFERENCES users(user_id) ON DELETE SET NULL,
    created_at            TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_students_user ON students (user_id) WHERE user_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS notifications (
    notification_id   TEXT PRIMARY KEY,
    student_id        TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    category          TEXT NOT NULL CHECK (category IN ('attendance', 'assignments', 'examinations', 'academic_performance', 'timetable', 'general')),
    priority          TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high')),
    title             TEXT NOT NULL,
    message           TEXT NOT NULL,
    sender_user_id    TEXT,
    sender_name       TEXT NOT NULL,
    source            TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'attendance_suggestion')),
    created_at        TEXT NOT NULL,
    read_at           TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_student ON notifications (student_id, created_at);

CREATE TABLE IF NOT EXISTS alert_suggestions (
    suggestion_id     TEXT PRIMARY KEY,
    suggestion_key    TEXT NOT NULL UNIQUE,
    student_id        TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    category          TEXT NOT NULL,
    priority          TEXT NOT NULL,
    title             TEXT NOT NULL,
    message           TEXT NOT NULL,
    attendance_pct    REAL NOT NULL,
    threshold_pct     REAL NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'dismissed')),
    created_at        TEXT NOT NULL,
    decided_by        TEXT,
    decided_at        TEXT
);

CREATE TABLE IF NOT EXISTS alert_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_by  TEXT,
    updated_at  TEXT
);
"""
