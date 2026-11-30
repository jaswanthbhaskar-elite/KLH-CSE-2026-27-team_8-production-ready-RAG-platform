"""
Administrator operations on the search system.

GET  /admin/index/status   is each scope's vector index up to date?
POST /admin/index/rebuild  rebuild the indexes from SQLite (can take a while)
GET  /admin/llm/status     is Ollama reachable and is a model ready?
"""

import logging
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth.deps import AuthUser, require_admin
from auth.errors import AuthError
from governance.audit import log_auth_event
from llm.runtime import get_generator
from retrieval import builder
from retrieval.errors import RetrievalError
from retrieval.runtime import get_embedder, get_retrieval_service

logger = logging.getLogger("knowledge_platform")
router = APIRouter(prefix="/admin", tags=["Administration"])


class ScopeIndexStatus(BaseModel):
    scope: str
    state: str
    sqlite_chunks: int
    indexed_vectors: int


class IndexStatusResponse(BaseModel):
    scopes: list[ScopeIndexStatus]
    needs_rebuild: bool
    trace_id: str


class IndexRebuildResponse(BaseModel):
    status: Literal["rebuilt"]
    model_name: str
    built: dict[str, int]
    removed: list[str]
    trace_id: str


class LLMStatusResponse(BaseModel):
    reachable: bool
    model: str | None
    model_ready: bool
    installed_models: list[str]
    error_code: str | None
    detail: str | None
    trace_id: str


def _status() -> tuple[list[ScopeIndexStatus], bool]:
    items = [ScopeIndexStatus(scope=s.scope, state=s.state, sqlite_chunks=s.sqlite_chunks,
                              indexed_vectors=s.indexed_vectors) for s in builder.index_status()]
    return items, any(item.state in {"missing", "stale", "orphaned", "damaged"} for item in items)


@router.get("/index/status", response_model=IndexStatusResponse, summary="Search index status")
def index_status(admin: AuthUser = Depends(require_admin)):
    try:
        items, needs_rebuild = _status()
    except Exception as error:  # noqa: BLE001 - never leak internals
        logger.error("trace_id=%s index status failed: %s", admin.trace_id, type(error).__name__)
        raise AuthError(500, "index_status_failed", "The index status could not be read.", "error")
    log_auth_event(trace_id=admin.trace_id, action="index_status", decision="allow", user_id=admin.user_id,
                   role=admin.role, http_status=200, reason="Read index status")
    return IndexStatusResponse(scopes=items, needs_rebuild=needs_rebuild, trace_id=str(admin.trace_id))


@router.post("/index/rebuild", response_model=IndexRebuildResponse, summary="Rebuild the search indexes")
def rebuild_index(admin: AuthUser = Depends(require_admin)):
    try:
        report = builder.build_indexes(get_embedder())
    except RetrievalError as error:
        log_auth_event(trace_id=admin.trace_id, action="index_rebuild", decision="error", user_id=admin.user_id,
                       role=admin.role, http_status=503, reason=f"Rebuild failed: {error.code}")
        raise AuthError(503, "index_rebuild_failed",
                        "The search index could not be rebuilt. Check that the embedding model is available.", "error")
    get_retrieval_service().clear_cache()
    log_auth_event(trace_id=admin.trace_id, action="index_rebuild", decision="allow", user_id=admin.user_id,
                   role=admin.role, http_status=200, reason=f"Rebuilt {len(report.built)} scope(s)")
    return IndexRebuildResponse(status="rebuilt", model_name=report.model_name, built=dict(report.built),
                                removed=list(report.removed), trace_id=str(admin.trace_id))


@router.get("/llm/status", response_model=LLMStatusResponse, summary="Language model status")
def llm_status(admin: AuthUser = Depends(require_admin)):
    result = get_generator().status()
    log_auth_event(trace_id=admin.trace_id, action="llm_status", decision="allow", user_id=admin.user_id,
                   role=admin.role, http_status=200,
                   reason="ready" if result["model_ready"] else (result["error_code"] or "not ready"))
    return LLMStatusResponse(**result, trace_id=str(admin.trace_id))
