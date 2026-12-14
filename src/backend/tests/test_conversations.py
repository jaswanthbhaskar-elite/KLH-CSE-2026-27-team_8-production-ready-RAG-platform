"""
Persistent conversations: storage, ownership, role-based access, follow-ups and non-destructive migration.
Temporary database per test (tests/conftest.py); the model is a stub.
"""

import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import database
import main
from auth_helpers import make_account, open_session
from conversations import context, repository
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
    def __init__(self):
        self.seen = []

    def generate(self, question, hits):
        self.seen.append(question)
        return Answer(text=GOOD, sufficient=True, cited_hits=list(hits[:1]), context_hits=list(hits), model="stub", diagnostics=None)


class Caller:
    def __init__(self, client, user):
        self.client, self.user = client, user
        self.cookies, self.headers = open_session(user)

    def call(self, method, url, **kw):
        self.client.cookies.clear()
        return self.client.request(method, url, cookies=self.cookies, headers=self.headers, **kw)

    def ask(self, q=Q, conversation=None, scope=("course_materials",)):
        body = {"question": q, "purpose": "academic", "knowledge_scope": list(scope)}
        if conversation:
            body["conversation_id"] = conversation
        return self.call("POST", "/query", json=body)

    def start(self, title=None):
        return self.call("POST", "/conversations", json={"title": title} if title else {}).json()["conversation"]["conversation_id"]


@pytest.fixture
def gen():
    return Gen()


@pytest.fixture
def world(monkeypatch, gen):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    with TestClient(main.app, raise_server_exceptions=False) as client:
        seed_document("course_materials", "policy.txt", text=TEXT, chunk_size=1500, overlap=10)
        e = BagOfWordsEmbedder()
        builder.build_indexes(e)
        runtime.set_embedder_override(e)
        llm_runtime.set_generator_override(gen)
        yield client


def person(world, role="student"):
    return Caller(world, make_account(role))


def rows(sql, *args):
    with database.get_connection() as c:
        return [dict(r) for r in c.execute(sql, args)]


# ------------------------------------------------------------------ saving and restoring

def test_question_answer_citations_and_timestamps_are_saved(world):
    s = person(world)
    cid = s.start()
    body = s.ask(conversation=cid).json()
    assert body["status"] == "answered"
    conv = s.call("GET", f"/conversations/{cid}").json()["conversation"]
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    user_msg, ai = conv["messages"]
    assert user_msg["content"] == Q and ai["content"] == body["answer"]
    assert ai["citations"] == body["citations"] and ai["citations"]
    assert ai["status"] == "answered" and ai["trace_id"] == body["trace_id"] and ai["model"] == "stub"
    assert user_msg["created_at"] and ai["created_at"]
    assert conv["title"] == Q and conv["message_count"] == 2


def test_history_survives_logout_and_a_restart(world):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    # A new session of the same account (after logout) sees it; so does a fresh database connection (restart).
    again = Caller(world, s.user)
    assert [c["conversation_id"] for c in again.call("GET", "/conversations").json()["conversations"]] == [cid]
    assert len(rows("SELECT * FROM conversation_messages")) == 2
    database.init_db()                                   # start-up runs the schema again
    assert len(again.call("GET", f"/conversations/{cid}").json()["conversation"]["messages"]) == 2


def test_history_outlives_the_30_day_answer_purge(world):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    with database.get_connection() as c:
        c.execute("DELETE FROM answers")
    assert len(s.call("GET", f"/conversations/{cid}").json()["conversation"]["messages"]) == 2


def test_refused_outcomes_are_saved_with_their_status(world):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid, scope=("research_documents",))        # students may not search this collection
    msgs = s.call("GET", f"/conversations/{cid}").json()["conversation"]["messages"]
    assert msgs[1]["status"] == "refused" and msgs[1]["content"] and msgs[1]["citations"] == []


def test_a_query_without_conversation_id_is_unchanged_and_saves_nothing(world):
    s = person(world)
    body = s.ask().json()
    assert body["status"] == "answered"
    assert rows("SELECT * FROM conversations") == [] and rows("SELECT * FROM conversation_messages") == []


def test_http_error_responses_are_not_saved(world, monkeypatch):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "1")
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    second = s.ask(conversation=cid)
    if second.status_code == 429:
        assert len(rows("SELECT * FROM conversation_messages")) == 2


def test_failed_pipeline_does_not_break_or_save(world):
    class Boom(Gen):
        def generate(self, question, hits):
            raise RuntimeError("boom")
    llm_runtime.set_generator_override(Boom())
    s = person(world)
    cid = s.start()
    assert s.ask(conversation=cid).status_code >= 400
    assert rows("SELECT * FROM conversation_messages") == []


# ------------------------------------------------------------------ create / rename / search / delete

def test_create_rename_search_delete(world):
    s = person(world)
    cid = s.start("Attendance rules")
    s.ask(conversation=cid)
    assert s.call("PATCH", f"/conversations/{cid}", json={"title": "  Renamed   chat "}).json()["conversation"]["title"] == "Renamed chat"
    # a later answer does not overwrite the person's own title
    s.ask(q="What is the library timing", conversation=cid)
    assert s.call("GET", f"/conversations/{cid}").json()["conversation"]["title"] == "Renamed chat"
    found = s.call("GET", "/conversations", params={"q": "renamed"}).json()
    assert found["total"] == 1 and found["conversations"][0]["matched"] == "title"
    in_message = s.call("GET", "/conversations", params={"q": "condonation"}).json()
    assert in_message["total"] == 0                                    # only the question and the stub answer are stored
    in_answer = s.call("GET", "/conversations", params={"q": "75 percent"}).json()
    assert in_answer["total"] == 1 and in_answer["conversations"][0]["matched"] == "message"
    assert s.call("GET", "/conversations", params={"q": "zzz-nothing"}).json()["total"] == 0
    assert s.call("DELETE", f"/conversations/{cid}").json()["deleted"] is True
    assert s.call("GET", f"/conversations/{cid}").status_code == 404
    assert rows("SELECT * FROM conversation_messages") == []


def test_search_treats_wildcards_literally(world):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    assert s.call("GET", "/conversations", params={"q": "%"}).json()["total"] == 0
    assert s.call("GET", "/conversations", params={"q": "_"}).json()["total"] == 0


def test_blank_rename_is_rejected(world):
    s = person(world)
    cid = s.start()
    assert s.call("PATCH", f"/conversations/{cid}", json={"title": "   "}).status_code == 422
    assert s.call("PATCH", f"/conversations/{cid}", json={"title": "x" * 500}).status_code == 422


def test_list_hides_empty_conversations_and_orders_by_recent_activity(world):
    s = person(world)
    empty = s.start()
    first, second = s.start(), s.start()
    s.ask(conversation=first)
    s.ask(conversation=second)
    s.ask(q="What is the library timing", conversation=first)
    ids = [c["conversation_id"] for c in s.call("GET", "/conversations").json()["conversations"]]
    assert ids == [first, second] and empty not in ids


def test_delete_all_removes_only_my_conversations(world):
    a, b = person(world), person(world)
    ca, cb = a.start(), b.start()
    a.ask(conversation=ca)
    b.ask(conversation=cb)
    assert a.call("DELETE", "/conversations").json()["deleted"] == 1
    assert a.call("GET", "/conversations").json()["total"] == 0
    assert b.call("GET", "/conversations").json()["total"] == 1


# ------------------------------------------------------------------ ownership and authorisation

def test_other_accounts_conversations_are_not_found_for_every_operation(world):
    owner, other = person(world), person(world)
    cid = owner.start()
    owner.ask(conversation=cid)
    for method, kw in (("GET", {}), ("PATCH", {"json": {"title": "mine now"}}), ("DELETE", {})):
        r = other.call(method, f"/conversations/{cid}", **kw)
        assert r.status_code == 404 and r.json()["error_code"] == "conversation_not_found", method
    missing = other.call("GET", f"/conversations/{uuid4()}")
    assert missing.status_code == 404 and missing.json()["error_code"] == "conversation_not_found"   # same as a missing one
    assert other.call("GET", "/conversations").json()["total"] == 0
    assert other.call("GET", "/conversations", params={"q": "attendance"}).json()["total"] == 0
    # nothing of the owner's changed
    got = owner.call("GET", f"/conversations/{cid}").json()["conversation"]
    assert got["title"] == Q and len(got["messages"]) == 2


def test_cannot_ask_into_someone_elses_conversation_and_no_model_time_is_spent(world, gen):
    owner, other = person(world), person(world)
    cid = owner.start()
    r = other.ask(conversation=cid)
    assert r.status_code == 404 and r.json()["error_code"] == "conversation_not_found"
    assert gen.seen == [] and rows("SELECT * FROM conversation_messages") == []


@pytest.mark.parametrize("role", ["student", "researcher", "admin"])
def test_every_role_keeps_to_its_own_conversations_admins_included(world, role):
    owner = person(world)
    cid = owner.start()
    owner.ask(conversation=cid)
    other = person(world, role)
    assert other.call("GET", f"/conversations/{cid}").status_code == 404
    assert other.call("DELETE", f"/conversations/{cid}").status_code == 404
    assert other.call("GET", "/conversations").json()["total"] == 0


def test_requires_sign_in_and_csrf(world):
    world.cookies.clear()
    assert world.get("/conversations").status_code in (401, 403)
    assert world.post("/conversations", json={}).status_code in (401, 403)
    s = person(world)
    world.cookies.clear()
    headers = {k: v for k, v in s.headers.items() if k.lower() != "x-csrf-token"}
    r = world.post("/conversations", json={}, cookies=s.cookies, headers=headers)
    assert r.status_code in (400, 403)
    assert rows("SELECT * FROM conversations") == []


def test_unapproved_account_is_refused(world):
    pending = Caller(world, make_account("student", status="pending"))
    assert pending.call("GET", "/conversations").status_code in (401, 403)


def test_malformed_ids_are_rejected(world):
    s = person(world)
    assert s.call("GET", "/conversations/not-a-uuid").status_code == 422
    assert s.call("POST", "/query", json={"question": Q, "purpose": "academic", "conversation_id": "x"}).status_code == 422


def test_role_change_hides_old_answers_from_collections_no_longer_allowed(world):
    researcher = person(world, "researcher")
    doc_id, _ = seed_document("research_documents", "paper.txt", text="Research paper on attendance analytics.")
    cid = researcher.start()
    repository.append_turn(
        researcher.user.user_id, cid, question="paper?", purpose="research", scopes=["research_documents"],
        body={"status": "answered", "answer": "Secret research finding.", "citations": [{"document_id": doc_id, "filename": "paper.txt"}],
              "model": "stub", "trace_id": str(uuid4())})
    assert "Secret" in researcher.call("GET", f"/conversations/{cid}").json()["conversation"]["messages"][1]["content"]
    with database.get_connection() as c:
        c.execute("UPDATE users SET role = 'student' WHERE user_id = ?", (researcher.user.user_id,))
    msgs = Caller(world, database_user(researcher.user.user_id)).call("GET", f"/conversations/{cid}").json()["conversation"]["messages"]
    assert msgs[1]["redacted"] is True and "Secret" not in json.dumps(msgs) and msgs[1]["citations"] == []
    assert msgs[0]["redacted"] is False


def database_user(user_id):
    from auth import repository as auth_repository
    return auth_repository.get_user(user_id)


# ------------------------------------------------------------------ follow-ups

def test_follow_up_uses_earlier_questions_but_stores_the_users_own_words(world, gen):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    s.ask(q="What about condonation?", conversation=cid)
    assert Q in gen.seen[-1] and "condonation" in gen.seen[-1]
    stored = s.call("GET", f"/conversations/{cid}").json()["conversation"]["messages"]
    assert stored[2]["content"] == "What about condonation?"


def test_a_standalone_question_is_not_rewritten(world, gen):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    standalone = "Which documents describe the library opening hours for students"
    s.ask(q=standalone, conversation=cid)
    assert gen.seen[-1] == standalone


def test_context_rules():
    assert context.contextualize("What about labs?", []) == "What about labs?"
    out = context.contextualize("And its fees?", ["Tell me about the MBA program"])
    assert out.startswith("And its fees?") and "MBA program" in out
    assert context.contextualize("Explain the grading scheme for undergraduate laboratory courses in detail", ["x y z"]) == \
        "Explain the grading scheme for undergraduate laboratory courses in detail"
    long = context.contextualize("and that?", ["q" * 900, "r" * 900])
    assert len(long) <= context.MAX_QUESTION_CHARS


# ------------------------------------------------------------------ limits

def test_conversation_cap(world, monkeypatch):
    monkeypatch.setattr(repository, "MAX_CONVERSATIONS_PER_USER", 2)
    s = person(world)
    s.start(); s.start()
    r = s.call("POST", "/conversations", json={})
    assert r.status_code == 409 and r.json()["error_code"] == "conversation_limit"


def test_message_cap_blocks_before_the_model_runs(world, monkeypatch, gen):
    monkeypatch.setattr(repository, "MAX_MESSAGES_PER_CONVERSATION", 2)
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    calls = len(gen.seen)
    r = s.ask(conversation=cid)
    assert r.status_code == 409 and r.json()["error_code"] == "conversation_full" and len(gen.seen) == calls


def test_sequence_numbers_are_unique_and_ordered(world):
    s = person(world)
    cid = s.start()
    for _ in range(3):
        s.ask(conversation=cid)
    assert [m["seq"] for m in s.call("GET", f"/conversations/{cid}").json()["conversation"]["messages"]] == [1, 2, 3, 4, 5, 6]


def test_account_deletion_cascades(world):
    s = person(world)
    cid = s.start()
    s.ask(conversation=cid)
    with database.get_connection() as c:
        c.execute("DELETE FROM users WHERE user_id = ?", (s.user.user_id,))
    assert rows("SELECT * FROM conversations") == [] and rows("SELECT * FROM conversation_messages") == []


# ------------------------------------------------------------------ migration

def test_migration_adds_tables_only_and_is_repeatable(tmp_path, monkeypatch):
    db_file = tmp_path / "old.db"
    monkeypatch.setenv("KNOWLEDGE_DB_PATH", str(db_file))
    from auth.schema import AUTH_SCHEMA
    connection = sqlite3.connect(db_file)
    connection.executescript(database.SCHEMA + AUTH_SCHEMA)
    connection.execute(
        "INSERT INTO users (user_id, email, full_name, password_hash, role, status, created_at, updated_at) "
        "VALUES ('u1','a@klh.edu.in','A','h','student','approved','t','t')")
    connection.commit()
    before = connection.execute("SELECT * FROM users").fetchall()
    connection.close()
    database.init_db()
    database.init_db()
    connection = sqlite3.connect(db_file)
    names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"conversations", "conversation_messages"} <= names
    assert connection.execute("SELECT * FROM users").fetchall() == before
    assert connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0
