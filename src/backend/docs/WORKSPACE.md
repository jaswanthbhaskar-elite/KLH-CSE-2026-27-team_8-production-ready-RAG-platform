# AI Knowledge Workspace upgrade

Saved answers, answer feedback, admin analytics, light/dark themes and a refreshed interface.
Grounding (shadow/enforce), retrieval, RBAC, MFA and the A1/A2 controls are unchanged.

## How it works

`/query` is now a thin wrapper (`main.process_query`) around the original logic (`_handle_query`). After the response is built,
`activity/recorder.py` writes metadata for it. The recorder never raises, so a failure to record cannot change a response.

| Table | Holds | Notes |
|---|---|---|
| `query_events` | trace id, account, role, purpose, status, error code, requested scopes, cited document ids, time | No question or answer text. `trace_id` is the primary key, so a trace is never recorded twice. |
| `answers` | the answer, citations and question the server produced | Only `status = answered`. Lets the server, not the client, supply what is saved. Unsaved rows are purged after `ANSWER_RETENTION_DAYS` (default 30). |
| `saved_answers` | a user's own snapshot: question, answer, citations, model, times | Independent of `answers`, so it survives the purge and the end of the browser session. |
| `answer_feedback` | rating (`up`/`down`), optional note (500 chars), times | One row per (user, answer); changing a rating updates it. No question or answer text. |
| `activity_meta` | `collection_started_at` | Shown on the analytics page. |

All tables are `CREATE ... IF NOT EXISTS` (activity/schema.py). Nothing existing is altered. `answers`, `saved_answers` and `answer_feedback` cascade-delete with the user account; `query_events` stays as anonymous aggregate data.

Which responses are recorded: every response of a signed-in account that reaches `/query` (answered, refused, needs-review, rate-limited 429, busy 503, and 500). Not recorded: no session (401/403), invalid body (422). Only `answered` responses have a saveable answer; saving or rating any other trace returns 404.

Request-path rules (learned the hard way): the schema script runs on **every** database connection, so it must contain no write
statement (a write takes SQLite's single write lock, serialising all requests). The collection start date is written once, by
`ensure_collection_start`, after a read. Recording runs as a background task, **after** the response is sent, so a slow or locked
database cannot delay an answer or a fast 503 overload refusal. Tests: `tests/test_concurrency.py` (last four tests).

## Endpoints

| Method and path | Who | Purpose |
|---|---|---|
| `POST /answers/{trace_id}/save` | signed-in owner | Save the server's copy (body ignored). Idempotent. |
| `DELETE /answers/{trace_id}/save` | owner | Remove from saved. |
| `GET /saved-answers` | owner | Own saved answers, newest first (max 200). |
| `PUT /answers/{trace_id}/feedback` | owner | `{rating, comment?}`; creates or updates. |
| `DELETE /answers/{trace_id}/feedback` | owner | Take the rating back. |
| `GET /answers/status?ids=a,b` | owner | Saved/rating state for the caller's own answers (max 50). |
| `GET /admin/analytics/knowledge` `/queries` `/feedback` `/usage` | admin (MFA-verified session) | Aggregates only. |

Someone else's answer behaves exactly like a missing one (404), including for administrators. Every state-changing call needs the CSRF header as before.

## Analytics honesty rules

- Counts come from the database only; nothing is estimated.
- Query and feedback figures begin at `collection_started_at`; earlier activity was not recorded. Days before that are `null` (drawn hatched, "not collected"), never zero. A day after it with no queries is a real zero.
- Unavailable metrics return `available: false` with a reason (for example the helpful share before any feedback).
- No question, answer, account id or e-mail is returned. "Recent feedback" shows rating, time and the note (cut to 200 chars), with no identity. The feedback form tells users that administrators can read the note.
- Most-cited documents counts answered queries only; most-requested scopes counts the scopes users asked for ("all authorized scopes" when none were chosen).

## Frontend

New: theme system (`context/ThemeContext.jsx`, `utils/theme.js`, three-way switch, no-flash script in `index.html`), `components/chat/AnswerActions.jsx`
(copy, save, thumbs, optional note), `hooks/useAnswerActions.js`, `pages/SavedPage.jsx` + `components/saved/SavedCard.jsx`,
`pages/AnalyticsPage.jsx` + `components/analytics/{Charts,Panels}.jsx` (hand-built SVG, no chart library), `api/answers.js`, `styles/workspace.css`.
Changed: design tokens (light theme, type and spacing scale, chart colours) and the hard-coded colours that blocked theming, sidebar navigation, message layout (answers set in the display serif with a margin rule).

Conversation history is still browser-only. A saved answer links back to its conversation only while that conversation is still open in the tab; otherwise the saved copy stands alone.

## Limits

- No answer/feedback history before this upgrade; analytics start at first start-up after it.
- Unsaved answers older than the retention period can no longer be saved or rated.
- Only the structure and states of the UI are tested automatically (rendered to HTML in tests); there is no automated pixel or interaction test in a real browser. It was checked once by hand in a browser against a mocked API, in both themes, desktop and phone width.
- Not exercised against a live Ollama in this environment.
