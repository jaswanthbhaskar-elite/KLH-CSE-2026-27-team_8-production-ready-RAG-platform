# Authentication, approval workflow and local LLM (Phase 4)

## Architecture

```
Browser (React)                      FastAPI                          Storage
-----------------                    ---------------------------      ---------------
/register  --POST /auth/register-->  validate, Argon2id hash  ------> users (pending)
/login     --POST /auth/login----->  check hash + status, lockout --> sessions row
           <-- Set-Cookie kp_session (HttpOnly) + csrf token in JSON
every call --cookie (+X-CSRF-Token)-> current_user(): verify JWT, session row,
                                      user exists + approved, role from DB
/query     ---------------------->   RBAC -> embed -> FAISS (authorised only)
                                      -> verify passage ids in SQLite -> prompt
                                      -> Ollama -> validate citations -> answer
```

Files: `auth/` (config, passwords, tokens, service, repository, router, deps, manage, mfa_crypto, mfa_repository, mfa_schema, mfa_service, mfa_router), `llm/` (config, prompt, client, service, runtime), `routers/admin.py`.

## Administrator sign-in (two steps)

Students and researchers sign in with email and password at `/login`. Administrators use `/login/admin`: password, then a 6-digit code from an authenticator app (or a one-time recovery code). The first time, the page walks through set-up: confirm the password, scan the QR code, enter the first code, save the 10 recovery codes. The server issues the session cookie only after the code is accepted. Details and limits: `SECURITY.md`.

```powershell
# create an admin, then sign in at http://localhost:5173/login/admin and set up the authenticator
python -m auth.manage create-admin --email you@klh.edu.in --name "Your Name"
# lost phone and recovery codes (needs access to the server):
python -m auth.manage reset-mfa --email you@klh.edu.in
```

Optional settings (`.env.example`): `AUTH_MFA_ENCRYPTION_KEY` (recommended, keep it outside `data/`), `AUTH_MFA_ISSUER`, `AUTH_MFA_CHALLENGE_SECONDS`, `AUTH_MFA_MAX_ATTEMPTS`, `AUTH_MFA_MAX_FAILURES`, `AUTH_MFA_WINDOW_STEPS`, `AUTH_MFA_RECOVERY_CODES`. The new tables are created automatically; existing rows are not touched.

## Registration and approval

1. A person registers (full name, university email, password, confirmation, Student or Researcher). The account is `pending` and cannot sign in.
2. An admin opens **Users**, then approves or rejects (with a reason). Admins can also suspend and reinstate.
3. Pending users see a waiting page; rejected and suspended users see an explanation. Only `approved` accounts get a session.

## Create the first administrator (Windows PowerShell)

```powershell
cd src\backend
python -m auth.manage create-admin --email you@klh.edu.in --name "Your Name"
```

You are asked for the password (hidden). For scripts, set `$env:ADMIN_PASSWORD` for that one command instead. Other commands: `python -m auth.manage list-users` and `python -m auth.manage reset-password --email you@klh.edu.in`.

## Setup and run

```powershell
cd src\backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env        # optional; edit values
python -m auth.manage create-admin --email you@klh.edu.in --name "Your Name"
uvicorn main:app --reload
```

In a second terminal:

```powershell
cd src\frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173. API docs: http://127.0.0.1:8000/docs.

## Configure Ollama

Ollama is not installed by this project and no model is downloaded automatically.

```powershell
ollama list                              # see what is installed
$env:OLLAMA_MODEL = "<name from ollama list>"   # or put it in .env
Invoke-RestMethod http://127.0.0.1:11434/api/tags   # verify the server answers
```

If `OLLAMA_MODEL` is empty the first installed model is used. If Ollama is off or the model is missing, `/query` returns a structured error (`status: error`, with `error_code` such as `ollama_unavailable`, `model_not_found`, `timeout`, `invalid_response`) and the UI shows an unavailable state, never a fake answer. Admins see the status on the Documents page, and `GET /admin/llm/status` reports it.

To pull a model yourself, outside this project: `ollama pull <model>`.

## Context budget (A2)

Prompts are planned in tokens so that prompt + answer reserve + margin fit `OLLAMA_NUM_CTX`. Long chunks are shortened visibly instead of being cut at 2000 characters, and a query whose evidence cannot fit returns `needs_review` / `context_budget_exceeded` without calling Ollama. See `CONTEXT_BUDGET.md`.

## Capacity limits

A slow local model must not stall the whole API, so `/query` is bounded:

- `RAG_MAX_CONCURRENT_GENERATIONS` (default 2): at most this many answers are generated at once. A further query is answered immediately with HTTP 503 `generation_busy`; it is never queued.
- `RAG_QUERY_RATE_LIMIT` per `RAG_QUERY_RATE_WINDOW` seconds (default 20 per 60): per account, HTTP 429 `rate_limited` when exceeded.
- `OLLAMA_MODEL_CACHE_SECONDS` (default 30): the installed-model lookup is reused instead of calling Ollama's `/api/tags` for every question. A failed chat call clears it.

Measure it on your machine: `python tools\measure_concurrency.py` (uses a stand-in generator, not Ollama).

## Test the whole RAG pipeline

1. Sign in as admin, upload a document, press **Rebuild search index**.
2. Register a student in another browser profile, approve them as admin.
3. Sign in as the student and ask a question the document answers; expand the sources.
4. Ask something unrelated: expect a "not enough information" or needs-review result.

## Automated tests

```powershell
cd src\backend
python -m pytest -q
$env:RUN_REAL_OLLAMA_TESTS = "1"; $env:OLLAMA_MODEL = "<installed model>"
python -m pytest tests\test_real_ollama.py -v     # optional, needs real Ollama
cd ..\frontend
npm test
npm run build
```

## Manual verification checklist

- [ ] Unauthenticated visit to /documents redirects to /login
- [ ] Register: validation errors, duplicate email rejected
- [ ] New account stays on the pending page and cannot sign in
- [ ] Admin approves; user can sign in. Reject and suspend show correct pages
- [ ] Suspending a signed-in user sends them to login on their next action
- [ ] Student and researcher do not see Documents or Users and are blocked from those URLs
- [ ] Browser dev tools: cookie `kp_session` is HttpOnly; localStorage holds no token
- [ ] Reload keeps the session; Logout ends it
- [ ] Ollama stopped: chat shows an unavailable message, not an answer
- [ ] Answer shows citations that open to real excerpts
