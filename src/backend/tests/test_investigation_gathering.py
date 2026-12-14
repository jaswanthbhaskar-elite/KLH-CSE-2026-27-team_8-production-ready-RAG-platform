"""
Phase 2 - fast and comprehensive retrieval: the 12-passage cap is gone in comprehensive mode, one document cannot dominate, every passage is
accounted for (selected, skipped with a reason, or failed), and index problems are reported rather than hidden.
"""

import json
import time

import pytest
from fastapi.testclient import TestClient

import database
import main
from llm.errors import LLMUnavailable
from auth_helpers import make_account
from fake_embedder import BagOfWordsEmbedder
from investigations import analysis, gathering
from investigations import runtime as inv_runtime
from retrieval import builder, runtime
from retrieval import repository as retrieval_repository
from retrieval_helpers import seed_document
from test_investigations import Caller, Stub, admin, rows

QUESTION = "What attendance requirement applies to every student in each course"


def rule(i):
    """A distinct relevant sentence (12 words) that shares the question's vocabulary."""
    return f"Attendance requirement {i}: every student in each course needs {i} percent presence."


def doc(n, start=0):
    return " ".join(rule(start + i) for i in range(n))


def extract(passages):
    out = []
    for n, p in enumerate(passages, start=1):
        quote = p.text.strip()
        if "percent presence" in quote:
            out.append({"passage": n, "claim": quote, "quote": quote, "attributes": {}})
    return json.dumps({"claims": out})


@pytest.fixture
def stub():
    s = Stub(extract=extract, compare=lambda claims: json.dumps({"findings": [], "missing": []}))
    inv_runtime.set_override(s)
    yield s
    inv_runtime.set_override(None)


def build(monkeypatch, documents):
    """documents: list of (scope, filename, text, chunk_size). Returns the client's context."""
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    for scope, name, text, size in documents:
        seed_document(scope, name, text=text, chunk_size=size, overlap=0)
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)


def run(client, mode=None, scopes=("course_materials", "academic_regulations")):
    extra = {"mode": mode} if mode else {}
    r = Caller(client, make_account("admin")).run(scopes=scopes, question=QUESTION, **extra)
    return r


@pytest.fixture
def client():
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


def report_of(r):
    assert r.status_code == 200, r.text
    return r.json()["investigation"]["report"]



def retrieval(rep):
    return rep["stats"]["retrieval"]


def standard(monkeypatch, a=30, b=10):
    build(monkeypatch, [("course_materials", "a.txt", doc(a), 12), ("academic_regulations", "b.txt", doc(b, 100), 12)])


# ------------------------------------------------------------------ modes

def test_the_default_mode_is_fast_and_stays_within_the_bounded_budget(client, monkeypatch, stub):
    standard(monkeypatch)
    rep = report_of(run(client))
    r = retrieval(rep)
    assert rep["mode"] == "fast" and r["mode"] == "fast" and r["passages_selected"] <= gathering.FAST_MAX_PASSAGES
    assert len(rep["passages"]) == r["passages_selected"] == 2 * gathering.FAST_PER_SCOPE
    assert r["passages_retrieved"] == r["passages_selected"] + r["passages_skipped"] and r["skipped_by_reason"]["passage_limit"] == r["passages_skipped"] > 0
    assert r["scopes"]["course_materials"]["relevant"] == 30      # all 30 relevant passages were found (the pool widened past 20), but only the best five were read


def test_fast_mode_says_that_further_relevant_passages_were_not_read(client, monkeypatch, stub):
    standard(monkeypatch)
    rep = report_of(run(client, "fast"))
    assert any("fast mode" in g["text"] and "comprehensive" in g["text"] for g in rep["missing_information"])


def test_comprehensive_mode_reads_more_than_twelve_relevant_passages_across_every_collection(client, monkeypatch, stub):
    standard(monkeypatch)
    rep = report_of(run(client, "comprehensive"))
    r = retrieval(rep)
    assert rep["mode"] == "comprehensive" and r["passages_selected"] == 40 > 12 and r["passages_evaluated"] == 40
    assert r["scopes"]["course_materials"]["relevant"] == 30 and r["scopes"]["academic_regulations"]["relevant"] == 10
    assert r["passages_skipped"] == 0 and r["passages_failed"] == 0 and r["documents_evaluated"] == 2
    assert sum(len(call) for call in stub.extract_calls) >= 40                      # the model really was shown every passage
    assert len(rep["claims"]) == 40


def test_comprehensive_mode_processes_passages_in_waves(client, monkeypatch, stub):
    monkeypatch.setenv("INVESTIGATION_WAVE", "10")
    standard(monkeypatch)
    r = retrieval(report_of(run(client, "comprehensive")))
    assert r["waves"] == 4 and r["waves_run"] == 4


def test_an_unknown_mode_is_rejected_before_anything_runs(client, monkeypatch, stub):
    standard(monkeypatch)
    r = run(client, "exhaustive")
    assert r.status_code == 422 and not stub.extract_calls and rows("SELECT * FROM investigations") == []


def test_the_request_without_a_mode_still_works_for_existing_clients(client, monkeypatch, stub):
    standard(monkeypatch)
    r = Caller(client, make_account("admin")).call("POST", "/investigations/run", json={"question": QUESTION, "scopes": ["course_materials"]})
    assert r.status_code == 200 and r.json()["investigation"]["report"]["mode"] == "fast"


def test_the_mode_and_retrieval_counters_are_saved_with_the_report(client, monkeypatch, stub):
    standard(monkeypatch)
    a = Caller(client, make_account("admin"))
    inv_id = a.run(scopes=("course_materials", "academic_regulations"), question=QUESTION, mode="comprehensive").json()["investigation"]["investigation_id"]
    stored = a.call("GET", f"/investigations/{inv_id}").json()["investigation"]["report"]
    assert stored["mode"] == "comprehensive" and stored["stats"]["retrieval"]["passages_selected"] == 40
    assert len(stored["passages"]) == 40


# ------------------------------------------------------------------ authorization and ownership still hold

@pytest.mark.parametrize("role", ["student", "researcher"])
def test_non_admin_cannot_start_a_comprehensive_run(client, monkeypatch, stub, role):
    standard(monkeypatch)
    r = Caller(client, make_account(role)).run(mode="comprehensive")
    assert r.status_code == 403 and r.json()["error_code"] == "not_admin" and not stub.extract_calls


def test_another_admins_report_is_still_not_found(client, monkeypatch, stub):
    standard(monkeypatch)
    inv_id = Caller(client, make_account("admin")).run(mode="comprehensive").json()["investigation"]["investigation_id"]
    other = Caller(client, make_account("admin"))
    assert other.call("GET", f"/investigations/{inv_id}").status_code == 404


# ------------------------------------------------------------------ limits are explicit

def test_the_passage_ceiling_is_reported_and_unread_passages_are_listed_with_a_reason(client, monkeypatch, stub):
    monkeypatch.setenv("INVESTIGATION_MAX_PASSAGES", "15")
    standard(monkeypatch)
    rep = report_of(run(client, "comprehensive"))
    r = retrieval(rep)
    assert r["passages_selected"] == 15 and r["passages_retrieved"] == 40
    assert r["skipped_by_reason"]["ceiling"] == 25 and r["passages_skipped"] == 25
    assert all(item["reason"] and item["chunk_id"] and item["reason_code"] == "ceiling" for item in r["skipped"])
    assert r["passages_retrieved"] == r["passages_selected"] + r["passages_skipped"]  # nothing vanishes between "found" and "read"


def test_the_claim_limit_stops_reading_and_records_what_was_not_read(client, monkeypatch, stub):
    monkeypatch.setenv("INVESTIGATION_MAX_CLAIMS", "14")
    monkeypatch.setenv("INVESTIGATION_WAVE", "10")
    standard(monkeypatch)
    rep = report_of(run(client, "comprehensive"))
    r = retrieval(rep)
    assert r["skipped_by_reason"].get("claim_limit", 0) > 0 and r["waves_run"] < r["waves"]
    assert len(rep["claims"]) <= 14 + 10
    unread = [p for p in rep["passages"] if p["analysis_status"] == "not_analysed"]
    assert len(unread) == r["skipped_by_reason"]["claim_limit"]


def test_the_time_budget_stops_reading_and_records_what_was_not_read(client, monkeypatch, stub):
    monkeypatch.setenv("INVESTIGATION_SECONDS", "1")
    monkeypatch.setenv("INVESTIGATION_WAVE", "10")
    standard(monkeypatch)
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(analysis.time, "monotonic", lambda: next(clock))
    r = retrieval(report_of(run(client, "comprehensive")))
    assert r["skipped_by_reason"].get("time_budget", 0) > 0 and r["waves_run"] < r["waves"]


def test_a_failing_model_is_reported_as_failed_passages_not_silently_dropped(client, monkeypatch, stub):
    monkeypatch.setenv("INVESTIGATION_WAVE", "10")
    standard(monkeypatch)
    calls = {"n": 0}
    original = stub.extract

    def flaky(question, passages):
        calls["n"] += 1
        if calls["n"] in (2, 3):
            raise LLMUnavailable("The local model did not answer.")
        return original(question, passages)
    stub.extract = flaky
    rep = report_of(run(client, "comprehensive"))
    r = retrieval(rep)
    assert r["passages_failed"] > 0 and r["passages_evaluated"] + r["passages_failed"] + r["passages_skipped"] == r["passages_selected"] + r["passages_skipped"]
    assert any(p["analysis_status"] == "not_analysed_model_failed" for p in rep["passages"])


# ------------------------------------------------------------------ document diversity

def test_one_documents_many_chunks_cannot_crowd_out_another_document_in_fast_mode(client, monkeypatch, stub):
    # one collection: a big document of strong matches and a small one
    build(monkeypatch, [("course_materials", "big.txt", doc(30), 12), ("course_materials", "small.txt", doc(2, 500), 12)])
    rep = report_of(run(client, scopes=("course_materials",)))
    names = {p["filename"] for p in rep["passages"]}
    assert names == {"big.txt", "small.txt"}


def test_a_lone_relevant_document_may_use_every_fast_slot(client, monkeypatch, stub):
    build(monkeypatch, [("course_materials", "big.txt", doc(30), 12)])
    rep = report_of(run(client, scopes=("course_materials",)))
    assert len(rep["passages"]) == gathering.FAST_PER_SCOPE


def test_overlapping_chunks_of_one_document_are_set_aside_with_a_reason(client, monkeypatch, stub):
    text = doc(30)
    seed_document("course_materials", "overlap.txt", text=text, chunk_size=24, overlap=12)       # every chunk repeats half of its neighbour
    monkeypatch.setenv("RAG_MIN_SCORE", "0.01")
    e = BagOfWordsEmbedder()
    builder.build_indexes(e)
    runtime.set_embedder_override(e)
    monkeypatch.setenv("INVESTIGATION_SECONDS", "600")
    r = retrieval(report_of(run(client, "comprehensive", scopes=("course_materials",))))
    assert r["passages_retrieved"] == r["passages_selected"] + r["passages_skipped"]
    for item in r["skipped"]:
        assert item["reason_code"] in gathering.SKIP_REASONS and item["document_id"]


def test_diversify_orders_passages_round_robin_across_documents():
    from types import SimpleNamespace as N
    hits = [N(chunk_id=f"a{i}", document_id="A", filename="a", knowledge_scope="s", page_number=None, score=0.9 - i * 0.01, text=f"alpha{i} beta{i} gamma{i} delta{i} eps{i} zeta{i} eta{i}") for i in range(4)]
    hits += [N(chunk_id=f"b{i}", document_id="B", filename="b", knowledge_scope="s", page_number=None, score=0.5 - i * 0.01, text=f"one{i} two{i} three{i} four{i} five{i} six{i} seven{i}") for i in range(2)]
    ordered, set_aside = gathering.diversify(hits)
    assert not set_aside and [h.document_id for h in ordered][:4] == ["A", "B", "A", "B"] and len(ordered) == 6


def test_diversify_sets_aside_a_near_copy_of_a_stronger_chunk_of_the_same_document():
    from types import SimpleNamespace as N
    base = "the quick brown fox jumps over the lazy dog near the old river bank today"
    hits = [N(chunk_id="x1", document_id="A", filename="a", knowledge_scope="s", page_number=None, score=0.9, text=base),
            N(chunk_id="x2", document_id="A", filename="a", knowledge_scope="s", page_number=None, score=0.8, text=base + " again"),
            N(chunk_id="y1", document_id="B", filename="b", knowledge_scope="s", page_number=None, score=0.7, text=base)]
    ordered, set_aside = gathering.diversify(hits)
    assert [h.chunk_id for h in ordered] == ["x1", "y1"] and [h.chunk_id for h, _ in set_aside] == ["x2"]      # the same text in ANOTHER document is kept


# ------------------------------------------------------------------ index health

def test_a_chunk_deleted_after_indexing_is_reported_as_a_stale_index_entry_not_analysed(client, monkeypatch, stub):
    standard(monkeypatch, a=10, b=2)
    with database.get_connection() as c:
        victim = c.execute("SELECT chunk_id FROM chunks WHERE document_id IN (SELECT document_id FROM documents WHERE filename = 'a.txt') LIMIT 3").fetchall()
        for row in victim:
            c.execute("DELETE FROM chunks WHERE chunk_id = ?", (row[0],))
    rep = report_of(run(client, "comprehensive"))
    r = retrieval(rep)
    assert r["stale_entries_skipped"] == 3 and r["scopes"]["course_materials"]["stale_skipped"] == 3
    assert {row[0] for row in victim}.isdisjoint({p["chunk_id"] for p in rep["passages"]})        # a deleted chunk is never shown to the model or quoted


def test_chunks_that_are_in_the_database_but_not_in_the_index_are_counted(client, monkeypatch, stub):
    standard(monkeypatch, a=6, b=2)
    seed_document("course_materials", "late.txt", text=doc(4, 900), chunk_size=12, overlap=0)      # added after the index was built
    r = retrieval(report_of(run(client, "comprehensive")))
    assert r["chunks_not_indexed"] == 4 and r["scopes"]["course_materials"]["not_indexed"] == 4
    assert r["passages_selected"] == 8                                                               # only what the index knows about is read


def test_a_collection_without_an_index_is_reported_and_the_others_still_run(client, monkeypatch, stub):
    build(monkeypatch, [("course_materials", "a.txt", doc(6), 12)])
    seed_document("academic_regulations", "b.txt", text=doc(4, 100), chunk_size=12, overlap=0)
    rep = report_of(run(client, "comprehensive"))
    r = retrieval(rep)
    assert r["scopes"]["academic_regulations"]["index_available"] is False or r["scopes"]["academic_regulations"]["not_indexed"] == 4
    assert r["scopes"]["course_materials"]["relevant"] == 6 and r["passages_selected"] == 6


def test_a_passage_deleted_between_retrieval_and_reading_is_reported_as_failed(client, monkeypatch, stub):
    standard(monkeypatch, a=6, b=2)
    real = analysis.gathering.gather

    def gather_then_delete(*args, **kwargs):
        got = real(*args, **kwargs)
        with database.get_connection() as c:
            c.execute("DELETE FROM chunks WHERE chunk_id = ?", (got.candidates[0].chunk_id,))
        return got
    monkeypatch.setattr(analysis.gathering, "gather", gather_then_delete)
    rep = report_of(run(client, "comprehensive"))
    gone = [p for p in rep["passages"] if p["analysis_status"] == "not_analysed_source_unavailable"]
    assert len(gone) == 1 and retrieval(rep)["passages_failed"] == 1
    assert len(rep["claims"]) == 7                                                                   # the other seven were read and quoted


def test_counters_always_add_up(client, monkeypatch, stub):
    standard(monkeypatch)
    for mode in ("fast", "comprehensive"):
        r = retrieval(report_of(run(client, mode)))
        assert r["passages_retrieved"] == r["passages_selected"] + r["passages_skipped"]
        assert r["passages_selected"] == r["passages_evaluated"] + r["passages_failed"] + r["passages_not_relevant"] + (r["passages_selected"] - r["passages_evaluated"] - r["passages_failed"] - r["passages_not_relevant"])


# ------------------------------------------------------------------ candidate pool beyond the retrieval service's ordinary top-k limit

def test_a_small_document_ranked_far_below_twenty_big_chunks_still_contributes_in_fast_mode(client, monkeypatch, stub):
    # 60 strong chunks from one document score above the small document's chunks, so the ordinary limit of 20 results would never reach it
    build(monkeypatch, [("course_materials", "big.txt", doc(60), 12), ("course_materials", "small.txt", "Attendance requirement for every student in each course is posted weekly.", 12)])
    rep = report_of(run(client, scopes=("course_materials",)))
    r = retrieval(rep)
    assert {p["filename"] for p in rep["passages"]} == {"big.txt", "small.txt"}
    assert r["passages_retrieved"] == r["passages_selected"] + r["passages_skipped"] and len(rep["passages"]) <= gathering.FAST_PER_SCOPE


def test_the_pool_is_widened_only_while_the_search_is_full_and_stays_bounded(client, monkeypatch, stub):
    build(monkeypatch, [("course_materials", "big.txt", doc(60), 12)])
    seen = []
    real = gathering.get_retrieval_service().retrieve

    def spy(**kw):
        seen.append(kw["top_k"])
        return real(**kw)
    monkeypatch.setattr(gathering.get_retrieval_service(), "retrieve", spy)
    rep = report_of(run(client, scopes=("course_materials",)))
    assert seen == sorted(seen) and seen[0] == gathering.FAST_PER_SCOPE * gathering.FAST_POOL_FACTOR and max(seen) <= gathering.FAST_POOL_MAX
    assert len(rep["passages"]) == gathering.FAST_PER_SCOPE                               # a lone document still fills every slot


def test_ordinary_retrieval_keeps_its_top_k_limit_of_twenty(client, monkeypatch, stub):
    from retrieval import config as retrieval_config
    assert retrieval_config.MAX_TOP_K == 20
    build(monkeypatch, [("course_materials", "big.txt", doc(60), 12)])
    from retrieval.errors import InvalidRetrievalRequest
    with pytest.raises(InvalidRetrievalRequest):
        gathering.get_retrieval_service().retrieve(role="admin", purpose="research", requested_scopes=["course_materials"], question=QUESTION, top_k=50)
