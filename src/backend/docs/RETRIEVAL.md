# Semantic Retrieval (Phase 2)

How a question is turned into an embedding and matched against the stored document chunks,
**after** the existing RBAC and purpose checks have passed.

**Not part of this phase:** LLM answer generation, BM25 / hybrid search, re-ranking, frontend.

## 1. Flow

```text
POST /query
   |
   |  1. Pydantic validation          (existing)
   |  2. identity -> role             (existing)
   |  3. purpose limitation           (existing)
   |  4. scope RBAC                   (existing)
   v
 retrieval/service.py  retrieve(role, purpose, scopes, question)
   |  A. purpose + scope checked AGAIN. Failure = nothing below runs.
   |  B. validate question and top_k
   |  C. open ONLY the indexes of the authorized scopes
   |  D. embed the question           (model loaded here, first use only)
   |  E. FAISS search in each opened index (top_k x 3 candidates)
   |  F. look every hit up in SQLite; drop stale or mismatched hits
   |  G. sort by similarity, keep top_k
   v
 response: status needs_review + citations (sources), no answer
 audit:    ONE request_decision event incl. scopes searched and chunk IDs
```

## 2. Files

```text
src/backend/retrieval/
  config.py        model name, top_k, index folder, limits
  errors.py        RetrievalError, EmbeddingError, VectorIndexError, RetrievalAuthorizationError
  embedder.py      Embedder interface + SentenceTransformerEmbedder (all-MiniLM-L6-v2)
  vector_index.py  ScopeIndex: build, search, save, load (one FAISS index per scope)
  repository.py    read-only SQLite lookups (chunks joined with documents)
  builder.py       build_indexes(), index_status()
  service.py       RetrievalService.retrieve()  <- authorization lives here
  runtime.py       shared service + embedder used by the API
  build_index.py   command-line tool
```

`main.py` only calls `get_retrieval_service().retrieve(...)` and formats the response.
No embedding or search logic lives in the route.

## 3. Choices and why

| Choice | Reason |
|---|---|
| **all-MiniLM-L6-v2** via `sentence-transformers` | Free, local, about 90 MB, 384-dimension vectors, good quality for its size, runs on CPU. Your preferred model. |
| **FAISS `IndexFlatIP` on unit vectors** | Inner product of unit vectors = cosine similarity. "Flat" = exact search with no tuning. Fast enough for tens of thousands of chunks. |
| **One index per knowledge scope** | A user's search never even opens a scope they cannot access. Searching one big index and filtering afterwards can leak through ranking and can return too few results. |
| **Index stores IDs only** | Each vector maps to `chunk_id` and `document_id`. Text, filename, page and scope are read from SQLite, which stays the single source of truth. |
| **Re-checking hits against SQLite** | A deleted document, or one moved to another scope, can never be returned from an old index. |
| **Index files written with `faiss.serialize_index` + Python I/O** | `faiss.write_index` can fail on non-ASCII Windows paths. |
| **SHA-256 of the index file in its metadata** | Detects a damaged or partly written index before FAISS parses it. This is an integrity check, not tamper-proofing (someone who can edit both files can edit the hash too). |
| **Index records its model name and dimension** | An index built by one model cannot be searched with vectors from another. |
| **Lazy model loading** | Importing the app, refused requests, and scopes with no index never load the model. |
| **`trust_remote_code=False`** | No code from the model repository is executed. |
| **Manual indexing (CLI)** | Loading the model during an upload would slow every upload and make the ingestion tests depend on a model. See limitations. |

## 4. Using it (PowerShell, from `src\backend`)

```powershell
pip install -r requirements.txt          # adds numpy, faiss-cpu, sentence-transformers

python -m retrieval.build_index --status # which scopes are indexed, which are stale
python -m retrieval.build_index          # build or rebuild all indexes (first run downloads ~90 MB)

uvicorn main:app --reload
```

Run `python -m retrieval.build_index` again after uploading or deleting documents to make new
uploads searchable. Deleted documents stop appearing immediately, even before a rebuild.

Optional settings (environment variables): `EMBEDDING_MODEL`, `RETRIEVAL_INDEX_DIR`,
`HF_HUB_OFFLINE=1` (forbid network use once the model is cached).

Index files are written to `src\backend\data\index\` (Git-ignored):
`<scope>.index.faiss` and `<scope>.index.json`.

## 5. Security properties and how they are enforced

| Requirement | Enforcement | Tested by |
|---|---|---|
| Authorization before retrieval | `RetrievalService.retrieve` calls `check_purpose` and `check_access` first and raises before opening any index or loading the model | `test_forbidden_scopes_are_refused_before_anything_is_opened`, `test_refused_requests_never_touch_the_embedder_or_indexes` |
| One forbidden scope refuses the whole request | `check_access` semantics are reused unchanged. Nothing is silently narrowed | `test_student_asking_for_all_scopes_is_refused_not_silently_narrowed` |
| Unauthorized documents never appear | Only authorized scopes' indexes are opened, **and** every hit's current scope in SQLite is re-checked against the allowed set | `test_a_student_never_sees_documents_from_other_scopes`, `test_forged_entry_pointing_at_a_forbidden_scopes_chunk_is_ignored` |
| Only requested indexes are opened | Spy test records which index files are loaded | `test_only_the_requested_scopes_indexes_are_ever_opened` |
| No sensitive content in logs | Audit events carry scope names, chunk IDs, counts and timings only. The question is logged as a length | `test_audit_log_and_python_logs_never_contain_question_or_document_text` |
| Index files contain no text | Metadata holds only IDs | `test_index_metadata_never_contains_chunk_text` |
| Existing audit and trace behaviour | Still exactly one `request_decision` event per query with the response's `trace_id` | existing audit tests plus `test_one_audit_event_per_query_with_retrieval_details` |
| Failures do not leak internals | `RetrievalError` becomes a generic `needs_review` message; the code appears only in the audit log | `test_damaged_index_returns_needs_review_without_internals` |

## 6. Compatibility check (Python 3.14, Windows)

Checked with `pip --dry-run --python-version 3.14 --platform win_amd64 --only-binary=:all:`:
`faiss-cpu` 1.16.0, `numpy` 2.5.4, `sentence-transformers` 6.3.0 and `torch` 2.15.0 all have
Windows x64 wheels for Python 3.14. This proves a wheel exists, **not** that it runs on a given
machine. The automated tests ran on Python 3.13 (Linux). ARM Windows was not checked.

## 7. Known limitations

1. **Indexing is manual.** New uploads are not searchable until `python -m retrieval.build_index`
   is run. Automatic indexing on upload is the natural next step.
2. **Full rebuild.** Every build re-embeds all chunks. Fine for a prototype; incremental updates
   would need an updatable index.
3. **Stale-index protection is read-time only.** Deleted or moved documents are filtered out, but
   the index file still holds their vectors until the next rebuild.
4. **Retrieval quality was not measured here.** The test suite uses a fake word-hash embedder, so
   it proves the pipeline, ranking mechanics and security, not semantic quality. Run
   `$env:RUN_REAL_EMBEDDING_TESTS = "1"; pytest tests/test_real_model.py -v` with the real model. This sandbox
   could not download it.
5. **Pure vector search.** No keyword (BM25) component, no re-ranking, no minimum-score cutoff, so
   a question always returns the nearest chunks even when none are truly relevant.
6. **Chunks do not cross pages** (from ingestion), which can split an answer across two chunks.
7. **Excerpts are returned to the caller.** Citations include the first 200 characters of each
   chunk. This is authorized content, but the API response is not logged anywhere.
8. **The embedding model is loaded in the API process** on the first retrieval. This can take
   several seconds and noticeable memory (PyTorch is large), so the first query after startup is slow.
9. **Authentication is still the placeholder** `user_id`. Retrieval is exactly as trustworthy as
   the identity it is given.
10. **Index integrity is not authenticity.** The SHA-256 detects accidents, not an attacker with
    write access to `data/index/`.
