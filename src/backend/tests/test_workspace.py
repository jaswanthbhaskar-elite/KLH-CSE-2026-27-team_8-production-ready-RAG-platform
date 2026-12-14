"""
Workspace upgrade: query-event recording, saved answers, feedback and admin analytics.

Temporary database per test (tests/conftest.py). Ollama is a stub. Nothing here touches the real database.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import database
import main
from activity import analytics, recorder
from auth_helpers import make_account, open_session
from fake_embedder import BagOfWordsEmbedder
from llm import runtime as llm_runtime
from llm.service import Answer
from retrieval import builder, runtime
from retrieval_helpers import seed_document

TEXT = ("Attendance policy. Every student must maintain at least 75 percent attendance in each course. "
        "Students with shortage may apply for condonation. The library is open until 9 pm.")
Q = "What is the minimum attendance requirement"
GOOD = "The minimum attendance requirement is 75 percent."


class Gen:
    def __init__(self, text=GOOD, sufficient=True, boom=False):
        self.text, self.sufficient, self.boom = text, sufficient, boom

    def generate(self, question, hits):
        if self.boom:
            raise RuntimeError("boom")
        return Answer(text=self.text, sufficient=self.sufficient, cited_hits=list(hits[:1]) if self.sufficient else [],
                      context_hits=list(hits), model="stub", diagnostics=None)


class Caller:
    """A real signed-in session for one account."""

    def __init__(self, client, user):
        self.client, self.user = client, user
        self.cookies, self.headers = open_session(user)

    def call(self, method, url, **kw):
        self.client.cookies.clear()
        return self.client.request(method, url, cookies=self.cookies, headers=self.headers, **kw)

    def ask(self, q=Q, scope=("course_materials",)):
        return self.call("POST", "/query", json={"question": q, "purpose": "academic", "knowledge_scope": list(scope)})


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def world(api):
    seed_document("course_materials", "policy.txt", text=TEXT, chunk_size=1500, overlap=10)
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)
    llm_runtime.set_generator_override(Gen())
    return api


def rows(sql, *args):
    with database.get_connection() as c:
        return [dict(r) for r in c.execute(sql, args)]


def person(api, role="student"):
    return Caller(api, make_account(role))


# ------------------------------------------------------------------ recording

def test_answered_query_records_an_event_and_a_server_side_answer(world):
    s = person(world)
    body = s.ask().json()
    assert body["status"] == "answered"
    ev = rows("SELECT * FROM query_events")
    assert len(ev) == 1 and ev[0]["trace_id"] == body["trace_id"] and ev[0]["status"] == "answered"
    assert ev[0]["user_id"] == s.user.user_id and ev[0]["citation_count"] == len(body["citations"]) >= 1
    ans = rows("SELECT * FROM answers")
    assert len(ans) == 1 and ans[0]["answer"] == body["answer"] and ans[0]["question"] == Q
    assert json.loads(ans[0]["citations"]) == body["citations"]


def test_events_hold_no_question_or_answer_text(world):
    s = person(world)
    s.ask()
    blob = json.dumps(rows("SELECT * FROM query_events")).lower()
    assert "attendance" not in blob and "minimum" not in blob and "75 percent" not in blob


def test_refused_and_needs_review_are_recorded_without_an_answer(world):
    s = person(world)
    denied = s.ask(scope=("research_documents",)).json()                 # RBAC refusal
    assert denied["status"] == "refused"
    llm_runtime.set_generator_override(Gen(sufficient=False))
    insufficient = s.ask().json()
    assert insufficient["status"] == "refused" and insufficient["error_code"] == "insufficient_context"
    empty = s.ask(scope=("academic_regulations",)).json()                 # no documents in that scope
    assert empty["status"] == "needs_review"
    by_trace = {r["trace_id"]: r for r in rows("SELECT * FROM query_events")}
    assert by_trace[denied["trace_id"]]["status"] == "refused" and by_trace[denied["trace_id"]]["error_code"] is None
    assert by_trace[insufficient["trace_id"]]["error_code"] == "insufficient_context"
    assert by_trace[empty["trace_id"]]["status"] == "needs_review"
    assert rows("SELECT * FROM answers") == []


def test_rate_limited_response_is_recorded(world, monkeypatch):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "1")
    s = person(world)
    s.ask()
    second = s.ask()
    if second.status_code == 429:
        ev = {r["trace_id"]: r for r in rows("SELECT * FROM query_events")}
        assert ev[second.json()["trace_id"]]["error_code"] == "rate_limited" and ev[second.json()["trace_id"]]["http_status"] == 429


def test_unexpected_error_is_recorded_as_internal_error(world):
    llm_runtime.set_generator_override(Gen(boom=True))
    s = person(world)
    assert s.ask().status_code == 500
    ev = rows("SELECT * FROM query_events")
    assert len(ev) == 1 and ev[0]["error_code"] == "internal_error" and ev[0]["http_status"] == 500
    assert rows("SELECT * FROM answers") == []


def test_unauthenticated_and_invalid_requests_are_not_recorded(world):
    assert world.post("/query", json={"question": Q, "purpose": "academic", "knowledge_scope": ["course_materials"]}).status_code == 401
    s = person(world)
    assert s.call("POST", "/query", json={"question": "x"}).status_code == 422
    assert rows("SELECT * FROM query_events") == [] and rows("SELECT * FROM answers") == []


def test_one_trace_is_never_recorded_twice(world):
    s = person(world)
    body = s.ask().json()
    class R:  # the same finished response, recorded again
        status_code = 200
        def model_dump(self, mode=None):
            return body
    class Req:
        purpose, knowledge_scope, question = "academic", ["course_materials"], Q
    class U:
        user_id, role = s.user.user_id, "student"
        trace_id = body["trace_id"]
    recorder.record_query_outcome(U, Req, R())
    recorder.record_query_outcome(U, Req, R())
    assert len(rows("SELECT * FROM query_events")) == 1 and len(rows("SELECT * FROM answers")) == 1


def test_a_recording_failure_never_changes_the_response(world, monkeypatch):
    s = person(world)
    clean = s.ask().json()
    monkeypatch.setattr(recorder, "build_event", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
    again = s.ask()
    assert again.status_code == 200 and again.json()["status"] == "answered" and again.json()["answer"] == clean["answer"]
    assert len(rows("SELECT * FROM query_events")) == 1          # only the first was recorded


def test_old_unsaved_answers_are_purged_but_saved_ones_stay(world, monkeypatch):
    s = person(world)
    body = s.ask().json()
    s.call("POST", f"/answers/{body['trace_id']}/save")
    other = s.ask("What is the attendance requirement for the library").json()
    old = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    with database.get_connection() as c:
        c.execute("UPDATE answers SET created_at = ?", (old,))
    monkeypatch.setattr(recorder, "_last_purge", None)
    s.ask("Tell me about attendance condonation")
    left = {r["trace_id"] for r in rows("SELECT trace_id FROM answers")}
    assert body["trace_id"] not in left and other["trace_id"] not in left
    assert [a["trace_id"] for a in s.call("GET", "/saved-answers").json()["answers"]] == [body["trace_id"]]


# ------------------------------------------------------------------ saved answers

def test_save_list_and_remove(world):
    s = person(world)
    body = s.ask().json()
    r = s.call("POST", f"/answers/{body['trace_id']}/save")
    assert r.status_code == 200 and r.json()["saved"] is True
    saved = r.json()["answer"]
    assert saved["question"] == Q and saved["answer"] == body["answer"] and saved["citations"] == body["citations"]
    assert s.call("POST", f"/answers/{body['trace_id']}/save").status_code == 200       # idempotent
    listing = s.call("GET", "/saved-answers").json()
    assert listing["total"] == 1 and listing["answers"][0]["trace_id"] == body["trace_id"]
    assert s.call("DELETE", f"/answers/{body['trace_id']}/save").json()["saved"] is False
    assert s.call("GET", "/saved-answers").json()["total"] == 0
    assert s.call("DELETE", f"/answers/{body['trace_id']}/save").status_code == 404


def test_the_client_cannot_supply_what_is_saved(world):
    s = person(world)
    body = s.ask().json()
    r = s.call("POST", f"/answers/{body['trace_id']}/save",
               json={"answer": "FORGED", "question": "FORGED", "citations": [{"filename": "forged"}]})
    assert r.json()["answer"]["answer"] == body["answer"] and r.json()["answer"]["question"] == Q
    assert "FORGED" not in json.dumps(rows("SELECT * FROM saved_answers"))


def test_only_answered_responses_can_be_saved(world):
    s = person(world)
    refused = s.ask(scope=("research_documents",)).json()
    assert s.call("POST", f"/answers/{refused['trace_id']}/save").status_code == 404
    assert s.call("POST", f"/answers/{uuid4()}/save").status_code == 404
    assert s.call("POST", "/answers/not-a-uuid/save").status_code == 422


def test_users_cannot_save_or_see_each_others_answers(world):
    a, b = person(world), person(world, "researcher")
    admin = person(world, "admin")
    mine = a.ask().json()
    a.call("POST", f"/answers/{mine['trace_id']}/save")
    for other in (b, admin):
        assert other.call("POST", f"/answers/{mine['trace_id']}/save").status_code == 404
        assert other.call("DELETE", f"/answers/{mine['trace_id']}/save").status_code == 404
        assert other.call("GET", "/saved-answers").json()["answers"] == []
    assert a.call("GET", "/saved-answers").json()["total"] == 1


def test_saved_answers_require_sign_in_and_csrf(world):
    s = person(world)
    body = s.ask().json()
    assert world.get("/saved-answers").status_code == 401
    world.cookies.clear()
    assert world.post(f"/answers/{body['trace_id']}/save", cookies=s.cookies).status_code == 403    # no CSRF header
    assert world.post(f"/answers/{body['trace_id']}/save").status_code == 401


def test_a_saved_answer_survives_after_the_original_row_is_gone(world):
    s = person(world)
    body = s.ask().json()
    s.call("POST", f"/answers/{body['trace_id']}/save")
    with database.get_connection() as c:
        c.execute("DELETE FROM answers")
    saved = s.call("GET", "/saved-answers").json()["answers"][0]
    assert saved["answer"] == body["answer"] and saved["citations"] == body["citations"] and saved["question"] == Q


# ------------------------------------------------------------------ feedback

def test_feedback_create_update_and_delete(world):
    s = person(world)
    t = s.ask().json()["trace_id"]
    first = s.call("PUT", f"/answers/{t}/feedback", json={"rating": "up"})
    assert first.status_code == 200 and first.json()["feedback"]["rating"] == "up"
    second = s.call("PUT", f"/answers/{t}/feedback", json={"rating": "down", "comment": "  Missed the exception.  "})
    assert second.json()["feedback"]["rating"] == "down" and second.json()["feedback"]["comment"] == "Missed the exception."
    assert len(rows("SELECT * FROM answer_feedback")) == 1                        # updated, not duplicated
    assert s.call("PUT", f"/answers/{t}/feedback", json={"rating": "up", "comment": "   "}).json()["feedback"]["comment"] is None
    assert s.call("DELETE", f"/answers/{t}/feedback").status_code == 200
    assert rows("SELECT * FROM answer_feedback") == []
    assert s.call("DELETE", f"/answers/{t}/feedback").status_code == 404


def test_feedback_validation(world):
    s = person(world)
    t = s.ask().json()["trace_id"]
    assert s.call("PUT", f"/answers/{t}/feedback", json={"rating": "meh"}).status_code == 422
    assert s.call("PUT", f"/answers/{t}/feedback", json={"rating": "up", "comment": "x" * 501}).status_code == 422
    assert s.call("PUT", f"/answers/{t}/feedback", json={}).status_code == 422


def test_feedback_is_owner_only(world):
    a, b = person(world), person(world, "researcher")
    t = a.ask().json()["trace_id"]
    assert b.call("PUT", f"/answers/{t}/feedback", json={"rating": "up"}).status_code == 404
    assert person(world, "admin").call("PUT", f"/answers/{t}/feedback", json={"rating": "up"}).status_code == 404
    assert world.put(f"/answers/{t}/feedback", json={"rating": "up"}).status_code == 401
    assert rows("SELECT * FROM answer_feedback") == []


def test_feedback_is_separate_from_the_grounding_decision_and_stores_no_text(world):
    s = person(world)
    t = s.ask().json()["trace_id"]
    before = rows("SELECT * FROM query_events")
    s.call("PUT", f"/answers/{t}/feedback", json={"rating": "down", "comment": "wrong"})
    assert rows("SELECT * FROM query_events") == before
    assert set(rows("SELECT * FROM answer_feedback")[0]) == {"user_id", "trace_id", "rating", "comment", "created_at", "updated_at"}


def test_feedback_on_refused_response_is_not_possible(world):
    s = person(world)
    t = s.ask(scope=("research_documents",)).json()["trace_id"]
    assert s.call("PUT", f"/answers/{t}/feedback", json={"rating": "down"}).status_code == 404


def test_status_endpoint_reports_only_your_own_state(world):
    a, b = person(world), person(world, "researcher")
    t = a.ask().json()["trace_id"]
    a.call("POST", f"/answers/{t}/save")
    a.call("PUT", f"/answers/{t}/feedback", json={"rating": "up"})
    assert a.call("GET", "/answers/status", params={"ids": t}).json()["states"][t] == {"saved": True, "rating": "up", "comment": None}
    assert b.call("GET", "/answers/status", params={"ids": t}).json()["states"][t] == {"saved": False, "rating": None, "comment": None}


def test_deleting_an_account_removes_its_saved_data(world):
    s = person(world)
    t = s.ask().json()["trace_id"]
    s.call("POST", f"/answers/{t}/save")
    s.call("PUT", f"/answers/{t}/feedback", json={"rating": "up"})
    with database.get_connection() as c:
        c.execute("DELETE FROM users WHERE user_id = ?", (s.user.user_id,))
    assert rows("SELECT * FROM answers") == [] and rows("SELECT * FROM saved_answers") == [] and rows("SELECT * FROM answer_feedback") == []
    assert len(rows("SELECT * FROM query_events")) == 1          # anonymous aggregate metadata remains


# ------------------------------------------------------------------ analytics: authorization

PATHS = ["knowledge", "queries", "feedback", "usage"]


@pytest.mark.parametrize("path", PATHS)
def test_analytics_is_admin_only(world, path):
    url = f"/admin/analytics/{path}"
    assert world.get(url).status_code == 401
    for role in ("student", "researcher"):
        assert person(world, role).call("GET", url).status_code == 403
    assert person(world, "admin").call("GET", url).status_code == 200


# ------------------------------------------------------------------ analytics: calculations

def seed_event(status="answered", code=None, scopes=("course_materials",), docs=(), at=None, purpose="academic", role="student"):
    with database.get_connection() as c:
        c.execute("INSERT INTO query_events (trace_id, user_id, role, purpose, status, error_code, http_status, requested_scopes, "
                  "cited_document_ids, citation_count, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (str(uuid4()), "u-anon", role, purpose, status, code, 200, json.dumps(list(scopes)), json.dumps(list(docs)),
                   len(docs), (at or datetime.now(timezone.utc)).isoformat()))


def test_query_counts_and_reasons(world):
    database.init_db()
    for _ in range(3):
        seed_event("answered")
    seed_event("refused", "insufficient_context")
    seed_event("refused", None)
    seed_event("needs_review", "no_sources")
    q = analytics.queries()
    assert (q["total_queries"], q["answered"], q["refused"], q["needs_review"]) == (6, 3, 2, 1)
    reasons = {r["reason"]: r["count"] for r in q["not_answered_by_reason"]}
    assert reasons == {"insufficient_context": 1, "access_denied": 1, "no_sources": 1}


def test_daily_series_is_null_before_collection_began_and_zero_after(world):
    database.init_db()
    today = datetime.now(timezone.utc)
    with database.get_connection() as c:
        c.execute("UPDATE activity_meta SET value = ? WHERE key = 'collection_started_at'",
                  ((today - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),))
    seed_event("answered", at=today)
    seed_event("answered", at=today)
    seed_event("refused", "insufficient_context", at=today - timedelta(days=2))
    daily = analytics.queries()["daily"]
    assert len(daily) == 14
    assert all(d["total"] is None for d in daily[:11])                      # before collection: unknown, not zero
    assert daily[11]["total"] == 1 and daily[11]["refused"] == 1
    assert daily[12]["total"] == 0                                           # collected, nothing happened: a real zero
    assert daily[13]["total"] == 2 and daily[13]["answered"] == 2


def test_empty_database_reports_real_zeros_and_unavailable_ratio(world):
    database.init_db()
    q, f = analytics.queries(), analytics.feedback()
    assert q["total_queries"] == 0 and q["collection_started_at"]
    assert f["total"] == 0 and f["positive_ratio"]["available"] is False and "reason" in f["positive_ratio"]


def test_feedback_counts_ratio_and_recent(world):
    users = [person(world) for _ in range(3)]
    for u, rating in zip(users, ("up", "up", "down")):
        t = u.ask().json()["trace_id"]
        u.call("PUT", f"/answers/{t}/feedback", json={"rating": rating, "comment": "c" * 300 if rating == "down" else None})
    f = analytics.feedback()
    assert (f["positive"], f["negative"], f["total"]) == (2, 1, 3)
    assert f["positive_ratio"] == {"available": True, "value": round(2 / 3, 4)}
    assert len(f["recent"]) == 3 and max(len(r["comment"] or "") for r in f["recent"]) == 200
    assert all(set(r) == {"rating", "comment", "updated_at"} for r in f["recent"])


def test_knowledge_metrics_use_the_real_tables(world):
    seed_document("research_documents", "paper.txt", text="Research methods overview. " * 30, chunk_size=200, overlap=10)
    k = analytics.knowledge()
    assert k["total_documents"] == 2
    assert {d["scope"]: d["documents"] for d in k["documents_by_scope"]} == {"course_materials": 1, "research_documents": 1}
    assert k["indexed_chunks"]["value"] == rows("SELECT COUNT(*) AS n FROM chunks")[0]["n"]
    assert k["ingestion_status"]["counts"] == [{"status": "ready", "documents": 2}]
    assert len(k["recent_documents"]) == 2


def test_usage_top_scopes_documents_and_deleted_documents(world):
    doc_id, _ = seed_document("course_materials", "popular.txt", text="Popular guide text here. " * 10)
    gone = str(uuid4())
    seed_event(scopes=("course_materials",), docs=(doc_id,))
    seed_event(scopes=("course_materials", "academic_regulations"), docs=(doc_id, gone))
    seed_event(scopes=(), docs=())
    seed_event("refused", "insufficient_context", scopes=("academic_regulations",), docs=(doc_id,))   # not an answered citation
    u = analytics.usage()
    scopes = {s["scope"]: s["queries"] for s in u["top_scopes"]}
    assert scopes == {"course_materials": 2, "academic_regulations": 2, "(all authorized scopes)": 1}
    docs = {d["document_id"]: d for d in u["top_documents"]}
    assert docs[doc_id]["times_cited"] == 2 and docs[doc_id]["filename"] == "popular.txt"
    assert docs[gone]["filename"] == "(deleted document)" and docs[gone]["times_cited"] == 1
    assert len(u["recent_activity"]) == 4


def test_analytics_responses_never_contain_private_content(world):
    s = person(world)
    t = s.ask().json()["trace_id"]
    s.call("POST", f"/answers/{t}/save")
    s.call("PUT", f"/answers/{t}/feedback", json={"rating": "up"})
    admin = person(world, "admin")
    blob = "".join(admin.call("GET", f"/admin/analytics/{p}").text for p in PATHS).lower()
    for secret in ("minimum attendance", "75 percent", s.user.user_id, s.user.email.lower(), s.user.full_name.lower()):
        assert secret not in blob
    assert "user_id" not in blob and "email" not in blob


def test_existing_data_is_untouched_by_the_new_tables(tmp_path, monkeypatch):
    db_file = tmp_path / "old.db"
    monkeypatch.setenv("KNOWLEDGE_DB_PATH", str(db_file))
    from auth.schema import AUTH_SCHEMA
    from database import SCHEMA
    raw = sqlite3.connect(db_file)
    raw.executescript(SCHEMA + AUTH_SCHEMA)
    raw.execute("INSERT INTO users (user_id,email,full_name,password_hash,role,status,created_at,updated_at) "
                "VALUES ('u1','a@klh.edu.in','A','h','student','approved','t','t')")
    raw.commit()
    before = raw.execute("SELECT * FROM users").fetchall()
    raw.close()
    database.init_db()
    database.init_db()
    raw = sqlite3.connect(db_file)
    assert raw.execute("SELECT * FROM users").fetchall() == before
    assert raw.execute("SELECT COUNT(*) FROM query_events").fetchone()[0] == 0
    assert raw.execute("SELECT value FROM activity_meta WHERE key='collection_started_at'").fetchone()[0]
    raw.close()
