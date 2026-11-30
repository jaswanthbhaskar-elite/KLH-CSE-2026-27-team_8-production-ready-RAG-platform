# CHANGELOG_A1: bounded answer generation (audit finding A1)

Only A1 is changed. A2 and the other audit findings are not.

## What changed

- **Generation slots.** At most `RAG_MAX_CONCURRENT_GENERATIONS` (default 2) answers are generated at once. A further `/query` gets HTTP 503 `generation_busy` immediately (never queued), with `Retry-After` and its own authorized sources. Slots are released in a `finally`, so errors and Ollama timeouts cannot leak one.
- **Per-account rate limit.** `RAG_QUERY_RATE_LIMIT` queries per `RAG_QUERY_RATE_WINDOW` seconds (default 20 per 60), keyed by the signed-in account, HTTP 429 `rate_limited`. Memory is bounded (10,000 accounts, `limit` timestamps each).
- **Model-name cache.** The installed-model lookup (`/api/tags`) is reused for `OLLAMA_MODEL_CACHE_SECONDS` (default 30; 0 = off). Only successes are cached, and a failed chat call clears it.
- **Unchanged:** authentication, roles, CSRF, scope checks, citation validation and the 200/refused behaviour. The new 429 and 503 bodies use the normal `/query` shape and are audited (`stage: rate_limit`, `stage: capacity`).
- **Frontend:** the chat shows "Server busy" and "Too many questions" (with Try again) instead of "Server error".

## Files

New: `src/backend/llm/limits.py`, `src/backend/tests/test_concurrency.py`, `src/backend/tools/measure_concurrency.py`
Changed: `src/backend/llm/{config,client,runtime}.py`, `src/backend/main.py`, `src/backend/tests/conftest.py`, `src/backend/.env.example`, `src/backend/docs/{API,AUTH_AND_LLM,SECURITY}.md`, `src/frontend/src/components/chat/Message.jsx`

## Test on Windows (PowerShell)

```powershell
Expand-Archive .\rag-platform-a1.zip -DestinationPath .\rag-platform-a1
cd .\rag-platform-a1\src\backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q                          # expect 563 passed, 8 skipped
python -m pytest tests\test_concurrency.py -v
python tools\measure_concurrency.py          # before/after style numbers, uses a stand-in model

cd ..\frontend
npm install
npm test                                     # expect 54 passing
npm run build
```

No database or secret is included. Create the first admin on the new machine:
`python -m auth.manage create-admin --email you@klh.edu.in --name "Your Name"`
(data is created under `src\backend\data\`). To keep your existing data, copy your own `src\backend\data\` folder next to the extracted project; the ZIP never overwrites it.

## Results in the development sandbox (Linux, Python 3.13)

Backend 563 passed, 8 skipped (the opt-in real-MiniLM and real-Ollama tests); frontend 54 passing and the build succeeds. 50 concurrent slow queries: 40 generations at once before, 2 after; `/health` worst case 2.7 s before, 0.18 s after (stand-in generator, one run). Not tested here: Windows itself, real Ollama, real MiniLM.
