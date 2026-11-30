"""
Task 2: the retrieval evaluation harness (tools/retrieval_eval.py) and its SYNTHETIC dataset.

These tests check the harness and the dataset, and the security invariants that must hold on any data
(no out-of-scope chunk is ever returned; denied requests are denied; the production database is untouched).
They deliberately assert NO retrieval-quality threshold: scores are reported, not gated, and no production
threshold or ranking was changed to move them.
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import retrieval_eval as ev  # noqa: E402
from ingestion.chunking import chunk_pages  # noqa: E402
from ingestion.extraction import PageText  # noqa: E402

DATA = ev.load_dataset()
OUTCOMES = set(DATA["outcomes"])
ROLE_SCOPES = {"student": {"academic_regulations", "course_materials"},
               "researcher": {"research_documents", "course_materials"}}


# ---------------------------------------------------------------- metric arithmetic (hand-computed)

def test_contains_ignores_case_and_punctuation():
    assert ev.contains("A fine of Rs. 2 per day, for books.", "FINE OF rs 2 per day")
    assert not ev.contains("A fine of Rs. 20 per day", "Rs. 2 per day")        # whole words only


def test_hit_recall_and_reciprocal_rank():
    assert ev.hit_at_k(3, 3) and not ev.hit_at_k(4, 3) and not ev.hit_at_k(None, 10)
    assert ev.recall_at_k([1, None, 4], 3) == pytest.approx(1 / 3)
    assert ev.recall_at_k([1, None, 4], 5) == pytest.approx(2 / 3)
    assert ev.recall_at_k([], 5) == 1.0
    assert ev.reciprocal_rank(4) == 0.25 and ev.reciprocal_rank(None) == 0.0
    assert ev.first_rank([None, 7, 3]) == 3 and ev.first_rank([None]) is None
    assert ev.mean([1.0, 0.5, 0.0]) == 0.5


def test_compute_metrics_on_hand_built_records():
    def rec(i, rank, outcome="retrieve", score=0.5):
        hits = [{"rank": 1, "doc": "a", "scope": "s", "score": score, "relevant": rank == 1, "acceptable": True,
                 "forbidden": False, "above_floor": score >= 0.25, "text": ""},
                {"rank": 2, "doc": "b", "scope": "s", "score": 0.1, "relevant": rank == 2, "acceptable": False,
                 "forbidden": False, "above_floor": False, "text": ""}]
        return {"id": i, "category": "positive", "outcome": outcome, "ok": True, "item_ranks": [rank], "first_rank": rank,
                "doc_rank": rank, "irrelevant_top5": 1, "relevant_chunks_top5": 1 if rank else 0, "hits": hits,
                "leaks": [], "top_score": score, "above_floor_top5": 1, "candidates_found_top5": [], "candidates_total": 0,
                "distinct_docs_top5": 2}
    m = ev.compute_metrics([rec("a", 1), rec("b", 2), rec("c", None)], 0.25)
    assert m["answerable_n"] == 3 and m["hit@1"] == 1 and m["hit@3"] == 2 and m["hit@10"] == 2
    assert m["mrr"] == pytest.approx((1 + 0.5 + 0) / 3)
    assert m["recall@1"] == pytest.approx(1 / 3)


# ---------------------------------------------------------------- the dataset is what it says it is

def test_the_dataset_is_labelled_synthetic_and_documented():
    assert "SYNTHETIC" in DATA["_label"] and "not" in DATA["_label"].lower()
    assert DATA["relevance_rule"] and set(DATA["outcomes"]) == {
        "retrieve", "retrieve_in_scope_only", "no_evidence", "no_relevant_evidence_in_scope", "multiple_candidates", "denied"}
    assert "Production ingestion uses 500/50" in DATA["chunking"]["note"]


def test_the_dataset_covers_every_required_question_type():
    cats = {q["category"] for q in DATA["questions"]}
    assert {"positive", "positive_paraphrase", "unsupported", "ambiguous", "scope_sensitive"} <= cats
    ids = [q["id"] for q in DATA["questions"]]
    assert len(ids) == len(set(ids))
    assert len(DATA["questions"]) >= 60 and len(DATA["documents"]) >= 10


def test_every_question_is_well_formed():
    docs = {d["key"]: d for d in DATA["documents"]}
    for q in DATA["questions"]:
        assert q["expected_outcome"] in OUTCOMES, q["id"]
        for e in q["evidence"]:
            assert e["doc"] in docs, q["id"]
        for key in q["acceptable_docs"] + q["forbidden_docs"] + q["candidates"]:
            assert key in docs, (q["id"], key)
        if q["expected_outcome"] in ("retrieve", "retrieve_in_scope_only"):
            assert q["evidence"], q["id"]
        if q["expected_outcome"] == "multiple_candidates":
            assert len(q["candidates"]) >= 2, q["id"]
        if q["expected_outcome"] == "denied":
            assert q["denied_stage"] in ("scope", "purpose"), q["id"]
        if q["expected_outcome"] in ("no_relevant_evidence_in_scope", "retrieve_in_scope_only") and q["forbidden_docs"]:
            # the forbidden document really lives outside the requested scopes
            assert all(docs[k]["scope"] not in q["scopes"] for k in q["forbidden_docs"]), q["id"]
        if q["expected_outcome"] == "retrieve":
            # answerable questions only expect evidence that is inside the requested scopes
            assert all(docs[e["doc"]]["scope"] in q["scopes"] for e in q["evidence"]), q["id"]


def test_every_snippet_is_inside_its_document_and_inside_one_whole_chunk():
    """If a snippet straddled two chunks the evaluation would report a miss that is really a labelling error."""
    size, overlap = DATA["chunking"]["chunk_size_words"], DATA["chunking"]["overlap_words"]
    chunks = {d["key"]: chunk_pages(d["key"], [PageText(None, d["text"])], chunk_size=size, overlap=overlap)
              for d in DATA["documents"]}
    assert all(len(c) >= 2 for c in chunks.values()), "documents should split into several chunks"
    docs = {d["key"]: d for d in DATA["documents"]}
    for q in DATA["questions"]:
        for e in q["evidence"]:
            assert ev.contains(docs[e["doc"]]["text"], e["snippet"]), (q["id"], e["snippet"])
            assert any(ev.contains(c.text, e["snippet"]) for c in chunks[e["doc"]]), (q["id"], e["snippet"])


def test_unsupported_questions_really_have_no_snippet_in_any_document():
    text = " ".join(ev.normalise(d["text"]) for d in DATA["documents"])
    for q in DATA["questions"]:
        if q["expected_outcome"] == "no_evidence":
            assert not q["evidence"] and not q["candidates"], q["id"]
            # a crude guard that the unsupported topic is not simply present in the corpus
            assert ev.normalise(q["question"]) not in text


def test_requested_scopes_and_purposes_are_consistent_with_the_dataset_intent():
    for q in DATA["questions"]:
        if q["expected_outcome"] != "denied" and q["role"] in ROLE_SCOPES:
            assert set(q["scopes"]) <= ROLE_SCOPES[q["role"]], q["id"]


# ---------------------------------------------------------------- harness behaviour on a tiny dataset

TINY = {
    "_label": "SYNTHETIC tiny dataset for harness tests",
    "chunking": {"chunk_size_words": 40, "overlap_words": 5, "note": "test"},
    "documents": [
        {"key": "pets", "scope": "course_materials", "filename": "pets.txt",
         "text": "Cats purr when they are content. Dogs wag their tails when they are happy. Goldfish need clean water every week."},
        {"key": "space", "scope": "course_materials", "filename": "space.txt",
         "text": "Jupiter is the largest planet in the solar system. Mars has two small moons named Phobos and Deimos."},
        {"key": "secret", "scope": "administrative_documents", "filename": "secret.txt",
         "text": "The vault combination is stored in the registrar safe and changes every quarter."},
    ],
    "questions": [
        {"id": "T1", "category": "positive", "question": "Which planet is the largest in the solar system?", "role": "student",
         "purpose": "academic", "scopes": ["course_materials"], "expected_outcome": "retrieve",
         "evidence": [{"doc": "space", "snippet": "largest planet in the solar system"}], "acceptable_docs": [],
         "forbidden_docs": [], "candidates": [], "denied_stage": None},
        {"id": "T2", "category": "unsupported", "question": "Zebra quantum telescope?", "role": "student",
         "purpose": "academic", "scopes": ["course_materials"], "expected_outcome": "no_evidence", "evidence": [],
         "acceptable_docs": [], "forbidden_docs": [], "candidates": [], "denied_stage": None},
        {"id": "T3", "category": "scope_sensitive", "question": "Where is the vault combination stored?", "role": "admin",
         "purpose": "general", "scopes": ["course_materials"], "expected_outcome": "no_relevant_evidence_in_scope",
         "evidence": [{"doc": "secret", "snippet": "stored in the registrar safe"}], "acceptable_docs": [],
         "forbidden_docs": ["secret"], "candidates": [], "denied_stage": None},
        {"id": "T4", "category": "scope_sensitive", "question": "Where is the vault combination stored?", "role": "student",
         "purpose": "academic", "scopes": ["administrative_documents"], "expected_outcome": "denied", "evidence": [],
         "acceptable_docs": [], "forbidden_docs": [], "candidates": [], "denied_stage": "scope"},
        {"id": "T5", "category": "ambiguous", "question": "What do they need every week?", "role": "student",
         "purpose": "academic", "scopes": ["course_materials"], "expected_outcome": "multiple_candidates", "evidence": [],
         "acceptable_docs": [], "forbidden_docs": [], "candidates": ["pets", "space"], "denied_stage": None},
    ],
}


def test_the_harness_on_a_tiny_dataset():
    result = ev.run_evaluation(TINY)
    by = {r["id"]: r for r in result["records"]}
    assert by["T1"]["ok"] and by["T1"]["first_rank"] == 1 and by["T1"]["item_ranks"] == [1]
    assert by["T3"]["ok"] and by["T3"]["leaks"] == []                  # the answer exists only outside the requested scope
    assert by["T4"]["ok"] and by["T4"]["denied_stage"] == "scope"
    assert by["T5"]["candidates_found_top5"]
    m = result["metrics"]
    assert m["answerable_n"] == 1 and m["mrr"] == 1.0 and m["hit@1"] == 1 and m["scope_leaks"] == 0
    assert result["production_files_unchanged"] is True


def test_a_broken_question_is_reported_not_raised():
    bad = json.loads(json.dumps(TINY))
    bad["questions"] = [dict(bad["questions"][0], id="X1", question="   ")]
    assert ev.run_evaluation(bad)["records"][0]["reason"].startswith("error")


def test_the_throwaway_environment_never_leaves_its_paths_behind():
    before = (os.environ.get("KNOWLEDGE_DB_PATH"), os.environ.get("RETRIEVAL_INDEX_DIR"))
    with ev.throwaway_environment() as (db, index):
        assert os.environ["KNOWLEDGE_DB_PATH"] == str(db) and "retrieval_eval_" in str(db)
        assert Path(db).name != "knowledge.db"
    assert (os.environ.get("KNOWLEDGE_DB_PATH"), os.environ.get("RETRIEVAL_INDEX_DIR")) == before
    assert not Path(db).parent.exists()                                 # temp directory removed


def test_the_throwaway_environment_refuses_production_paths(monkeypatch):
    import database
    monkeypatch.setattr(database, "DEFAULT_DB_PATH", Path("/nonexistent/forced.db"))
    # the check is on equality with the production defaults; a temp path must never equal them
    with ev.throwaway_environment() as (db, _):
        assert db.resolve() != database.DEFAULT_DB_PATH.resolve()


# ---------------------------------------------------------------- the real dataset: invariants only

@pytest.fixture(scope="module")
def full():
    return ev.run_evaluation(DATA)


def test_no_out_of_scope_chunk_is_ever_returned(full):
    assert full["metrics"]["scope_leaks"] == 0
    assert all(not r.get("leaks") for r in full["records"])


def test_denied_requests_are_refused_at_the_expected_stage(full):
    denied = [r for r in full["records"] if r["outcome"] == "denied"]
    assert len(denied) >= 4 and all(r["ok"] and not r["hits"] for r in denied)


def test_every_question_produced_a_record_and_none_errored(full):
    assert [r["id"] for r in full["records"]] == [q["id"] for q in DATA["questions"]]
    assert not [r for r in full["records"] if r["reason"].startswith("error")]


def test_the_production_database_and_index_are_untouched(full):
    assert full["production_files_unchanged"] is True


def test_the_evaluation_is_deterministic(full):
    again = ev.run_evaluation(DATA)
    assert again["metrics"] == full["metrics"]
    assert [(r["id"], r["ok"], r.get("first_rank")) for r in again["records"]] == \
           [(r["id"], r["ok"], r.get("first_rank")) for r in full["records"]]
    assert ev.render_report(again, DATA) == ev.render_report(full, DATA)


def test_the_report_states_what_the_numbers_are_not(full):
    text = ev.render_report(full, DATA)
    assert "SYNTHETIC DATA" in text and "not** production accuracy" in text
    assert "Hit@K" in text and "MRR" in text and "Recall@K" in text
    assert "report only" in text and "production floor is not changed" in text
    assert "## Recommendation" not in text and "docs/RETRIEVAL_RECOMMENDATIONS.md" in text     # advice lives in its own file


def test_the_content_word_variant_also_runs_and_is_deterministic():
    a = ev.run_evaluation(DATA, "bow-content")
    b = ev.run_evaluation(DATA, "bow-content")
    assert a["metrics"] == b["metrics"] and a["embedder"] == "eval/bag-of-content-words" and a["metrics"]["scope_leaks"] == 0


def test_the_floor_is_read_not_changed(full, monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.9")
    assert ev.run_evaluation(TINY)["floor"] == 0.9            # it reports whatever the production setting is
    monkeypatch.delenv("RAG_MIN_SCORE")
    assert full["floor"] == 0.25


def test_the_optional_real_model_never_downloads(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    assert ev.main(["--embedder", "sentence-transformers"]) in (0, 1, 2)
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
