import env_loader  # noqa: F401  (loads backend/.env before anything reads the environment)

import logging
import time
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import database
from activity.recorder import record_query_outcome
from conversations import repository as conversation_store
from conversations import service as conversation_service
from routers.conversations import router as conversations_router
from routers.investigations import router as investigations_router
from routers.alerts import router as alerts_router
from auth.deps import AuthUser, current_user
from auth.errors import AuthError
from auth.mfa_router import mfa_router
from auth.router import admin_users_router, auth_router
from governance.access_control import check_access
from governance.audit import log_auth_event, log_decision, setup_audit_logging
from governance.purpose_control import check_purpose
from grounding import config as grounding_config
from grounding import pipeline as grounding_pipeline
from llm import config as llm_config
from llm.errors import LLMError
from llm.limits import GenerationBusy
from llm.runtime import get_generation_gate, get_generator, get_query_limiter
from retrieval.errors import RetrievalAuthorizationError, RetrievalError
from retrieval.runtime import get_retrieval_service
from routers.admin import router as admin_router
from routers.analytics import router as analytics_router
from routers.documents import router as documents_router
from routers.saved import router as saved_router
from schemas import HealthResponse, HomeResponse, QueryRequest, QueryResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("knowledge_platform")
setup_audit_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the server starts: create the SQLite tables if needed."""
    database.init_db()
    logger.info("Database ready at %s", database.get_db_path())
    yield


# ---------------------------------------------------------------------------
# Swagger / OpenAPI documentation text
# ---------------------------------------------------------------------------

API_DESCRIPTION = """
Governed AI-powered knowledge management system (**prototype**).

## Authentication

Accounts register with `POST /auth/register` and start as `pending`. An
administrator approves them in `/admin/users`. `POST /auth/login` sets an
**HttpOnly session cookie**; every unsafe request (POST, PUT, PATCH, DELETE)
must also send the `X-CSRF-Token` value returned by login or `GET /auth/me`.
Identity and role always come from the verified session, never from the request.

## Authorization flow for `POST /query`

1. **Session**. Valid cookie, live session, account `approved`, CSRF header.
2. **Request validation** (Pydantic). Bad input returns HTTP 422.
3. **Purpose limitation** for the account's role.
4. **Scope access (RBAC)**. Every requested scope must be allowed for the role.
5. **Semantic retrieval** over the *authorized* scopes only.
6. **Answer generation** with a local Ollama model, using only the retrieved
   passages. The answer cites the passages it used. If generation is not
   possible the status is `needs_review` and the retrieved sources are still returned.

Every decision is written to the audit log with its trace ID.

## Roles

| Role | Purposes | Knowledge scopes |
|---|---|---|
| student | academic, general | academic_regulations, course_materials |
| researcher | academic, research, general | research_documents, course_materials |
| admin | academic, research, general | all four scopes, plus document, user and index management |

## Prototype warning

Review `docs/SECURITY.md` for what is and is not production-ready.
"""

TAGS_METADATA = [
    {"name": "System", "description": "Service status and health checks."},
    {"name": "Authentication", "description": "Registration, sign-in, sign-out and the current session."},
    {"name": "User management", "description": "Administrator approval and suspension of accounts."},
    {"name": "Administration", "description": "Search index and language-model status (administrators only)."},
    {
        "name": "Knowledge Query",
        "description": "Governed question endpoint with identity, purpose and scope checks.",
    },
    {
        "name": "Documents",
        "description": "Administrator-only document upload, listing, inspection and deletion.",
    },
]

EXAMPLE_TRACE_ID = "3f2b8c1e-5d4a-4e7b-9a61-0c2d8e4f7a10"

QUERY_200_EXAMPLES = {
    "answered": {
        "summary": "Answer generated from cited passages",
        "value": {
            "status": "answered",
            "answer": "Students must arrive 30 minutes before the examination begins [1].",
            "citations": [{
                "document_id": "797e3183-8b1d-4f76-a7cc-91613ec683b9", "filename": "exam-rules.txt",
                "chunk_id": "797e3183-8b1d-4f76-a7cc-91613ec683b9_chunk_0000", "page_number": None,
                "score": 0.6005, "excerpt": "Examination hall rules. Students must carry their hall ticket...",
            }],
            "refusal_reason": None, "error_code": None, "model": "llama3.2:3b", "trace_id": EXAMPLE_TRACE_ID,
        },
    },
    "needs_review_ollama_down": {
        "summary": "Sources found, but Ollama is not running",
        "value": {
            "status": "needs_review", "answer": None, "citations": [],
            "refusal_reason": "The local language model service (Ollama) is not reachable.",
            "error_code": "ollama_unavailable", "model": None, "trace_id": EXAMPLE_TRACE_ID,
        },
    },
    "refused_scope": {
        "summary": "Refused: scope not permitted for the role",
        "value": {
            "status": "refused", "answer": None, "citations": [],
            "refusal_reason": "Access denied for role 'student' to scope(s): research_documents.",
            "error_code": None, "model": None, "trace_id": EXAMPLE_TRACE_ID,
        },
    },
    "refused_purpose": {
        "summary": "Refused: purpose not permitted for the role",
        "value": {
            "status": "refused", "answer": None, "citations": [],
            "refusal_reason": "Purpose 'research' is not permitted for role 'student'.",
            "error_code": None, "model": None, "trace_id": EXAMPLE_TRACE_ID,
        },
    },
}

app = FastAPI(
    title="AI Knowledge Platform",
    description=API_DESCRIPTION,
    version="2.0.0",
    openapi_tags=TAGS_METADATA,
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(mfa_router)
app.include_router(admin_users_router)
app.include_router(admin_router)
app.include_router(documents_router)
app.include_router(analytics_router)
app.include_router(saved_router)
app.include_router(conversations_router)
app.include_router(investigations_router)
app.include_router(alerts_router)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def refuse(
    trace_id: UUID,
    request: QueryRequest,
    user_id: str | None,
    role: str | None,
    stage: str,
    reason: str,
) -> QueryResponse:
    """Audit-log a denial and build the structured refusal response."""
    log_decision(
        trace_id=trace_id,
        decision="deny",
        stage=stage,
        user_id=user_id,
        role=role,
        purpose=request.purpose,
        requested_scope=request.knowledge_scope,
        reason=reason,
        response_status="refused",
        question_length=len(request.question),
    )
    return QueryResponse(
        status="refused",
        refusal_reason=reason,
        trace_id=trace_id,
    )


def query_error_response(
    http_status: int,
    status: str,
    code: str,
    reason: str,
    trace_id: UUID,
    citations: list | None = None,
    retry_after: int | None = None,
) -> JSONResponse:
    """A /query failure that is not HTTP 200: the usual /query body plus Retry-After."""
    return JSONResponse(
        status_code=http_status,
        content={
            "status": status,
            "answer": None,
            "citations": jsonable_encoder(citations or []),
            "refusal_reason": reason,
            "error_code": code,
            "model": None,
            "trace_id": str(trace_id),
        },
        headers={"Retry-After": str(retry_after)} if retry_after else None,
    )


def error_content(
    request: Request,
    trace_id: UUID,
    reason: str,
    documents_status: str,
    documents_code: str,
) -> dict:
    """
    Build the JSON body for validation and server errors.

    /documents errors use {status, error_code, reason, trace_id}.
    Every other path keeps the original /query shape.
    """
    if not request.url.path.startswith("/query"):
        return {
            "status": documents_status,
            "error_code": documents_code,
            "reason": reason,
            "trace_id": str(trace_id),
        }
    return {
        "status": "refused",
        "answer": None,
        "citations": [],
        "refusal_reason": reason,
        "error_code": documents_code,
        "model": None,
        "trace_id": str(trace_id),
    }


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """Return Pydantic validation errors in the platform's structured format."""
    trace_id = uuid4()
    problems = []
    fields = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"] if part != "body")
        fields.append(location or "body")
        problems.append(f"{location}: {error['msg']}" if location else error["msg"])

    reason = "Invalid request. " + "; ".join(problems)

    # Log field names only. The rejected input itself is never logged.
    log_decision(
        trace_id=trace_id,
        decision="invalid",
        stage="validation",
        reason="Validation failed for: " + ", ".join(fields),
        response_status="refused",
    )

    return JSONResponse(
        status_code=422,
        content=error_content(request, trace_id, reason, "rejected", "invalid_request"),
    )


@app.exception_handler(AuthError)
async def auth_error_handler(request: Request, exc: AuthError):
    """Authentication and authorization failures, in the platform's structured shape."""
    trace_id = getattr(exc, "trace_id", None) or uuid4()
    if request.url.path.startswith(("/query", "/documents", "/admin", "/investigations")):
        # Sign-in and registration failures are logged by their own endpoints.
        log_auth_event(
            trace_id=trace_id, action="access", decision="deny",
            http_status=exc.http_status, reason=f"{request.method} {request.url.path.split('/')[1]}: {exc.error_code}",
        )
    body = error_content(request, trace_id, exc.reason, exc.status, exc.error_code)
    return JSONResponse(status_code=exc.http_status, content=body, headers=exc.headers or None)


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    """Catch-all so unexpected failures never leak internals to the client."""
    trace_id = uuid4()
    logger.exception("trace_id=%s unhandled error", trace_id)
    log_decision(
        trace_id=trace_id,
        decision="error",
        stage="server",
        reason=f"Unhandled exception: {type(exc).__name__}",
        response_status="refused",
    )

    return JSONResponse(
        status_code=500,
        content=error_content(
            request,
            trace_id,
            "An internal error occurred. Please try again later.",
            "error",
            "internal_error",
        ),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get(
    "/",
    response_model=HomeResponse,
    tags=["System"],
    summary="Service status",
    description="Returns a short message confirming that the API is running.",
)
def home():
    return {
        "message": "AI Knowledge Platform is running!",
        "status": "operational",
    }


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="Health check",
    description="Lightweight liveness check for monitoring and scripts.",
)
def health():
    return {"status": "healthy"}


@app.post(
    "/query",
    response_model=QueryResponse,
    tags=["Knowledge Query"],
    summary="Submit a governed knowledge query",
    description=(
        "Requires a signed-in, approved account. Checks purpose and knowledge-scope access for the "
        "account's role, retrieves passages from the authorized scopes only, and asks the local "
        "language model to answer from them. `answered` carries the answer and only the passages it "
        "cited. `needs_review` means retrieval worked but no answer was produced (the reason and "
        "`error_code` say why, and the retrieved sources are still returned). `refused` means the "
        "request was not allowed or the documents do not contain the answer. Authorization refusals "
        "return HTTP 200; a missing or invalid session returns 401 or 403. Every response has a `trace_id`."
    ),
    response_description="Structured result: answered, refused or needs_review.",
    responses={
        200: {"content": {"application/json": {"examples": QUERY_200_EXAMPLES}}},
        422: {
            "model": QueryResponse,
            "description": "Invalid request body (structured, with a trace ID).",
        },
        429: {
            "model": QueryResponse,
            "description": (
                "This account sent too many queries (`error_code: rate_limited`). "
                "`Retry-After` says how many seconds to wait."
            ),
        },
        500: {
            "model": QueryResponse,
            "description": "Unexpected server error (generic message, with a trace ID).",
        },
        503: {
            "model": QueryResponse,
            "description": (
                "Every answer-generation slot is busy (`error_code: generation_busy`). The request is "
                "refused immediately and never queued; retry after `Retry-After` seconds."
            ),
        },
    },
)
def process_query(request: QueryRequest, background: BackgroundTasks, user: AuthUser = Depends(current_user)):
    # Every response of a signed-in account is recorded as metadata (and, for answers, stored server-side so it can
    # be saved later). The recorder never raises and only reads the finished response; see activity/recorder.py.
    # It runs AFTER the response has been sent, so a slow or locked database can never delay an answer or, above all,
    # a fast overload refusal (503). A request that raises is recorded at once: that path is rare and has no response.
    pipeline_request = request
    conversation_id = str(request.conversation_id) if request.conversation_id else None
    if conversation_id:
        # Ownership is checked before anything is retrieved or generated. Someone else's conversation looks like a missing one.
        try:
            question = conversation_service.effective_question(user.user_id, conversation_id, request.question)
        except conversation_store.ConversationFull:
            raise AuthError(409, "conversation_full", "This conversation is full. Start a new chat to keep going.")
        if question is None:
            raise AuthError(404, "conversation_not_found", "No conversation of yours was found for that ID.")
        if question != request.question:
            pipeline_request = request.model_copy(update={"question": question})
    try:
        response = _handle_query(pipeline_request, user)
    except Exception:
        record_query_outcome(user, request, None, failed=True)
        raise
    background.add_task(record_query_outcome, user, request, response)
    if conversation_id:
        background.add_task(conversation_service.record_turn, user, conversation_id, request, response)
    return response


def _handle_query(request: QueryRequest, user: AuthUser):
    # One unique trace ID per request, reused in the audit log and the response.
    # Identity and role come from the verified session (see auth/deps.py).
    trace_id = user.trace_id
    user_id, role = user.user_id, user.role

    # 0. Per-account rate limit. It runs first so that a flood costs almost nothing.
    wait = get_query_limiter().check(user_id, llm_config.query_rate_limit(), llm_config.query_rate_window())
    if wait:
        log_decision(
            trace_id=trace_id, decision="deny", stage="rate_limit", user_id=user_id, role=role,
            purpose=request.purpose, requested_scope=request.knowledge_scope,
            reason=f"More than {llm_config.query_rate_limit()} queries in {llm_config.query_rate_window():g} s.",
            response_status="refused", question_length=len(request.question),
        )
        return query_error_response(
            429, "refused", "rate_limited",
            f"Too many questions in a short time. Try again in {wait} seconds.", trace_id, retry_after=wait,
        )

    # 1. Purpose limitation
    purpose_check = check_purpose(role, request.purpose)
    if not purpose_check["allowed"]:
        return refuse(trace_id, request, user_id, role, "purpose", purpose_check["reason"])

    # 2. Knowledge scope access (RBAC)
    access_check = check_access(role, request.knowledge_scope)
    if not access_check["allowed"]:
        return refuse(trace_id, request, user_id, role, "scope", access_check["reason"])

    audit = dict(
        trace_id=trace_id, user_id=user_id, role=role, purpose=request.purpose,
        requested_scope=request.knowledge_scope, question_length=len(request.question),
    )

    # 3. Semantic retrieval. Authorization has already passed, and the service
    #    checks purpose and scope again before opening any index.
    started = time.perf_counter()
    try:
        result = get_retrieval_service().retrieve(
            role=role,
            purpose=request.purpose,
            requested_scopes=request.knowledge_scope,
            question=request.question,
        )
    except RetrievalAuthorizationError as error:  # defensive: cannot happen after steps 1-2
        return refuse(trace_id, request, user_id, role, error.stage, error.reason)
    except RetrievalError as error:
        log_decision(
            decision="error", stage="retrieval",
            reason=f"Authorization passed. Retrieval failed: {error.code}",
            response_status="needs_review",
            retrieval_ms=round((time.perf_counter() - started) * 1000), **audit,
        )
        return QueryResponse(
            status="needs_review",
            refusal_reason="Semantic retrieval is temporarily unavailable.",
            error_code="retrieval_unavailable",
            trace_id=trace_id,
        )

    retrieval_ms = round((time.perf_counter() - started) * 1000)
    sources = [hit.to_source() for hit in result.hits]
    retrieval_audit = dict(
        scopes_searched=result.scopes_searched,
        retrieved_chunk_ids=[hit.chunk_id for hit in result.hits],
        retrieval_ms=retrieval_ms, **audit,
    )

    grounding_audit: dict | None = None   # set once the grounding gate has run (text-free codes and counts)

    def with_grounding(context: dict | None) -> dict | None:
        if grounding_audit is None:
            return context
        return {**(context or {}), **grounding_audit}

    def needs_review(reason: str, code: str, log_reason: str, with_sources: bool = True, context: dict | None = None):
        log_decision(decision="allow", stage="generation", reason=log_reason,
                     response_status="needs_review", context=with_grounding(context), **retrieval_audit)
        return QueryResponse(
            status="needs_review", refusal_reason=reason, error_code=code,
            citations=sources if with_sources else [], trace_id=trace_id,
        )

    # 4. Nothing to answer from
    if not result.hits:
        if not result.index_available:
            reason, code = "Knowledge retrieval has not been configured yet.", "index_not_built"
        else:
            reason, code = "No relevant sources were found in the requested knowledge scopes.", "no_sources"
        return needs_review(reason, code, f"Authorization passed. Retrieved 0 chunk(s): {code}")

    usable = [hit for hit in result.hits if hit.score >= llm_config.min_score()]
    if not usable:
        return needs_review(
            "Passages were found, but none was similar enough to the question to answer from. "
            "The closest ones are listed as sources.",
            "low_relevance", f"Authorization passed. Retrieved {len(result.hits)} chunk(s), none above the relevance threshold.",
        )

    # 4b. Grounding gate (rule-based structural consistency check; see docs/GROUNDING.md). It runs before
    #     any generation slot is taken. In "shadow" mode (the default) it only records what it would do. In
    #     "enforce" mode it refuses or holds back what the retrieved evidence does not support. It is not a
    #     semantic verification of the answer and never replaces the checks above.
    gate = grounding_pipeline.run_gate(request.question, usable, mode=grounding_config.mode(),
                                       mode_valid=grounding_config.mode_valid())
    grounding_audit = gate.audit()
    generation_hits = usable
    enforcing = gate.mode == "enforce"
    grounding_audit["grounding_action"] = "passthrough"        # what was done with the answer (shadow: nothing)
    if gate.decision == "extractive_only" and not enforcing:
        grounding_audit.update(grounding_pipeline.extract_for(request.question, usable).audit())   # logged only
    if enforcing:
        if gate.decision == "pass":
            generation_hits = list(gate.evidence)
        elif gate.decision == "error":
            return needs_review(grounding_pipeline.refusal_text(gate.reason), "grounding_error",
                                "Answer withheld: the grounding checks failed to run.")
        elif gate.decision == "extractive_only":
            # Non-value question (D2): no model. Quote exact sentences from the retrieved passages, or say there are none.
            extract = grounding_pipeline.extract_for(request.question, usable)
            grounding_audit.update(extract.audit())
            if not extract.ok:
                grounding_audit["grounding_action"] = "refused"
                log_decision(decision="deny", stage="grounding", response_status="refused",
                             reason="Grounding gate: no_extract.", context=with_grounding(None), **retrieval_audit)
                return QueryResponse(
                    status="refused", refusal_reason=grounding_pipeline.refusal_text("no_extract"),
                    error_code="insufficient_context", citations=sources, trace_id=trace_id,
                )
            grounding_audit["grounding_action"] = "extractive"
            extract_sources = extract.sources(usable)
            log_decision(decision="allow", stage="grounding", response_status="answered",
                         reason=f"Extractive answer: {len(extract.sentences)} quoted sentence(s); no model call.",
                         context=with_grounding(None),
                         **{**retrieval_audit, "retrieved_chunk_ids": [s["chunk_id"] for s in extract_sources]})
            return QueryResponse(status="answered", answer=extract.text, citations=extract_sources, trace_id=trace_id)
        elif gate.decision == "conflict":
            return needs_review(grounding_pipeline.refusal_text(gate.reason), "conflicting_evidence",
                                "Answer withheld: applicable evidence conflicts at equal specificity.")
        else:
            log_decision(decision="deny", stage="grounding", response_status="refused",
                         reason=f"Grounding gate: {gate.reason}.", context=with_grounding(None), **retrieval_audit)
            return QueryResponse(
                status="refused", refusal_reason=grounding_pipeline.refusal_text(gate.reason),
                error_code="insufficient_context", citations=sources, trace_id=trace_id,
            )

    # 5. Answer generation (local Ollama), using only the usable passages
    #    A slot is taken without waiting. If all are busy the request is refused at once,
    #    so slow generations can never pile up request threads and starve the API.
    generation_started = time.perf_counter()
    try:
        with get_generation_gate().slot():
            answer = get_generator().generate(request.question, generation_hits)
    except GenerationBusy as busy:
        log_decision(decision="deny", stage="capacity", response_status="needs_review",
                     reason=f"All {busy.limit} answer-generation slot(s) were busy; request not queued.",
                     context=with_grounding(None), **retrieval_audit)
        return query_error_response(
            503, "needs_review", "generation_busy",
            "The answer service is busy with other questions. Try again in a few seconds. "
            "The retrieved sources are listed.", trace_id, citations=sources,
            retry_after=llm_config.BUSY_RETRY_AFTER_SECONDS,
        )
    except LLMError as error:
        return needs_review(error.reason, error.code,
                            f"Authorization passed. Retrieved {len(result.hits)} chunk(s). Generation failed: {error.code}",
                            context=getattr(error, "diagnostics", None))
    generation_ms = round((time.perf_counter() - generation_started) * 1000)
    context = getattr(answer, "diagnostics", None)   # token budget and truncation accounting (llm/budget.py)

    if not answer.sufficient:
        log_decision(decision="allow", stage="generation", response_status="refused",
                     reason=f"Model judged the passages insufficient ({generation_ms} ms).",
                     context=with_grounding(context), **retrieval_audit)
        return QueryResponse(
            status="refused",
            refusal_reason="The retrieved documents do not contain enough information to answer this question.",
            error_code="insufficient_context",
            citations=sources, model=answer.model, trace_id=trace_id,
        )

    if not answer.cited_hits:
        return needs_review(
            "The model produced an answer but did not cite any retrieved passage, so it was withheld. "
            "The retrieved passages are listed as sources.",
            "uncited_answer", f"Answer withheld: no valid citation ({generation_ms} ms).",
            context=context,
        )

    # 6. Answer validation (Slice 2b): every sentence of the model's answer must be a claim consistent with the
    #    evidence it was given or a word-for-word quotation, and its citations must point at that evidence. Rule-based
    #    structural consistency, not verification that anything is true. Shadow mode only records the outcome.
    validation = grounding_pipeline.check_answer(request.question, answer)
    grounding_audit.update(validation.audit())
    final_text, final_sources = answer.text, [hit.to_source() for hit in answer.cited_hits]
    if enforcing:
        if validation.outcome == "error":
            grounding_audit["grounding_action"] = "withheld"
            return needs_review(grounding_pipeline.VALIDATION_ERROR_TEXT, "validation_error",
                                f"Answer withheld: the answer validator failed ({generation_ms} ms).", context=context)
        if not validation.accepted:
            grounding_audit["grounding_action"] = "withheld"
            return needs_review(grounding_pipeline.ANSWER_WITHHELD_TEXT, "unsupported_answer",
                                f"Answer withheld: validation rejected it ({validation.reason}) ({generation_ms} ms).",
                                context=context)
        grounding_audit["grounding_action"] = "served"
        final_text = grounding_pipeline.served_text(answer.text, gate)
        final_sources = grounding_pipeline.validated_sources(validation, answer)

    log_decision(
        decision="allow", stage="generation", response_status="answered",
        reason=f"Answered from {len(final_sources)} cited passage(s) in {generation_ms} ms.",
        context=with_grounding(context),
        **{**retrieval_audit, "retrieved_chunk_ids": [source["chunk_id"] for source in final_sources]},
    )
    return QueryResponse(
        status="answered",
        answer=final_text,
        citations=final_sources,
        model=answer.model,
        trace_id=trace_id,
    )
