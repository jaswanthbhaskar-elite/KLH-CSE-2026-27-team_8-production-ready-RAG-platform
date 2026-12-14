"""
A1: the API stays responsive while the local model is slow.

Covers the generation gate (bounded, never queues, always releases), the per-account
query rate limiter (independent per user, bounded memory), the cached model name, and
a live-server test where more queries than slots run at once while /health is probed.
Ollama is never contacted: generators are stand-ins and the HTTP side is httpx.MockTransport.
"""

import socket
import threading
import time
from uuid import UUID

import httpx
import pytest
import uvicorn
from auth_helpers import LegacyClient, make_account, open_session

import main
from fake_embedder import BagOfWordsEmbedder
from llm import client as ollama
from llm import config as llm_config
from llm import runtime as llm_runtime
from llm.errors import GenerationTimeout, LLMUnavailable
from llm.limits import GenerationBusy, GenerationGate, QueryRateLimiter
from llm.service import Answer, OllamaGenerator
from llm_helpers import FakeOllama, reply
from retrieval import builder, runtime
from retrieval_helpers import seed_document

QUESTION = "when must I pay the tuition fee"
FEES = "Tuition fees must be paid before the semester registration deadline each year"
BODY = {"question": QUESTION, "purpose": "academic", "knowledge_scope": ["course_materials"]}


# ============================ generation gate ============================

def test_gate_allows_up_to_the_limit_then_refuses_immediately():
    gate = GenerationGate(2)
    with gate.slot(), gate.slot():
        assert gate.in_use == 2
        started = time.perf_counter()
        with pytest.raises(GenerationBusy) as busy:
            with gate.slot():
                pytest.fail("a third slot must not be granted")
        assert time.perf_counter() - started < 0.2      # no waiting, no queue
        assert busy.value.limit == 2
    assert gate.in_use == 0


def test_gate_slot_is_released_after_an_exception():
    gate = GenerationGate(1)
    for _ in range(50):                                   # a leak of even one slot would show up here
        with pytest.raises(RuntimeError):
            with gate.slot():
                raise RuntimeError("generator crashed")
    assert gate.in_use == 0
    with gate.slot():
        assert gate.in_use == 1


def test_gate_never_exceeds_the_limit_under_thread_contention():
    gate = GenerationGate(3)
    state = {"now": 0, "peak": 0, "granted": 0, "busy": 0}
    lock = threading.Lock()

    def worker():
        for _ in range(40):
            try:
                with gate.slot():
                    with lock:
                        state["now"] += 1
                        state["granted"] += 1
                        state["peak"] = max(state["peak"], state["now"])
                    time.sleep(0.001)
                    with lock:
                        state["now"] -= 1
            except GenerationBusy:
                with lock:
                    state["busy"] += 1

    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert state["peak"] <= 3
    assert state["granted"] + state["busy"] == 12 * 40
    assert state["busy"] > 0 and gate.in_use == 0


def test_the_gate_size_comes_from_the_environment(monkeypatch):
    assert llm_config.max_concurrent_generations() == 2                      # default
    assert llm_runtime.get_generation_gate().limit == 2
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "5")
    assert llm_runtime.get_generation_gate().limit == 5
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "0")                 # nonsense is raised to 1
    assert llm_runtime.get_generation_gate().limit == 1
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "many")
    assert llm_runtime.get_generation_gate().limit == 2


# ============================ query rate limiter ============================

def test_rate_limiter_allows_the_limit_then_reports_a_wait():
    limiter = QueryRateLimiter()
    assert [limiter.check("u1", 3, 60) for _ in range(3)] == [0, 0, 0]
    wait = limiter.check("u1", 3, 60)
    assert 1 <= wait <= 61


def test_rate_limiter_counts_each_user_separately():
    limiter = QueryRateLimiter()
    for _ in range(3):
        assert limiter.check("alice", 3, 60) == 0
    assert limiter.check("alice", 3, 60) > 0
    assert limiter.check("bob", 3, 60) == 0          # alice's flood does not touch bob
    assert limiter.check("carol", 3, 60) == 0


def test_rate_limiter_window_expires(monkeypatch):
    import llm.limits as limits_module

    clock = {"now": 1000.0}
    monkeypatch.setattr(limits_module.time, "monotonic", lambda: clock["now"])
    limiter = QueryRateLimiter()
    for _ in range(2):
        assert limiter.check("u", 2, 10) == 0
    assert limiter.check("u", 2, 10) > 0
    clock["now"] += 10.5
    assert limiter.check("u", 2, 10) == 0


def test_a_refused_request_is_not_counted_so_a_flood_cannot_extend_its_own_block(monkeypatch):
    import llm.limits as limits_module

    clock = {"now": 0.0}
    monkeypatch.setattr(limits_module.time, "monotonic", lambda: clock["now"])
    limiter = QueryRateLimiter()
    for _ in range(2):
        limiter.check("u", 2, 10)
    for _ in range(500):
        assert limiter.check("u", 2, 10) > 0
    assert len(limiter._events["u"]) == 2             # per-key memory is capped by the limit
    clock["now"] = 10.5
    assert limiter.check("u", 2, 10) == 0


def test_rate_limiter_memory_is_bounded_by_the_key_cap():
    limiter = QueryRateLimiter(max_keys=50)
    for number in range(5000):
        limiter.check(f"user-{number}", 20, 60)
    assert len(limiter) <= 50


def test_rate_limiter_drops_idle_keys_before_active_ones(monkeypatch):
    import llm.limits as limits_module

    clock = {"now": 0.0}
    monkeypatch.setattr(limits_module.time, "monotonic", lambda: clock["now"])
    limiter = QueryRateLimiter(max_keys=3)
    for name in ("old1", "old2"):
        limiter.check(name, 5, 10)
    clock["now"] = 100.0                              # old1 and old2 are idle now
    limiter.check("busy", 5, 10)
    limiter.check("new", 5, 10)                       # cap reached: idle keys go first
    assert "busy" in limiter._events and "new" in limiter._events
    assert "old1" not in limiter._events and "old2" not in limiter._events


def test_rate_limit_settings_come_from_the_environment(monkeypatch):
    assert (llm_config.query_rate_limit(), llm_config.query_rate_window()) == (20, 60.0)
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "7")
    monkeypatch.setenv("RAG_QUERY_RATE_WINDOW", "30")
    assert (llm_config.query_rate_limit(), llm_config.query_rate_window()) == (7, 30.0)


# ============================ model-name cache ============================

def tags_requests(fake):
    return [r for r in fake.requests if r.url.path == "/api/tags"]


def test_model_name_is_looked_up_once_and_then_reused(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",)).install(monkeypatch)
    assert [ollama.resolve_model() for _ in range(5)] == ["llama3.2:3b"] * 5
    assert len(tags_requests(fake)) == 1


def test_model_cache_expires(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",)).install(monkeypatch)
    clock = {"now": 100.0}
    monkeypatch.setattr(ollama.time, "monotonic", lambda: clock["now"])
    monkeypatch.setenv("OLLAMA_MODEL_CACHE_SECONDS", "30")
    ollama.resolve_model()
    clock["now"] += 29
    ollama.resolve_model()
    assert len(tags_requests(fake)) == 1
    clock["now"] += 2
    fake.models = ["mistral:7b"]
    assert ollama.resolve_model() == "mistral:7b"      # picked up after the cache expired
    assert len(tags_requests(fake)) == 2


def test_model_cache_can_be_switched_off(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",)).install(monkeypatch)
    monkeypatch.setenv("OLLAMA_MODEL_CACHE_SECONDS", "0")
    ollama.resolve_model()
    ollama.resolve_model()
    assert len(tags_requests(fake)) == 2


def test_failures_are_not_cached(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",), status=500).install(monkeypatch)
    with pytest.raises(LLMUnavailable):
        ollama.resolve_model()
    fake.tags_status = 200                              # Ollama comes back
    assert ollama.resolve_model() == "llama3.2:3b"


def test_changing_the_configured_model_is_not_served_from_the_cache(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b", "mistral:7b")).install(monkeypatch)
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    assert ollama.resolve_model() == "llama3.2:3b"
    monkeypatch.setenv("OLLAMA_MODEL", "mistral:7b")
    assert ollama.resolve_model() == "mistral:7b"
    monkeypatch.setenv("OLLAMA_MODEL", "not-installed")
    with pytest.raises(Exception) as error:
        ollama.resolve_model()
    assert getattr(error.value, "code", None) == "model_not_found"


def test_cache_is_dropped_when_the_model_turns_out_to_be_gone(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",), reply=reply()).install(monkeypatch)
    assert ollama.resolve_model() == "llama3.2:3b"
    fake.chat_status = 404                              # the model was removed after it was cached
    with pytest.raises(Exception) as error:
        ollama.chat_json("llama3.2:3b", [{"role": "user", "content": "x"}], {})
    assert error.value.code == "model_not_found"
    fake.models = []
    with pytest.raises(Exception) as error:             # the next lookup must ask Ollama again
        ollama.resolve_model()
    assert error.value.code == "model_not_found"
    assert len(tags_requests(fake)) == 2


def test_cache_is_dropped_when_ollama_cannot_be_reached_during_chat(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",), reply=reply()).install(monkeypatch)
    ollama.resolve_model()
    fake.raise_on, fake.exception = "chat", httpx.ConnectError("down")
    with pytest.raises(LLMUnavailable):
        ollama.chat_json("llama3.2:3b", [{"role": "user", "content": "x"}], {})
    fake.raise_on = None
    ollama.resolve_model()
    assert len(tags_requests(fake)) == 2


def test_an_explicit_model_list_bypasses_the_cache(monkeypatch):
    FakeOllama(models=("llama3.2:3b",)).install(monkeypatch)
    assert ollama.resolve_model() == "llama3.2:3b"
    assert ollama.resolve_model(["mistral:7b"]) == "mistral:7b"     # the admin status page passes its own list


def test_two_questions_cost_one_model_lookup(monkeypatch):
    fake = FakeOllama(models=("llama3.2:3b",), reply=reply()).install(monkeypatch)
    generator = OllamaGenerator()

    class Passage:
        filename, page_number, text, score = "fees.txt", None, FEES, 0.9

    for _ in range(2):
        assert generator.generate(QUESTION, [Passage()]).sufficient
    assert len(tags_requests(fake)) == 1
    assert len(fake.chat_payloads) == 2


# ============================ /query integration ============================

@pytest.fixture
def pipeline(monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.05")
    seed_document("course_materials", "fees.txt", text=FEES)
    fake = BagOfWordsEmbedder()
    builder.build_indexes(fake)
    runtime.set_embedder_override(fake)


class CountingGenerator:
    """A stand-in generator that answers at once and counts calls."""

    def __init__(self):
        self.calls = 0

    def generate(self, question, hits):
        self.calls += 1
        return Answer("Fees are due before the deadline [1].", True, hits[:1], hits, "stand-in")


@pytest.fixture
def api():
    with LegacyClient(main.app, raise_server_exceptions=False) as test_client:
        yield test_client


def signed_in(api, role="student"):
    cookies, headers = open_session(make_account(role))
    api.cookies.clear()
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
    return {**headers, "Cookie": cookie_header}


def ask(api, headers, body=None):
    return api.post("/query", json=body or BODY, headers=headers)


def test_when_every_slot_is_busy_the_query_gets_503_immediately(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")
    generator = CountingGenerator()
    llm_runtime.set_generator_override(generator)
    headers = signed_in(api)
    with llm_runtime.get_generation_gate().slot():       # someone else is generating
        started = time.perf_counter()
        response = ask(api, headers)
        elapsed = time.perf_counter() - started
    assert response.status_code == 503
    assert elapsed < 1.0
    body = response.json()
    assert body["status"] == "needs_review" and body["error_code"] == "generation_busy"
    assert body["answer"] is None and body["model"] is None
    assert body["refusal_reason"] and UUID(body["trace_id"])
    assert body["citations"]                              # the retrieved (authorized) sources are still listed
    assert int(response.headers["Retry-After"]) == llm_config.BUSY_RETRY_AFTER_SECONDS
    assert generator.calls == 0                           # the model was never called
    # as soon as the slot is free the same request succeeds
    again = ask(api, headers)
    assert again.status_code == 200 and again.json()["status"] == "answered"


def test_a_busy_response_never_returns_sources_the_user_may_not_see(api, pipeline, monkeypatch):
    seed_document("administrative_documents", "budget.txt", text="TOPSECRET budget committee approves spending")
    builder.build_indexes(runtime.get_embedder())
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")
    llm_runtime.set_generator_override(CountingGenerator())
    with llm_runtime.get_generation_gate().slot():
        response = ask(api, signed_in(api))
    assert response.status_code == 503
    assert "TOPSECRET" not in response.text and "budget.txt" not in response.text


def test_the_503_is_audited_with_the_same_trace_id(api, pipeline, monkeypatch, audit_log):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")
    llm_runtime.set_generator_override(CountingGenerator())
    with llm_runtime.get_generation_gate().slot():
        response = ask(api, signed_in(api))
    trace_id = response.json()["trace_id"]
    events = [e for e in audit_log.events if e.get("trace_id") == trace_id]
    assert len(events) == 1
    assert events[0]["stage"] == "capacity" and events[0]["decision"] == "deny"
    assert events[0]["response_status"] == "needs_review"
    assert "slot" in events[0]["reason"]
    assert "tuition" not in str(events[0]).lower()        # the question text is never logged


@pytest.mark.parametrize("failure", [LLMUnavailable(), GenerationTimeout(), RuntimeError("bug in the generator")])
def test_the_slot_is_released_when_generation_fails(api, pipeline, monkeypatch, failure):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")

    class Failing:
        def generate(self, question, hits):
            raise failure

    llm_runtime.set_generator_override(Failing())
    headers = signed_in(api)
    for _ in range(3):                                    # one leaked slot would turn these into 503
        response = ask(api, headers)
        assert response.status_code in (200, 500)
        assert llm_runtime.get_generation_gate().in_use == 0
        assert response.json().get("error_code") != "generation_busy"
    llm_runtime.set_generator_override(CountingGenerator())
    assert ask(api, headers).json()["status"] == "answered"


def test_the_slot_is_released_after_a_real_ollama_read_timeout(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")
    fake = FakeOllama(models=("llama3.2:3b",), reply=reply()).install(monkeypatch)
    fake.raise_on, fake.exception = "chat", httpx.ReadTimeout("too slow")
    llm_runtime.set_generator_override(OllamaGenerator())
    headers = signed_in(api)
    first = ask(api, headers)
    assert first.status_code == 200 and first.json()["error_code"] == "generation_timeout"
    assert llm_runtime.get_generation_gate().in_use == 0
    fake.raise_on = None
    assert ask(api, headers).json()["status"] == "answered"


def test_requests_that_never_reach_the_model_do_not_use_a_slot(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")
    llm_runtime.set_generator_override(CountingGenerator())
    headers = signed_in(api)
    with llm_runtime.get_generation_gate().slot():
        refused = ask(api, headers, {**BODY, "knowledge_scope": ["administrative_documents"]})
        nothing = ask(api, headers, {**BODY, "question": "zzzz qqqq unrelated words only"})
    assert refused.status_code == 200 and refused.json()["status"] == "refused"      # RBAC still decides first
    assert nothing.json()["error_code"] in ("low_relevance", "no_sources")           # not a 503


def test_rate_limit_returns_429_with_the_query_error_shape(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "3")
    generator = CountingGenerator()
    llm_runtime.set_generator_override(generator)
    headers = signed_in(api)
    assert [ask(api, headers).status_code for _ in range(3)] == [200, 200, 200]
    blocked = ask(api, headers)
    assert blocked.status_code == 429
    body = blocked.json()
    assert body["status"] == "refused" and body["error_code"] == "rate_limited"
    assert body["answer"] is None and UUID(body["trace_id"])
    assert int(blocked.headers["Retry-After"]) >= 1
    assert generator.calls == 3                            # the blocked request cost no generation


def test_rate_limits_are_applied_per_user(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "2")
    llm_runtime.set_generator_override(CountingGenerator())
    alice, bob = signed_in(api), signed_in(api)
    assert [ask(api, alice).status_code for _ in range(3)] == [200, 200, 429]
    assert [ask(api, bob).status_code for _ in range(3)] == [200, 200, 429]      # bob has his own budget
    assert ask(api, signed_in(api, "researcher")).status_code == 200


def test_rate_limit_is_audited(api, pipeline, monkeypatch, audit_log):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "1")
    llm_runtime.set_generator_override(CountingGenerator())
    headers = signed_in(api)
    ask(api, headers)
    blocked = ask(api, headers)
    events = [e for e in audit_log.events if e.get("trace_id") == blocked.json()["trace_id"]]
    assert events and events[0]["stage"] == "rate_limit" and events[0]["decision"] == "deny"
    assert events[0]["user_id"]


def test_unauthenticated_requests_are_refused_before_the_limiter(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "1")
    for _ in range(5):
        assert api.post("/query", json=BODY).status_code == 401      # never 429: no account, no counter
    assert len(llm_runtime.get_query_limiter()) == 0


def test_csrf_is_still_enforced(api, pipeline):
    headers = signed_in(api)
    headers.pop("X-CSRF-Token")
    assert api.post("/query", json=BODY, headers=headers).status_code == 403


def test_a_user_id_in_the_body_cannot_borrow_another_users_budget(api, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "1")
    llm_runtime.set_generator_override(CountingGenerator())
    headers = signed_in(api)
    assert ask(api, headers).status_code == 200
    spoofed = ask(api, headers, {**BODY, "user_id": "some-other-user"})
    assert spoofed.status_code == 429                     # still the same real account


# ============================ live server: concurrency and /health ============================

class BlockingGenerator:
    """Holds every call open until the test lets it go, and records how many ran at once."""

    def __init__(self):
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.active = self.peak = self.calls = 0

    def generate(self, question, hits):
        with self.lock:
            self.active += 1
            self.calls += 1
            self.peak = max(self.peak, self.active)
        try:
            assert self.release.wait(timeout=60), "test never released the generator"
        finally:
            with self.lock:
                self.active -= 1
        return Answer("Fees are due before the deadline [1].", True, hits[:1], hits, "stand-in")


@pytest.fixture
def live_server():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    class Server(uvicorn.Server):
        def install_signal_handlers(self):
            pass

    server = Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(base + "/health", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield base
    server.should_exit = True
    thread.join(timeout=10)


def test_more_queries_than_slots_get_fast_503s_and_health_stays_responsive(live_server, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "2")
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "100")
    generator = BlockingGenerator()
    llm_runtime.set_generator_override(generator)
    users = [open_session(make_account("student")) for _ in range(10)]
    plan = [users[i % 10] for i in range(50)]            # 50 requests, far above the 40-thread pool
    results, lock = [], threading.Lock()

    def fire(cookies, headers):
        started = time.perf_counter()
        try:
            response = httpx.post(live_server + "/query", json=BODY, cookies=cookies, headers=headers, timeout=90)
            outcome = (response.status_code, response.json().get("error_code") or response.json().get("status"))
        except httpx.HTTPError as error:
            outcome = (0, type(error).__name__)
        with lock:
            results.append((*outcome, time.perf_counter() - started))

    threads = [threading.Thread(target=fire, args=item) for item in plan]
    try:
        [t.start() for t in threads]
        deadline = time.time() + 30                       # wait until the 2 slots are taken and the other 48 were refused
        while time.time() < deadline:
            with lock:
                refused = sum(1 for r in results if r[0] == 503)
            if generator.active == 2 and refused == 48:
                break
            time.sleep(0.05)

        with lock:
            snapshot = list(results)
        assert generator.active == 2, "exactly the configured number of generations should be running"
        assert [r[0] for r in snapshot].count(503) == 48
        assert all(r[1] == "generation_busy" for r in snapshot)
        assert max(r[2] for r in snapshot) < 10, "refusals must be prompt, not queued behind the slow ones"

        slowest_health = 0.0
        for _ in range(10):                               # /health while two generations are still blocked
            started = time.perf_counter()
            assert httpx.get(live_server + "/health", timeout=5).status_code == 200
            slowest_health = max(slowest_health, time.perf_counter() - started)
            time.sleep(0.05)
        assert slowest_health < 1.0, f"/health took {slowest_health:.2f}s while generation was busy"
    finally:
        generator.release.set()
        [t.join(timeout=60) for t in threads]

    assert generator.peak == 2
    codes = sorted((r[0], r[1]) for r in results)
    assert codes.count((200, "answered")) == 2 and codes.count((503, "generation_busy")) == 48
    assert llm_runtime.get_generation_gate().in_use == 0   # every slot came back


def test_slots_come_back_after_a_burst_so_the_next_query_is_served(live_server, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "1")
    generator = BlockingGenerator()
    llm_runtime.set_generator_override(generator)
    cookies, headers = open_session(make_account("student"))
    first = threading.Thread(target=lambda: httpx.post(live_server + "/query", json=BODY, cookies=cookies, headers=headers, timeout=60))
    first.start()
    for _ in range(100):
        if generator.active == 1:
            break
        time.sleep(0.05)
    assert httpx.post(live_server + "/query", json=BODY, cookies=cookies, headers=headers, timeout=10).status_code == 503
    generator.release.set()
    first.join(timeout=30)
    assert httpx.post(live_server + "/query", json=BODY, cookies=cookies, headers=headers, timeout=10).status_code == 200


# ============================ the workspace upgrade must not put database writes on the request path ============================
#
# A write statement in the schema script that runs on every connection, or a database write made before a response
# is sent, makes every request queue for SQLite's single write lock. On a slow disk (Windows, antivirus, sync) that
# turned fast 503 refusals into multi-second waits.

def _count_writes(monkeypatch):
    import sqlite3
    real, counter = sqlite3.connect, {"writes": 0}

    def connect(*args, **kwargs):
        connection = real(*args, **kwargs)

        def trace(statement):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")):
                counter["writes"] += 1

        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(sqlite3, "connect", connect)
    return counter


def test_opening_a_connection_to_an_existing_database_takes_no_write_lock(monkeypatch):
    import database
    database.init_db()
    counter = _count_writes(monkeypatch)
    for _ in range(25):
        with database.get_connection() as connection:
            connection.execute("SELECT COUNT(*) FROM users").fetchone()
    assert counter["writes"] == 0, "reads must not write: every write serialises all requests behind one lock"


def test_the_collection_start_date_is_written_exactly_once(monkeypatch):
    import database
    counter = _count_writes(monkeypatch)
    for _ in range(5):
        database.init_db()
    assert counter["writes"] == 1
    with database.get_connection() as connection:
        assert connection.execute("SELECT value FROM activity_meta WHERE key = 'collection_started_at'").fetchone()[0]


def test_recording_runs_after_the_response_is_sent(live_server, monkeypatch):
    """A slow or locked database must not delay a response, including a fast overload refusal."""
    recorded = []

    def slow_recorder(user, request, response, **kwargs):
        time.sleep(3)
        recorded.append(getattr(response, "status_code", 200))

    monkeypatch.setattr(main, "record_query_outcome", slow_recorder)
    cookies, headers = open_session(make_account("student"))
    denied = {"question": QUESTION, "purpose": "academic", "knowledge_scope": ["research_documents"]}   # RBAC refusal: no model needed
    started = time.perf_counter()
    response = httpx.post(live_server + "/query", json=denied, cookies=cookies, headers=headers, timeout=30)
    elapsed = time.perf_counter() - started
    assert response.status_code == 200 and response.json()["status"] == "refused"
    assert elapsed < 2.0, f"the response waited {elapsed:.1f}s for a 3 s recorder"
    deadline = time.time() + 10
    while not recorded and time.time() < deadline:
        time.sleep(0.05)
    assert recorded == [200], "the event must still be recorded, just after the response"


def test_overload_refusals_do_not_wait_for_recording(live_server, pipeline, monkeypatch):
    monkeypatch.setenv("RAG_MAX_CONCURRENT_GENERATIONS", "2")
    monkeypatch.setenv("RAG_QUERY_RATE_LIMIT", "100")
    recorded, lock = [], threading.Lock()

    def slow_recorder(user, request, response, **kwargs):
        time.sleep(3)
        with lock:
            recorded.append(getattr(response, "status_code", 200))

    monkeypatch.setattr(main, "record_query_outcome", slow_recorder)
    generator = BlockingGenerator()
    llm_runtime.set_generator_override(generator)
    users = [open_session(make_account("student")) for _ in range(10)]
    results = []

    def fire(cookies, headers):
        started = time.perf_counter()
        response = httpx.post(live_server + "/query", json=BODY, cookies=cookies, headers=headers, timeout=90)
        with lock:
            results.append((response.status_code, time.perf_counter() - started))

    threads = [threading.Thread(target=fire, args=users[i % 10]) for i in range(14)]
    try:
        [t.start() for t in threads]
        deadline = time.time() + 30
        while time.time() < deadline:
            with lock:
                busy = sum(1 for status, _ in results if status == 503)
            if generator.active == 2 and busy == 12:
                break
            time.sleep(0.05)
        with lock:
            snapshot = list(results)
        assert generator.active == 2, "never more than the configured number of generations"
        assert [s for s, _ in snapshot].count(503) == 12
        assert max(t for _, t in snapshot) < 2.5, "refusals waited for the 3 s recorder"
    finally:
        generator.release.set()
        [t.join(timeout=30) for t in threads]
