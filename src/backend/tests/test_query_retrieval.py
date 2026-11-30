"""
End-to-end tests: POST /query with semantic retrieval.

Documents are uploaded through the real /documents API, indexed with the fake
embedder, then queried. This proves the whole chain, including that RBAC and
purpose checks decide what retrieval is allowed to touch.
"""

import logging
from uuid import UUID

import pytest
from auth_helpers import LegacyClient as TestClient

import main
from fake_embedder import BagOfWordsEmbedder, ExplodingEmbedder
from retrieval import builder, runtime
from retrieval.errors import EmbeddingError
from retrieval_helpers import seed_document

RESPONSE_KEYS = {"status", "answer", "citations", "refusal_reason", "error_code", "model", "trace_id"}
SOURCE_KEYS = {"document_id", "filename", "chunk_id", "page_number", "score", "excerpt"}

FEES = "Tuition fees must be paid before the semester registration deadline each year"
RESEARCH = "Research ethics approval is required before collecting data from human participants"
ADMIN_ONLY = "TOPSECRET administrative budget committee approves departmental spending"


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def ask(client, question="when is the tuition fee deadline", user_id="student001",
        purpose="academic", scope=("course_materials",)):
    return client.post(
        "/query",
        json={"question": question, "user_id": user_id, "purpose": purpose,
              "knowledge_scope": list(scope)},
    )


def upload(client, name, text, scope):
    response = client.post(
        "/documents/upload",
        data={"user_id": "admin001", "knowledge_scope": scope},
        files={"file": (name, text.encode(), "text/plain")},
    )
    assert response.status_code == 201, response.text
    return response.json()["document_id"]


@pytest.fixture
def indexed(client):
    """Three documents uploaded through the API, then indexed with the fake embedder."""
    fake = BagOfWordsEmbedder()
    ids = {
        "fees": upload(client, "fees.txt", FEES, "course_materials"),
        "research": upload(client, "ethics.txt", RESEARCH, "research_documents"),
        "admin": upload(client, "budget.txt", ADMIN_ONLY, "administrative_documents"),
    }
    builder.build_indexes(fake)
    runtime.set_embedder_override(fake)
    return ids


# ---------------------------------------------------------------------------
# Behaviour is unchanged when there is no index
# ---------------------------------------------------------------------------

def test_without_an_index_the_original_needs_review_response_is_unchanged(client):
    runtime.set_embedder_override(ExplodingEmbedder())  # must never be used
    response = ask(client)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body["status"] == "needs_review"
    assert body["answer"] is None
    assert body["citations"] == []
    assert body["refusal_reason"] == "Knowledge retrieval has not been configured yet."


# ---------------------------------------------------------------------------
# Successful retrieval
# ---------------------------------------------------------------------------

def test_authorized_query_returns_sources_but_no_generated_answer(client, indexed):
    response = ask(client, question="when must I pay the tuition fee")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    # The default test generator behaves like "Ollama is not running":
    # retrieval still works and the sources are returned, but no answer is made up.
    assert body["status"] == "needs_review"
    assert body["answer"] is None
    assert body["error_code"] == "ollama_unavailable"
    assert "Ollama" in body["refusal_reason"]
    assert UUID(body["trace_id"]).version == 4

    assert len(body["citations"]) == 1
    source = body["citations"][0]
    assert set(source) == SOURCE_KEYS
    assert source["document_id"] == indexed["fees"]
    assert source["filename"] == "fees.txt"
    assert source["chunk_id"] == f"{indexed['fees']}_chunk_0000"
    assert source["page_number"] is None
    assert source["excerpt"].startswith("Tuition fees")
    assert 0 < source["score"] <= 1


def test_researcher_gets_research_sources(client, indexed):
    body = ask(client, "research ethics approval", user_id="researcher001", purpose="research",
               scope=("research_documents",)).json()
    assert [s["document_id"] for s in body["citations"]] == [indexed["research"]]


def test_admin_can_retrieve_administrative_documents(client, indexed):
    body = ask(client, "administrative budget committee", user_id="admin001", purpose="general",
               scope=("administrative_documents",)).json()
    assert [s["filename"] for s in body["citations"]] == ["budget.txt"]


def test_pdf_page_numbers_reach_the_api_response(client):
    seed_document("course_materials", "handbook.pdf",
                  pages=["welcome page", "scholarship eligibility application rules"])
    fake = BagOfWordsEmbedder()
    builder.build_indexes(fake)
    runtime.set_embedder_override(fake)
    source = ask(client, "scholarship eligibility application").json()["citations"][0]
    assert source["page_number"] == 2
    assert source["filename"] == "handbook.pdf"


def test_indexed_scope_with_no_matching_documents_says_so(client, indexed):
    # Delete the only course document after indexing: the stale vector is filtered out.
    client.delete(f"/documents/{indexed['fees']}", params={"user_id": "admin001"})
    body = ask(client).json()
    assert body["status"] == "needs_review"
    assert body["citations"] == []
    assert body["refusal_reason"] == "No relevant sources were found in the requested knowledge scopes."


def test_deleted_documents_disappear_from_results_immediately(client, indexed):
    assert ask(client, FEES).json()["citations"]
    assert client.delete(f"/documents/{indexed['fees']}", params={"user_id": "admin001"}).status_code == 200
    assert ask(client, FEES).json()["citations"] == []


# ---------------------------------------------------------------------------
# Authorization happens BEFORE retrieval
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "kwargs, reason_part",
    [
        (dict(purpose="research"), "not permitted for role 'student'"),
        (dict(scope=("research_documents",)), "Access denied"),
        (dict(scope=("course_materials", "administrative_documents")), "administrative_documents"),
    ],
    ids=["bad-purpose", "forbidden-scope", "one-forbidden-scope-refuses-all"],
)
def test_refused_requests_never_touch_the_embedder_or_indexes(client, indexed, kwargs, reason_part):
    runtime.set_embedder_override(ExplodingEmbedder())  # fails the test if embedding is attempted
    response = ask(client, **kwargs)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "refused"
    assert body["citations"] == []
    assert reason_part in body["refusal_reason"]


def test_student_cannot_read_research_or_admin_content_even_by_asking_for_it(client, indexed):
    for scope in ("research_documents", "administrative_documents"):
        body = ask(client, "research ethics TOPSECRET budget", scope=(scope,)).json()
        assert body["status"] == "refused"
    allowed = ask(client, "research ethics TOPSECRET budget human participants").json()
    texts = str(allowed["citations"])
    assert "TOPSECRET" not in texts and "ethics approval" not in texts


def test_student_asking_for_all_scopes_is_refused_not_silently_narrowed(client, indexed):
    body = ask(client, scope=("course_materials", "research_documents", "administrative_documents")).json()
    assert body["status"] == "refused"
    assert body["citations"] == []


def test_validation_errors_still_return_the_structured_422(client, indexed):
    response = client.post("/query", json={"question": "hi", "user_id": "student001",
                                           "purpose": "academic", "knowledge_scope": ["course_materials"]})
    assert response.status_code == 422
    assert set(response.json()) == RESPONSE_KEYS


# ---------------------------------------------------------------------------
# Audit logging and trace IDs
# ---------------------------------------------------------------------------

def test_one_audit_event_per_query_with_retrieval_details(client, indexed, audit_log):
    body = ask(client, "when must I pay the tuition fee").json()
    events = [e for e in audit_log.events if e["trace_id"] == body["trace_id"]]
    assert len(events) == 1
    event = events[0]
    assert event["event"] == "request_decision"
    assert event["decision"] == "allow"
    assert event["stage"] == "generation"
    assert event["role"] == "student"
    assert event["scopes_searched"] == ["course_materials"]
    assert event["retrieved_chunk_ids"] == [s["chunk_id"] for s in body["citations"]]
    assert event["retrieved_count"] == 1
    assert isinstance(event["retrieval_ms"], int)
    assert event["response_status"] == "needs_review"


def test_audit_log_and_python_logs_never_contain_question_or_document_text(client, indexed, audit_log, caplog):
    caplog.set_level(logging.DEBUG)
    question = "ZEBRAQUESTION tuition fee deadline"
    ask(client, question)
    ask(client, question, scope=("research_documents",))           # refused
    ask(client, "TOPSECRET budget", user_id="admin001", scope=("administrative_documents",))

    everything = "\n".join(audit_log.raw) + "\n" + caplog.text
    assert "ZEBRAQUESTION" not in everything
    assert "TOPSECRET" not in everything
    assert "Tuition fees must be paid" not in everything


def test_refused_query_logs_no_retrieval_details(client, indexed, audit_log):
    body = ask(client, scope=("research_documents",)).json()
    event = [e for e in audit_log.events if e["trace_id"] == body["trace_id"]][0]
    assert event["decision"] == "deny"
    assert event["stage"] == "scope"
    assert event["scopes_searched"] == []
    assert event["retrieved_chunk_ids"] == []
    assert event["retrieved_count"] is None


def test_every_retrieval_response_has_a_unique_trace_id(client, indexed):
    traces = {ask(client).json()["trace_id"] for _ in range(10)}
    assert len(traces) == 10
    assert all(UUID(t).version == 4 for t in traces)


# ---------------------------------------------------------------------------
# Failures degrade safely
# ---------------------------------------------------------------------------

def test_damaged_index_returns_needs_review_without_internals(client, indexed, isolated_index_dir, audit_log):
    (isolated_index_dir / "course_materials.index.faiss").write_bytes(b"damaged")
    response = ask(client)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "needs_review"
    assert body["citations"] == []
    assert body["refusal_reason"] == "Semantic retrieval is temporarily unavailable."
    assert "index_corrupt" not in response.text and "faiss" not in response.text.lower()

    event = [e for e in audit_log.events if e["trace_id"] == body["trace_id"]][0]
    assert event["decision"] == "error" and event["stage"] == "retrieval"
    assert "index_corrupt" in event["reason"]


def test_embedding_failure_returns_needs_review(client, indexed):
    class Broken(BagOfWordsEmbedder):
        def embed_query(self, text):
            raise EmbeddingError("embedding_failed", "The embedding model failed.")

    runtime.set_embedder_override(Broken())
    body = ask(client).json()
    assert body["status"] == "needs_review"
    assert body["refusal_reason"] == "Semantic retrieval is temporarily unavailable."


def test_index_built_by_a_different_model_is_not_used(client, indexed):
    runtime.set_embedder_override(BagOfWordsEmbedder(model_name="some/other-model"))
    body = ask(client).json()
    assert body["citations"] == []
    assert body["refusal_reason"] == "Semantic retrieval is temporarily unavailable."


def test_real_model_is_not_loaded_when_the_index_does_not_match(client, indexed):
    # No override: the API would create the real SentenceTransformerEmbedder. Its model
    # name differs from the fake index, so the mismatch is caught BEFORE any model loads.
    runtime.set_embedder_override(None)
    body = ask(client).json()
    assert body["status"] == "needs_review"
    assert body["refusal_reason"] == "Semantic retrieval is temporarily unavailable."
    assert runtime._embedder is None or runtime._embedder._model is None


def test_database_error_during_lookup_returns_needs_review(client, indexed, monkeypatch):
    import sqlite3

    import database

    import sys

    real_connection = database.get_connection

    def broken_connection():
        # Sign-in checks (auth) must keep working; only the retrieval lookup fails.
        if sys._getframe(1).f_globals["__name__"] == "retrieval.repository":
            raise sqlite3.OperationalError("database is locked: C:\\secret\\path")
        return real_connection()

    monkeypatch.setattr(database, "get_connection", broken_connection)
    response = ask(client)
    assert response.status_code == 200
    assert response.json()["refusal_reason"] == "Semantic retrieval is temporarily unavailable."
    assert "secret" not in response.text


# ---------------------------------------------------------------------------
# Command-line tool
# ---------------------------------------------------------------------------

def test_cli_builds_indexes_and_prints_only_counts(monkeypatch, capsys, isolated_index_dir):
    from retrieval import build_index

    seed_document("course_materials", "a.txt", text="CLISECRET fee text")
    monkeypatch.setattr(build_index, "SentenceTransformerEmbedder", lambda model=None: BagOfWordsEmbedder())

    assert build_index.main([]) == 0
    output = capsys.readouterr().out
    assert "built course_materials: 1 vector(s)" in output
    assert "CLISECRET" not in output
    assert (isolated_index_dir / "course_materials.index.faiss").exists()


def test_cli_status_shows_whether_a_rebuild_is_needed(monkeypatch, capsys):
    from retrieval import build_index

    seed_document("course_materials", "a.txt", text="some text")
    assert build_index.main(["--status"]) == 0
    output = capsys.readouterr().out
    assert "missing" in output and "Rebuild needed for: course_materials" in output

    builder.build_indexes(BagOfWordsEmbedder())
    assert build_index.main(["--status"]) == 0
    assert "Rebuild needed" not in capsys.readouterr().out


def test_cli_reports_embedding_errors_cleanly(monkeypatch, capsys):
    from retrieval import build_index

    class Missing:
        def __init__(self, model=None):
            self.model_name = "x"

        def embed_texts(self, texts):
            raise EmbeddingError("embedding_dependency_missing", "The embedding library is not installed.")

    seed_document("course_materials", "a.txt", text="some text")
    monkeypatch.setattr(build_index, "SentenceTransformerEmbedder", Missing)
    assert build_index.main([]) == 1
    error_output = capsys.readouterr().err
    assert "embedding_dependency_missing" in error_output
    assert "Traceback" not in error_output
