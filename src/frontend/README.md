# Frontend (React + Vite)

A dark, responsive web app for the RAG platform backend in `src/backend`.
It does not change the backend. Every request uses an endpoint that already exists.

## Run it

Open two PowerShell windows.

**Backend** (from the repository root):

```powershell
cd src\backend
.\venv\Scripts\Activate.ps1
uvicorn main:app --reload
```

**Frontend**:

```powershell
cd src\frontend
npm install
Copy-Item .env.example .env   # optional, defaults already work
npm run dev
```

Open http://localhost:5173.

Production build and preview (also proxies `/api` to the backend):

```powershell
npm run build
npm run preview               # http://localhost:4173
```

Logic tests (API layer, role helpers, conversation storage):

```powershell
npm test
```

## Make documents searchable

Uploads are stored right away, but search only sees them after the index is rebuilt:

```powershell
cd src\backend
python -m retrieval.build_index
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_PROXY_TARGET` | `http://127.0.0.1:8000` | Where the Vite dev/preview server forwards `/api`. |
| `VITE_API_BASE_URL` | `/api` | URL prefix the browser calls. Set to a full backend URL only if the backend enables CORS. |

The backend has no CORS configuration, so the app calls `/api/...` on its own origin and Vite forwards it
(removing the `/api` prefix). Nothing secret is stored in the frontend.

## What it does

- **Chat** (`POST /query`): sends question, purpose and collections. The backend currently returns `needs_review`
  with retrieved passages, because answer generation is not built. The UI says so and shows the passages as sources
  with filename, page (when present), relevance score and the 200-character excerpt the backend returns.
  It never invents an answer or a citation. Refusals and errors show the backend's reason and trace ID.
- **Documents** (admin only: `GET/POST/DELETE /documents`): upload PDF/TXT with progress, list, details with passage
  previews, delete with confirmation.
- **Roles**: a development identity picker (`student001`, `researcher001`, `admin001`). The UI hides what a role
  cannot use, mirroring `src/config/roles.js`. These are hints only; the backend enforces access on every request.

## Security note

The backend trusts the `user_id` it is sent. There is no password or token, so anyone can choose any role.
This is a prototype mechanism, not production authentication. Conversation history is kept per user ID in
`sessionStorage` and disappears when the tab closes.

## Structure

```
src/
  api/          fetch/XHR client, query + documents APIs, error normalisation
  components/   chat/, documents/, layout/, common/
  config/       role and collection policy mirror
  context/      identity, conversations, toasts
  hooks/        health polling, documents, media query, dismiss
  pages/        ChatPage, DocumentsPage
  styles/       tokens, base, common, layout, chat, documents
  utils/        formatting, conversation storage
tests/          node --test suites for the pure logic
```
