"""
Tests for governed retrieval: ranking, metadata, empty collections, unknown
references, and (most important) authorization and isolation boundaries.
"""

import json

import numpy as np
import pytest

import database
from fake_embedder import BagOfWordsEmbedder, ExplodingEmbedder
from retrieval import builder, config
from retrieval.errors import (
    InvalidRetrievalRequest,
    RetrievalAuthorizationError,
    VectorIndexError,
)
from retrieval.service import RetrievalService
from retrieval.vector_index import IndexEntry, ScopeIndex
from retrieval_helpers import seed_document

FEES = "Tuition fees must be paid before the semester registration deadline each year"
EXAMS = "Examination hall rules forbid mobile phones and require student identity cards"
LIBRARY = "The central library opens at nine and lends books for fourteen days"
ETHICS = "Research ethics approval is required before collecting data from human participants"
BUDGET = "The administrative budget committee approves departmental spending every quarter"
SECRET = "CONFIDENTIAL salary revision proposal for faculty tuition fees"


def make_service(embedder=None):
    embedder = embedder or BagOfWordsEmbedder()
    return RetrievalService(embedder_provider=lambda: embedder)


@pytest.fixture
def corpus():
    """Documents in all four scopes, indexed with the fake embedder."""
    ids = {
        "fees": seed_document("course_materials", "fees.txt", text=FEES)[0],
        "exams": seed_document("academic_regulations", "exams.txt", text=EXAMS)[0],
        "library": seed_document("course_materials", "library.txt", text=LIBRARY)[0],
        "ethics": seed_document("research_documents", "ethics.txt", text=ETHICS)[0],
        "budget": seed_document("administrative_documents", "budget.txt", text=BUDGET)[0],
    }
    builder.build_indexes(BagOfWordsEmbedder())
    return ids


_DEFAULT_SCOPES = object()


def search(service, role="admin", purpose="general", scopes=_DEFAULT_SCOPES,
           question="when is the tuition fee deadline", **kw):
    if scopes is _DEFAULT_SCOPES:
        scopes = ["course_materials"]  # an explicit None is passed through unchanged
    return service.retrieve(role=role, purpose=purpose, requested_scopes=scopes, question=question, **kw)


# ---------------------------------------------------------------------------
# Semantic similarity retrieval
# ---------------------------------------------------------------------------

def test_most_relevant_chunk_comes_first(corpus):
    result = search(make_service(), question="when must I pay the tuition fee")
    assert [h.document_id for h in result.hits][0] == corpus["fees"]
    assert result.hits[0].score > result.hits[1].score


def test_different_questions_find_different_documents(corpus):
    service = make_service()
    assert search(service, question="library opening hours and book lending").hits[0].document_id == corpus["library"]
    assert search(service, question="tuition fee payment deadline").hits[0].document_id == corpus["fees"]


def test_scores_are_sorted_best_first_and_are_cosine_values(corpus):
    result = search(make_service(), scopes=["course_materials", "academic_regulations"])
    scores = [h.score for h in result.hits]
    assert scores == sorted(scores, reverse=True)
    assert all(-1.0001 <= s <= 1.0001 for s in scores)


def test_asking_with_the_exact_chunk_text_scores_about_one(corpus):
    result = search(make_service(), question=FEES)
    assert result.hits[0].document_id == corpus["fees"]
    assert result.hits[0].score == pytest.approx(1.0, abs=1e-4)


def test_top_k_limits_the_number_of_results(corpus):
    service = make_service()
    assert len(search(service, scopes=["course_materials", "academic_regulations"], top_k=1).hits) == 1
    assert len(search(service, scopes=["course_materials", "academic_regulations"], top_k=2).hits) == 2
    assert len(search(service, scopes=["course_materials", "academic_regulations"], top_k=20).hits) == 3


def test_default_top_k_is_used_when_not_given(corpus):
    for i in range(8):
        seed_document("course_materials", f"extra{i}.txt", text=f"extra document number {i} about fees")
    builder.build_indexes(BagOfWordsEmbedder())
    assert len(search(make_service()).hits) == config.DEFAULT_TOP_K == 5


def test_results_merge_across_several_scopes_by_score(corpus):
    result = search(make_service(), scopes=["course_materials", "research_documents"],
                    question="research ethics approval human participants")
    assert result.hits[0].document_id == corpus["ethics"]
    assert set(result.scopes_searched) == {"course_materials", "research_documents"}


def test_duplicate_requested_scopes_are_searched_once(corpus):
    result = search(make_service(), scopes=["course_materials", "course_materials"])
    assert result.scopes_searched == ["course_materials"]
    ids = [h.chunk_id for h in result.hits]
    assert len(ids) == len(set(ids))


def test_ranking_is_deterministic(corpus):
    service = make_service()
    first = [h.chunk_id for h in search(service, scopes=["course_materials", "academic_regulations"]).hits]
    second = [h.chunk_id for h in search(service, scopes=["course_materials", "academic_regulations"]).hits]
    assert first == second


# ---------------------------------------------------------------------------
# Source metadata preservation
# ---------------------------------------------------------------------------

def test_hits_carry_full_source_metadata_for_a_txt_document(corpus):
    hit = search(make_service(), question=FEES).hits[0]
    assert hit.document_id == corpus["fees"]
    assert hit.filename == "fees.txt"
    assert hit.knowledge_scope == "course_materials"
    assert hit.chunk_id == f"{corpus['fees']}_chunk_0000"
    assert hit.chunk_index == 0
    assert hit.page_number is None  # TXT has no pages
    assert hit.text == FEES


def test_page_numbers_are_preserved_for_pdf_documents():
    document_id, chunks = seed_document(
        "course_materials", "handbook.pdf",
        pages=["introduction to the university", "scholarship eligibility and application rules",
               "hostel allocation policy"],
    )
    builder.build_indexes(BagOfWordsEmbedder())
    hit = search(make_service(), question="scholarship eligibility application").hits[0]
    assert hit.document_id == document_id
    assert hit.page_number == 2
    assert hit.chunk_id == chunks[1].chunk_id
    assert hit.filename == "handbook.pdf"


def test_to_source_contains_citation_fields_and_a_short_excerpt():
    seed_document("course_materials", "long.txt", text="word " * 400)
    builder.build_indexes(BagOfWordsEmbedder())
    hit = search(make_service(), question="word").hits[0]
    source = hit.to_source()
    assert set(source) == {"document_id", "filename", "chunk_id", "page_number", "score", "excerpt"}
    assert len(source["excerpt"]) == config.EXCERPT_CHARS
    assert len(hit.text) > config.EXCERPT_CHARS  # the full chunk is longer than the excerpt
    assert isinstance(source["score"], float)
    assert hit.to_source(excerpt_chars=10)["excerpt"] == hit.text[:10]


def test_metadata_matches_sqlite_not_the_index_file(corpus, isolated_index_dir):
    # The index file only stores IDs. Renaming the document in SQLite shows up immediately.
    with database.get_connection() as connection:
        connection.execute("UPDATE documents SET filename = ? WHERE document_id = ?",
                           ("renamed.txt", corpus["fees"]))
    assert search(make_service(), question=FEES).hits[0].filename == "renamed.txt"
    meta = (isolated_index_dir / "course_materials.index.json").read_text(encoding="utf-8")
    assert "renamed.txt" not in meta and "fees.txt" not in meta  # no filenames or text in the index


def test_index_metadata_never_contains_chunk_text(corpus, isolated_index_dir):
    for path in isolated_index_dir.glob("*.index.json"):
        content = path.read_text(encoding="utf-8")
        for sentence in (FEES, EXAMS, LIBRARY, ETHICS, BUDGET):
            assert sentence not in content


# ---------------------------------------------------------------------------
# Empty collections
# ---------------------------------------------------------------------------

def test_no_index_returns_no_hits_and_never_loads_the_model():
    service = RetrievalService(embedder_provider=ExplodingEmbedder)
    result = search(service)
    assert result.hits == []
    assert result.index_available is False
    assert result.scopes_without_index == ["course_materials"]
    assert result.scopes_searched == []


def test_empty_database_gives_empty_result_even_after_a_build():
    builder.build_indexes(BagOfWordsEmbedder())
    result = search(RetrievalService(embedder_provider=ExplodingEmbedder))
    assert result.hits == [] and result.index_available is False


def test_a_scope_with_documents_only_elsewhere_is_empty(corpus):
    database.delete_document(corpus["ethics"])
    builder.build_indexes(BagOfWordsEmbedder())  # removes the research index
    result = search(RetrievalService(embedder_provider=ExplodingEmbedder),
                    scopes=["research_documents"], role="researcher")
    assert result.hits == [] and result.scopes_without_index == ["research_documents"]


def test_scopes_without_index_are_reported_next_to_searched_scopes(corpus):
    database.delete_document(corpus["ethics"])
    builder.build_indexes(BagOfWordsEmbedder())
    result = search(make_service(), scopes=["course_materials", "research_documents"])
    assert result.scopes_searched == ["course_materials"]
    assert result.scopes_without_index == ["research_documents"]
    assert result.hits


# ---------------------------------------------------------------------------
# Unknown or stale references
# ---------------------------------------------------------------------------

def test_deleted_documents_are_never_returned(corpus):
    database.delete_document(corpus["fees"])  # index file still contains its vector
    result = search(make_service(), question=FEES)
    assert corpus["fees"] not in [h.document_id for h in result.hits]
    assert FEES not in [h.text for h in result.hits]
    assert result.stale_hits_skipped >= 1
    assert result.hits  # the remaining documents are still found


def test_deleting_everything_returns_nothing_but_does_not_crash(corpus):
    for document_id in corpus.values():
        database.delete_document(document_id)
    result = search(make_service(), scopes=["course_materials", "academic_regulations"])
    assert result.hits == []
    assert result.stale_hits_skipped > 0


def test_stale_vectors_do_not_reduce_the_number_of_results(corpus):
    for i in range(6):
        seed_document("course_materials", f"more{i}.txt", text=f"tuition fees note {i}")
    builder.build_indexes(BagOfWordsEmbedder())
    # Confirm the fee document really is the best match before it is deleted.
    assert search(make_service(), question=FEES, top_k=5).hits[0].document_id == corpus["fees"]
    database.delete_document(corpus["fees"])  # the BEST match disappears from SQLite only
    result = search(make_service(), question=FEES, top_k=5)
    assert corpus["fees"] not in [h.document_id for h in result.hits]
    assert len(result.hits) == 5  # over-fetching fills the gap


def build_forged_index(directory, scope, entries, text="forged entry"):
    embedder = BagOfWordsEmbedder()
    vectors = embedder.embed_texts([text] * len(entries))
    ScopeIndex.build(scope, embedder.model_name, entries, vectors).save(directory)


def test_index_entry_pointing_at_an_unknown_chunk_is_ignored(isolated_index_dir):
    build_forged_index(isolated_index_dir, "course_materials",
                       [IndexEntry("ghost-chunk-0001", "ghost-document")])
    result = search(make_service(), question="forged entry")
    assert result.hits == []
    assert result.stale_hits_skipped == 1
    assert result.index_available is True


def test_index_entry_with_the_wrong_document_id_is_ignored(isolated_index_dir):
    _, chunks = seed_document("course_materials", "real.txt", text="forged entry text")
    build_forged_index(isolated_index_dir, "course_materials",
                       [IndexEntry(chunks[0].chunk_id, "some-other-document-id")])
    assert search(make_service(), question="forged entry").hits == []


def test_chunk_whose_document_moved_to_another_scope_is_ignored(corpus):
    with database.get_connection() as connection:
        connection.execute("UPDATE documents SET knowledge_scope = ? WHERE document_id = ?",
                           ("administrative_documents", corpus["fees"]))
    # The course_materials index still lists the fee chunk, but SQLite now says it is
    # administrative. A student must not receive it.
    result = search(make_service(), role="student", question=FEES)
    assert corpus["fees"] not in [h.document_id for h in result.hits]


def test_forged_entry_pointing_at_a_forbidden_scopes_chunk_is_ignored(corpus, isolated_index_dir):
    # Someone edits the allowed scope's index so it points at an administrative chunk.
    with database.get_connection() as connection:
        admin_chunk = connection.execute(
            "SELECT chunk_id, document_id FROM chunks WHERE document_id = ?", (corpus["budget"],)
        ).fetchone()
    build_forged_index(isolated_index_dir, "course_materials",
                       [IndexEntry(admin_chunk["chunk_id"], admin_chunk["document_id"])],
                       text="administrative budget committee")
    result = search(make_service(), role="student", question="administrative budget committee")
    assert result.hits == []  # the chunk exists, but its scope is not course_materials


def test_documents_not_yet_indexed_are_simply_not_found(corpus):
    seed_document("course_materials", "new.txt", text="brand new regulation about parking")
    result = search(make_service(), question="brand new regulation about parking")
    assert "new.txt" not in [h.filename for h in result.hits]


def test_new_documents_become_searchable_after_a_rebuild(corpus):
    service = make_service()
    search(service)  # loads and caches the old index
    new_id, _ = seed_document("course_materials", "parking.txt", text="parking permit regulation for vehicles")
    builder.build_indexes(BagOfWordsEmbedder())
    result = search(service, question="parking permit regulation vehicles")
    assert result.hits[0].document_id == new_id


# ---------------------------------------------------------------------------
# Authorization BEFORE retrieval, and isolation
# ---------------------------------------------------------------------------

class Spy:
    """Records every index load and every embedding, to prove what did NOT happen."""

    def __init__(self, monkeypatch):
        self.loaded_scopes = []
        self.embedder = BagOfWordsEmbedder()
        original = ScopeIndex.load.__func__

        def recording_load(cls, directory, scope):
            self.loaded_scopes.append(scope)
            return original(cls, directory, scope)

        monkeypatch.setattr(ScopeIndex, "load", classmethod(recording_load))

    @property
    def service(self):
        return RetrievalService(embedder_provider=lambda: self.embedder)


@pytest.fixture
def spy(monkeypatch, corpus):
    return Spy(monkeypatch)


@pytest.mark.parametrize(
    "role, scopes",
    [
        ("student", ["research_documents"]),
        ("student", ["administrative_documents"]),
        ("student", ["course_materials", "research_documents"]),  # one bad scope refuses ALL
        ("researcher", ["administrative_documents"]),
        ("researcher", ["academic_regulations"]),
        ("researcher", ["course_materials", "administrative_documents"]),
    ],
)
def test_forbidden_scopes_are_refused_before_anything_is_opened(spy, role, scopes):
    with pytest.raises(RetrievalAuthorizationError) as info:
        search(spy.service, role=role, scopes=scopes)
    assert info.value.stage == "scope"
    assert spy.loaded_scopes == []        # no index was opened
    assert spy.embedder.calls == 0        # the question was never embedded


def test_forbidden_purpose_is_refused_before_anything_is_opened(spy):
    with pytest.raises(RetrievalAuthorizationError) as info:
        search(spy.service, role="student", purpose="research")
    assert info.value.stage == "purpose"
    assert spy.loaded_scopes == [] and spy.embedder.calls == 0


@pytest.mark.parametrize("scopes", [None, [], ["made_up_scope"], ["../research_documents"]])
def test_missing_empty_or_unknown_scopes_are_refused(spy, scopes):
    with pytest.raises(RetrievalAuthorizationError):
        search(spy.service, scopes=scopes)
    assert spy.loaded_scopes == [] and spy.embedder.calls == 0


def test_unknown_role_is_refused(spy):
    with pytest.raises(RetrievalAuthorizationError):
        search(spy.service, role="visitor")
    assert spy.loaded_scopes == []


def test_authorization_is_checked_before_the_question_is_validated(spy):
    with pytest.raises(RetrievalAuthorizationError):
        search(spy.service, role="student", scopes=["research_documents"], question="")
    with pytest.raises(RetrievalAuthorizationError):
        search(spy.service, role="student", scopes=["research_documents"], top_k=-5)


def test_only_the_requested_scopes_indexes_are_ever_opened(spy):
    search(spy.service, role="student", scopes=["course_materials"])
    assert spy.loaded_scopes == ["course_materials"]  # not the other three that exist


def test_a_student_never_sees_documents_from_other_scopes(corpus):
    # Plant a research document with the SAME text as the fee document, so it would
    # rank first if the scope boundary leaked.
    leak_id, _ = seed_document("research_documents", "leak.txt", text=FEES)
    seed_document("administrative_documents", "leak2.txt", text=FEES)
    builder.build_indexes(BagOfWordsEmbedder())

    result = search(make_service(), role="student", scopes=["course_materials", "academic_regulations"],
                    question=FEES, top_k=20)
    assert leak_id not in [h.document_id for h in result.hits]
    assert {h.knowledge_scope for h in result.hits} <= {"course_materials", "academic_regulations"}
    assert "leak.txt" not in [h.filename for h in result.hits]
    assert "leak2.txt" not in [h.filename for h in result.hits]


def test_confidential_text_in_a_forbidden_scope_is_never_returned(corpus):
    seed_document("administrative_documents", "salary.txt", text=SECRET)
    builder.build_indexes(BagOfWordsEmbedder())
    result = search(make_service(), role="student", question="salary revision proposal tuition fees", top_k=20)
    assert all("CONFIDENTIAL" not in h.text for h in result.hits)
    assert "CONFIDENTIAL" not in json.dumps([h.to_source() for h in result.hits])


def test_researcher_sees_research_and_course_scopes_only(corpus):
    result = search(make_service(), role="researcher", scopes=["course_materials", "research_documents"],
                    question="ethics approval fees library", top_k=20)
    assert {h.knowledge_scope for h in result.hits} == {"course_materials", "research_documents"}
    assert corpus["exams"] not in [h.document_id for h in result.hits]
    assert corpus["budget"] not in [h.document_id for h in result.hits]


def test_admin_can_search_every_scope(corpus):
    scopes = ["academic_regulations", "course_materials", "research_documents", "administrative_documents"]
    result = search(make_service(), role="admin", scopes=scopes, question="rules approval fees library budget", top_k=20)
    assert {h.knowledge_scope for h in result.hits} == set(scopes)


def test_each_roles_results_differ_for_the_same_question(corpus):
    question = "ethics approval budget committee examination rules"
    student = search(make_service(), role="student", scopes=["academic_regulations", "course_materials"],
                     question=question, top_k=20)
    researcher = search(make_service(), role="researcher", scopes=["research_documents", "course_materials"],
                        question=question, top_k=20)
    assert corpus["exams"] in [h.document_id for h in student.hits]
    assert corpus["exams"] not in [h.document_id for h in researcher.hits]
    assert corpus["ethics"] in [h.document_id for h in researcher.hits]
    assert corpus["ethics"] not in [h.document_id for h in student.hits]


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("question", ["", "   ", "\n\t", None, 123])
def test_empty_or_non_text_questions_are_rejected(corpus, question):
    with pytest.raises(InvalidRetrievalRequest):
        search(make_service(), question=question)


def test_overlong_question_is_rejected(corpus):
    with pytest.raises(InvalidRetrievalRequest):
        search(make_service(), question="x" * (config.MAX_QUESTION_CHARS + 1))
    search(make_service(), question="x" * config.MAX_QUESTION_CHARS)  # exactly at the limit is fine


@pytest.mark.parametrize("top_k", [0, -1, config.MAX_TOP_K + 1, 2.5, "5", True])
def test_invalid_top_k_is_rejected(corpus, top_k):
    with pytest.raises(InvalidRetrievalRequest):
        search(make_service(), top_k=top_k)


def test_question_whitespace_is_trimmed(corpus):
    padded = search(make_service(), question="   " + FEES + "  \n")
    clean = search(make_service(), question=FEES)
    assert [h.chunk_id for h in padded.hits] == [h.chunk_id for h in clean.hits]


# ---------------------------------------------------------------------------
# Index and model problems surface as safe errors
# ---------------------------------------------------------------------------

def test_index_built_with_another_model_is_refused(corpus):
    other = BagOfWordsEmbedder(model_name="some/other-model")
    with pytest.raises(VectorIndexError) as info:
        search(make_service(other))
    assert info.value.code == "index_model_mismatch"


def test_embedding_dimension_mismatch_is_refused(corpus):
    smaller = BagOfWordsEmbedder(dimension=64)  # same model name, different vector size
    with pytest.raises(VectorIndexError) as info:
        search(make_service(smaller))
    assert info.value.code == "index_dimension_mismatch"


def test_a_damaged_index_raises_instead_of_returning_partial_results(corpus, isolated_index_dir):
    (isolated_index_dir / "course_materials.index.faiss").write_bytes(b"damaged")
    with pytest.raises(VectorIndexError) as info:
        search(make_service())
    assert info.value.code == "index_corrupt"


def test_the_index_is_cached_until_its_files_change(corpus, monkeypatch):
    calls = []
    original = ScopeIndex.load.__func__

    def counting_load(cls, directory, scope):
        calls.append(scope)
        return original(cls, directory, scope)

    monkeypatch.setattr(ScopeIndex, "load", classmethod(counting_load))
    service = make_service()
    search(service)
    search(service)
    assert calls == ["course_materials"]  # loaded once, reused the second time
    service.clear_cache()
    search(service)
    assert calls == ["course_materials", "course_materials"]


def test_vectors_in_the_index_are_unit_length(corpus, isolated_index_dir):
    index = ScopeIndex.load(isolated_index_dir, "course_materials")
    for position in range(index.count):
        vector = index._index.reconstruct(position)
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-5)
