# Security model, limitations and remaining hardening

This is an academic project. It is much safer than the Phase 1-3 placeholder
identities, but it is **not certified for production**. This page lists what is
implemented (and covered by automated tests) and what is not.

## Implemented and tested

| Control | How |
|---|---|
| Password storage | Argon2id (`argon2-cffi`); only the hash is stored; hashes are upgraded on login if parameters change |
| Sessions | Signed JWT (HS256, `iss`/`sub`/`sid`/`iat`/`exp`) in an **HttpOnly, SameSite=Lax** cookie; nothing is kept in localStorage |
| Server-side session state | Each token points at a `sessions` row; logout revokes it; expired or revoked rows are rejected |
| Role and status | Re-read from SQLite on **every request**. A role, user id or status sent by the browser is ignored |
| Approval workflow | `pending`, `approved`, `rejected`, `suspended`. Only `approved` can sign in. Suspension takes effect on the next request |
| Admin bootstrap | CLI only (`python -m auth.manage create-admin`); password from a hidden prompt or `ADMIN_PASSWORD`; no default credentials and no public admin registration |
| Role escalation | Registration accepts only Student or Researcher; no endpoint lets a user change a role |
| CSRF | A per-session token must be sent in `X-CSRF-Token` for every non-GET request |
| Brute force | Login failure counting with lockout (429) and a registration rate limit |
| Audit | Registration, login success/failure, logout, approve, reject, suspend, reinstate, index rebuild and document admin actions are logged. Emails are fingerprinted; passwords and tokens are never logged |
| Administrator MFA | Admins must pass a password **and** a TOTP code (RFC 6238, 6 digits, 30 s, Google Authenticator compatible). `/auth/login` returns only a short-lived, single-use challenge for an admin; the session cookie is issued by the verify or enrol-confirm step. See "Administrator two-step verification" below |
| RBAC | The Phase 1 policy is unchanged. Admin-only: upload, delete, view documents, rebuild index, manage users |
| Prompt injection | Passages are sent as quoted data blocks, delimiter-like markup is neutralised, the model must answer in a JSON schema, cited numbers are checked against what was sent, uncited answers are withheld |
| Prompt budget | Token-aware (A2): the system prompt and security rules are always sent in full; evidence is selected within `OLLAMA_NUM_CTX` minus an answer reserve and a safety margin; shortened evidence is visibly marked; if nothing fits the answer is `needs_review` (`context_budget_exceeded`) and Ollama is not called; token and truncation counts are audited. See `CONTEXT_BUDGET.md` |
| Citations | Built only from passages that were retrieved, authorised and found in SQLite; never from model text |

## Administrator two-step verification

How it works:

- `POST /auth/login` for an administrator checks the password, then returns `200 {status: "mfa_required" | "mfa_enrollment_required", challenge_token}` with **no cookie and no session row**. The challenge is a random 256-bit value; only its SHA-256 is stored. It lives `AUTH_MFA_CHALLENGE_SECONDS` (300), allows `AUTH_MFA_MAX_ATTEMPTS` (5) wrong codes, works once, and a newer sign-in voids older ones.
- `POST /auth/mfa/verify` takes the challenge plus a TOTP code or a recovery code and, if valid, issues the session. The session row and its `session_mfa` proof are written in one transaction.
- First-time set-up (`/auth/mfa/enroll/start` then `/enroll/confirm`) needs the challenge, the **current password again**, and a valid code from the new authenticator. Until the code is accepted the secret is `pending` and nothing is activated and no session exists.
- **No bypass**: `service.start_session` raises for an admin without an MFA method; `deps._load_user` rejects (401 `mfa_required`) any admin session that has no `session_mfa` proof, so an old or forged admin session fails on every endpoint. No environment variable or request field disables MFA. The login `portal` field only chooses a clearer error message; it never lowers the requirement.
- **Secrets**: authenticator secrets are encrypted with AES-256-GCM (bound to the user id) under a key derived with HKDF from `AUTH_MFA_ENCRYPTION_KEY`, or from the session signing key when unset. If the key is wrong or lost the server fails closed (503 `mfa_unavailable`); it never accepts a login it cannot verify.
- **Recovery codes**: 10 single-use codes (`XXXXX-XXXXX`), stored only as keyed HMAC-SHA256 hashes, shown once. Spending is atomic. A signed-in admin can replace them with password + current code (`POST /auth/mfa/recovery-codes`; old codes stop working).
- **Replay**: the last accepted 30-second step is stored per user and advanced atomically, so a code (or an older one) cannot be used twice, even by two simultaneous requests.
- **Rate limiting**: wrong codes are limited per account (`AUTH_MFA_MAX_FAILURES`, default 5 per window, then 429 + `Retry-After`) and per client address (4x that).
- **Audit**: `mfa_challenge`, `mfa_verify`, `mfa_recovery_used`, `mfa_enroll_start`, `mfa_enroll_confirm`, `mfa_recovery_regenerate`, `mfa_reset` and `login`, with reasons such as `invalid_code`, `replayed_code`, `locked_out`. Codes, secrets, passwords and challenge tokens are never logged.
- **Lost authenticator and recovery codes**: an operator with server access runs `python -m auth.manage reset-mfa --email <admin>`; this removes the MFA data, ends the admin's sessions, and the admin enrols again at next sign-in. There is deliberately no web route that does this.
- Existing admin accounts keep their password and data. They are asked to enrol at their next sign-in; sessions opened before this feature are rejected.

Limitations (not hidden):

- **Trust on first use**: whoever knows an admin's password first can enrol their own authenticator (this is how the first set-up works). Enrol new admins immediately after `create-admin`; `reset-mfa` repairs a wrong enrolment.
- Failure counting is in memory and per process (like the login limiter). A per-account lockout means someone who knows an admin email can lock that admin out of MFA for the window; the limit keys on the account, not only the address.
- Changing `AUTH_SECRET_KEY` (when `AUTH_MFA_ENCRYPTION_KEY` is unset) or `AUTH_MFA_ENCRYPTION_KEY` makes stored authenticator secrets unreadable. Set a dedicated `AUTH_MFA_ENCRYPTION_KEY` and keep it outside `data/`; after a key change run `reset-mfa` for each admin.
- TOTP protects against stolen passwords, not against a real-time phishing proxy. There is no WebAuthn.
- Verified with an independent TOTP implementation and the RFC 6238 vectors, backend tests and a Chromium run of the UI. It was **not** tested with a physical Google Authenticator app or on Windows.
- The UI has no page to regenerate recovery codes; the API supports it.

## Known limitations

- **No email**: there is no password-reset or verification email. An admin resets a password with `python -m auth.manage reset-password`. Forgot-password is deliberately not offered.
- Rate limiting and lockouts are **in memory**: they reset on restart and are not shared between processes.
- The generation slots and per-account query limits are in memory and per process, like the login limiter. A single request that Ollama never answers holds its slot until `OLLAMA_TIMEOUT` expires (the timeout is per network read, not a total deadline).
- Run as a single process. Multiple workers would not share the rate-limit state.
- The cookie is **not Secure by default** because local development uses HTTP. Set `AUTH_COOKIE_SECURE=1` behind HTTPS.
- No TLS termination, no CORS (the frontend uses the Vite proxy so requests are same-origin), no security headers middleware.
- CSRF protection relies on SameSite=Lax plus the header token.
- MFA covers administrators only (students and researchers sign in with a password, by design). No account self-service (change password / email).
- Administrator MFA limitations are listed under "Administrator two-step verification".
- Password strength uses length plus a small common-password list, not a breach database.
- The search index is rebuilt manually by an admin (not on upload).
- A local LLM can still be wrong. Citations prove which passages were supplied, not that every sentence is faithful. Answers carry a "needs review" status when no valid citation is returned.
- The search embedding model and Ollama were verified in the development sandbox only with test stand-ins (see the README test notes).

- Token counts are estimated, not taken from the model's tokenizer (`CONTEXT_BUDGET.md`, Limitations).

## Suggested next hardening

HTTPS and Secure cookies, a reverse proxy with security headers, persistent rate limiting (Redis), email-based recovery, MFA for every role, a recovery-code and device management page, session listing and revocation UI, secret rotation, automated dependency scanning.
