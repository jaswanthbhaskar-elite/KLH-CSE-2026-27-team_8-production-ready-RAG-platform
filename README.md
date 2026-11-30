\# Production-Ready RAG Platform using FastAPI and React



An AI-powered knowledge management platform designed to provide governed, secure and context-aware access to institutional knowledge using Retrieval-Augmented Generation (RAG).



\## Project Information



| Detail | Information |

|---|---|

| Institution | KLH University |

| Branch | CSE |

| Academic Year | 2026â€“27 |

| Team ID | 8 |

| Project Supervisor | Dr. K. Anusha |

| Project Phase | CO1 â€“ Governance and Document Ingestion |



\## Team Members



| Name | University ID |

|---|---|

| V Deepak | 2520030503 |

| B Jaswanth Bhaskar | 2520030553 |

| C Ashesh | 2520030114 |



\## Abstract



The Production-Ready RAG Platform is designed to provide reliable and governed access to institutional knowledge. The system aims to combine document ingestion, information retrieval and AI-generated responses while enforcing role-based access control, purpose limitations and auditability.



The platform will support document uploads, text extraction, chunking, knowledge retrieval and context-grounded responses. It will prioritize security, transparency and traceability to ensure that users receive information appropriate to their access permissions.



\## Technology Stack



\- \*\*Backend:\*\* Python, FastAPI, Pydantic

\- \*\*Frontend:\*\* React (planned)

\- \*\*Database:\*\* SQLite

\- \*\*Document Processing:\*\* PyPDF

\- \*\*Testing:\*\* Pytest, HTTPX

\- \*\*API Documentation:\*\* Swagger UI / OpenAPI

\- \*\*Version Control:\*\* Git and GitHub



\## Current Project Status



\### Completed

\- FastAPI backend initialization.

\- Governed query API.

\- Role-based access control.

\- Purpose-based authorization.

\- Structured audit logging with trace IDs.

\- PDF and TXT document ingestion.

\- Text extraction and document chunking.

\- SQLite document and chunk storage.

\- Admin-only document management endpoints.

\- Automated test suite: 233 tests passed.



\### In Progress

\- Retrieval-Augmented Generation pipeline.

\- Embedding generation and vector-based retrieval.

\- Hybrid search and grounded response generation.

\- React frontend integration.

\- Evaluation and security enhancements.

## Project Structure

```text
KLH-CSE-2026-27-team_8-production-ready-RAG-platform/
¦
+-- src/
¦   +-- backend/
¦       +-- governance/
¦       +-- ingestion/
¦       +-- routers/
¦       +-- tests/
¦       +-- docs/
¦       +-- main.py
¦       +-- database.py
¦       +-- requirements.txt
¦
+-- docs/
+-- data/
+-- results/
+-- reports/
+-- README.md
+-- .gitignore
```

## Setup and Execution

### 1. Clone the repository

```bash
git clone https://github.com/jaswanthbhaskar-elite/KLH-CSE-2026-27-team_8-production-ready-RAG-platform.git
cd KLH-CSE-2026-27-team_8-production-ready-RAG-platform
```

### 2. Navigate to the backend

```bash
cd src/backend
```

### 3. Create a virtual environment

```bash
python -m venv venv
```

### 4. Activate the environment

Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

### 5. Install dependencies

```bash
pip install -r requirements.txt
```

### 6. Start the API server

```bash
uvicorn main:app --reload
```

### 7. Access API documentation

Open:

http://127.0.0.1:8000/docs

### 8. Run automated tests

```bash
python -m pytest -v
```

## Phase 4: Authentication, Admin Approval and Local LLM

Real registration and login (Argon2id, JWT in an HttpOnly cookie, CSRF token), admin approval of new accounts, and grounded answer generation with a **local Ollama model**. Full guide, setup commands and checklist: `src/backend/docs/AUTH_AND_LLM.md`. Security limits: `src/backend/docs/SECURITY.md`.

Quick start (Windows PowerShell):

```powershell
cd src\backend
pip install -r requirements.txt
python -m auth.manage create-admin --email you@klh.edu.in --name "Your Name"
uvicorn main:app --reload
# second terminal
cd src\frontend
npm install
npm run dev
```

Ollama must be installed and running separately (`ollama list` shows installed models; set `$env:OLLAMA_MODEL`). No model is downloaded automatically.

### Administrator sign-in

Students sign in at `/login`. Administrators sign in at `/login/admin` with their password and a 6-digit code from an authenticator app (TOTP, works with Google Authenticator). The first sign-in guides the administrator through set-up and shows 10 one-time recovery codes. If both phone and codes are lost: `python -m auth.manage reset-mfa --email <admin>`. See `src/backend/docs/SECURITY.md`.

## Security Note

Authentication is real but this is an academic project, not a certified production system. There is no email recovery, rate limiting is in memory, and the cookie is not Secure unless `AUTH_COOKIE_SECURE=1` behind HTTPS. See `src/backend/docs/SECURITY.md`.

## Documentation

- `src/backend/docs/AUTH_AND_LLM.md`
- `src/backend/docs/SECURITY.md`
- `src/backend/docs/CONTEXT_BUDGET.md`
- `src/backend/docs/API.md`
- `src/backend/docs/RETRIEVAL.md`
- `src/backend/docs/DOCUMENT_INGESTION.md`
- `src/backend/docs/SECURITY_REVIEW.md`

\## Repository



GitHub: https://github.com/jaswanthbhaskar-elite/KLH-CSE-2026-27-team_8-production-ready-RAG-platform



\---



\*\*Project Supervisor:\*\* Dr. K. Anusha

\*\*KLH University | CSE | Academic Year 2026â€“27\*\*
