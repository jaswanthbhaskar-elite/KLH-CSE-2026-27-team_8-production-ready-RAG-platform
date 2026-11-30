"""Unit tests: embeddings, vector index files, index building, SQLite lookups."""

import json
import sys
import types

import numpy as np
import pytest

import database
from fake_embedder import BagOfWordsEmbedder
from retrieval import builder, config, repository
from retrieval.embedder import SentenceTransformerEmbedder, to_unit_matrix
from retrieval.errors import EmbeddingError, VectorIndexError
from retrieval.vector_index import IndexEntry, ScopeIndex
from retrieval_helpers import seed_document


def unit(*values):
    return to_unit_matrix([values])[0]


def small_index(scope="course_materials", model="test/model"):
    """Three 3-dimensional vectors pointing along the x, y and z axes."""
    entries = [IndexEntry(f"c{i}", f"d{i}") for i in range(3)]
    vectors = np.eye(3, dtype=np.float32)
    return ScopeIndex.build(scope, model, entries, vectors)


# ---------------------------------------------------------------------------
# Embedding generation
# ---------------------------------------------------------------------------

def test_to_unit_matrix_gives_length_one_rows():
    matrix = to_unit_matrix([[3.0, 4.0], [0.0, 2.0]])
    assert matrix.dtype == np.float32
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0)
    assert np.allclose(matrix[0], [0.6, 0.8])


def test_to_unit_matrix_keeps_zero_rows_finite():
    matrix = to_unit_matrix([[0.0, 0.0], [1.0, 0.0]])
    assert np.isfinite(matrix).all()
    assert np.allclose(matrix[0], [0.0, 0.0])


@pytest.mark.parametrize(
    "bad",
    [[], [[]], [1.0, 2.0], [[float("nan"), 1.0]], [[float("inf"), 1.0]]],
    ids=["empty", "zero-width", "one-dimensional", "nan", "infinity"],
)
def test_to_unit_matrix_rejects_unusable_output(bad):
    with pytest.raises(EmbeddingError) as info:
        to_unit_matrix(bad)
    assert info.value.code == "embedding_bad_output"


def test_to_unit_matrix_rejects_wrong_dimension():
    with pytest.raises(EmbeddingError):
        to_unit_matrix([[1.0, 2.0, 3.0]], expected_dimension=2)


def test_fake_embedder_is_deterministic_and_normalized():
    embedder = BagOfWordsEmbedder()
    first = embedder.embed_texts(["tuition fee payment", "library opening hours"])
    second = embedder.embed_texts(["tuition fee payment", "library opening hours"])
    assert first.shape == (2, 512)
    assert np.array_equal(first, second)
    assert np.allclose(np.linalg.norm(first, axis=1), 1.0)


def test_fake_embedder_gives_similar_texts_higher_scores():
    embedder = BagOfWordsEmbedder()
    query = embedder.embed_query("how do I pay tuition fees")
    related = embedder.embed_query("tuition fees must be paid before the deadline")
    unrelated = embedder.embed_query("the library opens at nine")
    assert float(query @ related) > float(query @ unrelated)


def test_embed_query_returns_one_vector():
    vector = BagOfWordsEmbedder(dimension=64).embed_query("hello world")
    assert vector.shape == (64,)


# ---- the real embedder class, using a fake sentence_transformers module ----

class FakeSentenceTransformer:
    created = []

    def __init__(self, name, device=None, trust_remote_code=None):
        FakeSentenceTransformer.created.append((name, device, trust_remote_code))

    def get_sentence_embedding_dimension(self):
        return 4

    def encode(self, texts, batch_size, convert_to_numpy, show_progress_bar):
        # Deliberately NOT normalized, to prove our wrapper normalizes.
        return np.array([[2.0, 0.0, 0.0, 0.0] for _ in texts], dtype=np.float32)


@pytest.fixture
def fake_sentence_transformers(monkeypatch):
    FakeSentenceTransformer.created = []
    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = FakeSentenceTransformer
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    return FakeSentenceTransformer


def test_sentence_transformer_embedder_is_lazy(fake_sentence_transformers):
    embedder = SentenceTransformerEmbedder("some/model")
    assert fake_sentence_transformers.created == []  # nothing loaded yet
    embedder.embed_query("hello")
    assert len(fake_sentence_transformers.created) == 1


def test_sentence_transformer_embedder_loads_safely_and_once(fake_sentence_transformers):
    embedder = SentenceTransformerEmbedder("some/model")
    embedder.embed_texts(["a", "b"])
    embedder.embed_texts(["c"])
    assert fake_sentence_transformers.created == [("some/model", "cpu", False)]  # cpu, no remote code


def test_sentence_transformer_embedder_normalizes_output(fake_sentence_transformers):
    embedder = SentenceTransformerEmbedder("some/model")
    matrix = embedder.embed_texts(["a", "b", "c"])
    assert matrix.shape == (3, 4)
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0)
    assert embedder.dimension == 4


def test_default_model_is_all_minilm_l6_v2(monkeypatch):
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    assert SentenceTransformerEmbedder().model_name == "sentence-transformers/all-MiniLM-L6-v2"


def test_model_name_can_be_overridden_by_environment(monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "other/model")
    assert SentenceTransformerEmbedder().model_name == "other/model"


def test_missing_library_gives_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # makes import fail
    with pytest.raises(EmbeddingError) as info:
        SentenceTransformerEmbedder("some/model").embed_query("hello")
    assert info.value.code == "embedding_dependency_missing"


def test_model_load_failure_does_not_leak_details(monkeypatch):
    class Broken:
        def __init__(self, *args, **kwargs):
            raise OSError("C:\\secret\\cache\\path not found")

    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = Broken
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    with pytest.raises(EmbeddingError) as info:
        SentenceTransformerEmbedder("some/model").embed_query("hello")
    assert info.value.code == "embedding_model_unavailable"
    assert "secret" not in info.value.message


def test_encode_failure_is_wrapped(fake_sentence_transformers, monkeypatch):
    def broken_encode(self, *args, **kwargs):
        raise RuntimeError("internal detail")

    monkeypatch.setattr(fake_sentence_transformers, "encode", broken_encode)
    with pytest.raises(EmbeddingError) as info:
        SentenceTransformerEmbedder("some/model").embed_query("hello")
    assert info.value.code == "embedding_failed"
    assert "internal detail" not in info.value.message


def test_embedding_nothing_is_an_error(fake_sentence_transformers):
    with pytest.raises(EmbeddingError):
        SentenceTransformerEmbedder("some/model").embed_texts([])


# ---------------------------------------------------------------------------
# Index creation and search
# ---------------------------------------------------------------------------

def test_index_search_returns_best_match_first():
    index = small_index()
    results = index.search(unit(0.1, 1.0, 0.0), k=3)
    assert [entry.chunk_id for entry, _ in results] == ["c1", "c0", "c2"]
    scores = [score for _, score in results]
    assert scores == sorted(scores, reverse=True)
    assert results[0][1] == pytest.approx(0.995, abs=0.01)


def test_identical_vector_scores_one():
    results = small_index().search(unit(0.0, 0.0, 1.0), k=1)
    assert results[0][0].chunk_id == "c2"
    assert results[0][1] == pytest.approx(1.0, abs=1e-5)


def test_search_k_larger_than_index_returns_everything_once():
    assert len(small_index().search(unit(1.0, 1.0, 1.0), k=100)) == 3


def test_search_with_k_zero_returns_nothing():
    assert small_index().search(unit(1.0, 0.0, 0.0), k=0) == []


def test_search_rejects_wrong_dimension():
    with pytest.raises(VectorIndexError) as info:
        small_index().search(np.ones(5, dtype=np.float32), k=1)
    assert info.value.code == "index_dimension_mismatch"


def test_build_rejects_bad_input():
    entries = [IndexEntry("c0", "d0")]
    with pytest.raises(VectorIndexError):
        ScopeIndex.build("course_materials", "m", entries, np.zeros((0, 3), dtype=np.float32))
    with pytest.raises(VectorIndexError):
        ScopeIndex.build("course_materials", "m", entries, np.eye(3, dtype=np.float32))  # 3 vectors, 1 entry
    with pytest.raises(VectorIndexError):
        ScopeIndex.build("course_materials", "m", entries, np.array([[np.nan, 0, 0]], dtype=np.float32))


@pytest.mark.parametrize("scope", ["../escape", "a/b", "UPPER", "has space", "", "x" * 65, "dots.in.name"])
def test_unsafe_scope_names_are_rejected_before_touching_the_filesystem(scope, tmp_path):
    entries = [IndexEntry("c0", "d0")]
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.build(scope, "m", entries, np.eye(1, dtype=np.float32))
    assert info.value.code == "invalid_scope_name"
    with pytest.raises(VectorIndexError):
        ScopeIndex.load(tmp_path, scope)
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Index persistence and loading
# ---------------------------------------------------------------------------

def test_save_writes_index_and_metadata_files(tmp_path):
    small_index().save(tmp_path)
    assert (tmp_path / "course_materials.index.faiss").stat().st_size > 0
    meta = json.loads((tmp_path / "course_materials.index.json").read_text(encoding="utf-8"))
    assert meta["scope"] == "course_materials"
    assert meta["model_name"] == "test/model"
    assert meta["dimension"] == 3
    assert meta["count"] == 3
    assert meta["normalized"] is True
    assert meta["entries"][1] == {"chunk_id": "c1", "document_id": "d1"}  # vector -> chunk/document
    assert len(meta["index_sha256"]) == 64


def test_save_creates_missing_folders_and_leaves_no_temp_files(tmp_path):
    target = tmp_path / "nested" / "index"
    small_index().save(target)
    assert sorted(p.name for p in target.iterdir()) == [
        "course_materials.index.faiss",
        "course_materials.index.json",
    ]


def test_load_restores_the_same_index(tmp_path):
    original = small_index()
    original.save(tmp_path)
    loaded = ScopeIndex.load(tmp_path, "course_materials")

    assert loaded.scope == "course_materials"
    assert loaded.model_name == "test/model"
    assert loaded.dimension == 3
    assert loaded.count == 3
    assert loaded.entries == original.entries
    assert loaded.built_at == original.built_at

    query = unit(0.2, 0.9, 0.1)
    assert loaded.search(query, 3) == original.search(query, 3)


def test_saving_again_replaces_the_old_index(tmp_path):
    small_index().save(tmp_path)
    bigger = ScopeIndex.build(
        "course_materials", "test/model",
        [IndexEntry(f"n{i}", f"nd{i}") for i in range(5)],
        np.eye(5, dtype=np.float32),
    )
    bigger.save(tmp_path)
    loaded = ScopeIndex.load(tmp_path, "course_materials")
    assert loaded.count == 5
    assert loaded.entries[0].chunk_id == "n0"


def test_each_scope_has_its_own_files(tmp_path):
    small_index("course_materials").save(tmp_path)
    small_index("research_documents").save(tmp_path)
    assert ScopeIndex.exists(tmp_path, "course_materials")
    assert ScopeIndex.exists(tmp_path, "research_documents")
    assert not ScopeIndex.exists(tmp_path, "academic_regulations")


def test_loading_a_missing_index_is_a_clear_error(tmp_path):
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.load(tmp_path, "course_materials")
    assert info.value.code == "index_missing"


def test_a_modified_index_file_is_detected(tmp_path):
    small_index().save(tmp_path)
    path = tmp_path / "course_materials.index.faiss"
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.load(tmp_path, "course_materials")
    assert info.value.code == "index_corrupt"


def test_random_bytes_in_index_files_are_rejected_safely(tmp_path):
    small_index().save(tmp_path)
    (tmp_path / "course_materials.index.faiss").write_bytes(b"not a faiss index at all")
    with pytest.raises(VectorIndexError):
        ScopeIndex.load(tmp_path, "course_materials")


@pytest.mark.parametrize(
    "mutate",
    [
        lambda meta: meta.update(count=99),
        lambda meta: meta.update(dimension=7),
        lambda meta: meta.update(entries=meta["entries"][:-1]),
        lambda meta: meta.pop("entries"),
        lambda meta: meta.update(index_sha256="0" * 64),
        lambda meta: meta.update(count="many"),
    ],
    ids=["count", "dimension", "fewer-entries", "no-entries", "wrong-hash", "wrong-type"],
)
def test_inconsistent_metadata_is_rejected(tmp_path, mutate):
    small_index().save(tmp_path)
    meta_path = tmp_path / "course_materials.index.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    mutate(meta)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.load(tmp_path, "course_materials")
    assert info.value.code in {"index_corrupt", "index_version_mismatch"}


def test_metadata_that_is_not_json_is_rejected(tmp_path):
    small_index().save(tmp_path)
    (tmp_path / "course_materials.index.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.load(tmp_path, "course_materials")
    assert info.value.code == "index_corrupt"


def test_old_format_versions_are_rejected(tmp_path):
    small_index().save(tmp_path)
    meta_path = tmp_path / "course_materials.index.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["format_version"] = 0
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.load(tmp_path, "course_materials")
    assert info.value.code == "index_version_mismatch"


def test_an_index_cannot_be_loaded_under_another_scope_name(tmp_path):
    small_index("research_documents").save(tmp_path)
    for suffix in (".index.faiss", ".index.json"):
        (tmp_path / f"research_documents{suffix}").rename(tmp_path / f"course_materials{suffix}")
    with pytest.raises(VectorIndexError) as info:
        ScopeIndex.load(tmp_path, "course_materials")
    assert info.value.code == "index_version_mismatch"


def test_delete_and_signature(tmp_path):
    assert ScopeIndex.file_signature(tmp_path, "course_materials") is None
    small_index().save(tmp_path)
    assert ScopeIndex.file_signature(tmp_path, "course_materials") is not None
    assert ScopeIndex.delete(tmp_path, "course_materials") is True
    assert ScopeIndex.delete(tmp_path, "course_materials") is False
    assert not ScopeIndex.exists(tmp_path, "course_materials")


# ---------------------------------------------------------------------------
# SQLite lookups
# ---------------------------------------------------------------------------

def test_fetch_chunks_returns_metadata_and_ignores_unknown_ids():
    document_id, chunks = seed_document(
        "course_materials", "handbook.pdf", pages=["alpha beta", "gamma delta"]
    )
    found = repository.fetch_chunks([chunks[1].chunk_id, "no-such-chunk", "", "x' OR '1'='1"])
    assert list(found) == [chunks[1].chunk_id]
    record = found[chunks[1].chunk_id]
    assert record.document_id == document_id
    assert record.filename == "handbook.pdf"
    assert record.knowledge_scope == "course_materials"
    assert record.page_number == 2
    assert record.chunk_index == 1
    assert record.text == "gamma delta"


def test_fetch_chunks_handles_more_ids_than_one_batch():
    _, chunks = seed_document("course_materials", text=" ".join(f"w{i}" for i in range(30)),
                              chunk_size=1, overlap=0)
    ids = [c.chunk_id for c in chunks] + [f"missing-{i}" for i in range(1200)]
    assert len(repository.fetch_chunks(ids)) == 30


def test_fetch_chunks_with_no_ids_returns_nothing():
    assert repository.fetch_chunks([]) == {}


def test_only_ready_documents_are_visible_to_retrieval():
    seed_document("course_materials", "ready.txt", text="visible text", status="ready")
    _, hidden_chunks = seed_document("course_materials", "hidden.txt", text="hidden text", status="failed")
    grouped = repository.chunks_grouped_by_scope()
    assert [r.filename for r in grouped["course_materials"]] == ["ready.txt"]
    assert repository.fetch_chunks([hidden_chunks[0].chunk_id]) == {}


def test_grouping_by_scope_keeps_reading_order():
    seed_document("course_materials", "a.txt", text=" ".join(f"w{i}" for i in range(9)),
                  chunk_size=3, overlap=0)
    seed_document("research_documents", "b.txt", text="other scope")
    grouped = repository.chunks_grouped_by_scope()
    assert set(grouped) == {"course_materials", "research_documents"}
    assert [r.chunk_index for r in grouped["course_materials"]] == [0, 1, 2]


# ---------------------------------------------------------------------------
# Building indexes from SQLite
# ---------------------------------------------------------------------------

def test_build_creates_one_index_per_scope_with_id_mapping(isolated_index_dir):
    doc_a, chunks_a = seed_document("course_materials", "a.txt", text="tuition fee payment rules")
    doc_b, chunks_b = seed_document("research_documents", "b.txt", text="ethics approval process")

    report = builder.build_indexes(BagOfWordsEmbedder())

    assert report.built == {"course_materials": 1, "research_documents": 1}
    assert report.model_name == "test/bag-of-words"
    assert report.dimension == 512
    names = sorted(p.name for p in isolated_index_dir.iterdir())
    assert names == [
        "course_materials.index.faiss", "course_materials.index.json",
        "research_documents.index.faiss", "research_documents.index.json",
    ]
    loaded = ScopeIndex.load(isolated_index_dir, "course_materials")
    assert loaded.entries == [IndexEntry(chunks_a[0].chunk_id, doc_a)]
    assert loaded.model_name == "test/bag-of-words"


def test_build_with_an_empty_database_creates_nothing(isolated_index_dir):
    report = builder.build_indexes(BagOfWordsEmbedder())
    assert report.built == {}
    assert not isolated_index_dir.exists() or list(isolated_index_dir.iterdir()) == []


def test_build_embeds_in_batches(monkeypatch):
    monkeypatch.setattr(config, "EMBED_BATCH_SIZE", 4)
    seed_document("course_materials", text=" ".join(f"w{i}" for i in range(10)), chunk_size=1, overlap=0)
    embedder = BagOfWordsEmbedder()
    builder.build_indexes(embedder)
    assert embedder.calls == 3  # 10 chunks in batches of 4, 4, 2


def test_rebuild_removes_the_index_of_a_scope_with_no_documents_left(isolated_index_dir):
    document_id, _ = seed_document("course_materials", text="temporary content here")
    builder.build_indexes(BagOfWordsEmbedder())
    assert ScopeIndex.exists(isolated_index_dir, "course_materials")

    database.delete_document(document_id)
    report = builder.build_indexes(BagOfWordsEmbedder())

    assert "course_materials" in report.removed
    assert not ScopeIndex.exists(isolated_index_dir, "course_materials")


def test_rebuild_picks_up_new_documents(isolated_index_dir):
    seed_document("course_materials", text="first document")
    builder.build_indexes(BagOfWordsEmbedder())
    seed_document("course_materials", text="second document")
    builder.build_indexes(BagOfWordsEmbedder())
    assert ScopeIndex.load(isolated_index_dir, "course_materials").count == 2


def test_failed_embedding_keeps_the_previous_index(isolated_index_dir):
    seed_document("course_materials", text="stable content")
    builder.build_indexes(BagOfWordsEmbedder())
    before = ScopeIndex.load(isolated_index_dir, "course_materials")

    seed_document("course_materials", text="more content")

    class Failing(BagOfWordsEmbedder):
        def embed_texts(self, texts):
            raise EmbeddingError("embedding_failed", "The embedding model failed.")

    with pytest.raises(EmbeddingError):
        builder.build_indexes(Failing())
    after = ScopeIndex.load(isolated_index_dir, "course_materials")
    assert after.entries == before.entries


def state_of(scope):
    return {s.scope: s for s in builder.index_status()}[scope]


def test_status_reports_missing_ok_stale_orphaned_and_damaged(isolated_index_dir):
    assert state_of("course_materials").state == "ok"  # nothing to index is fine

    document_id, _ = seed_document("course_materials", text="alpha beta")
    assert state_of("course_materials").state == "missing"

    builder.build_indexes(BagOfWordsEmbedder())
    status = state_of("course_materials")
    assert (status.state, status.sqlite_chunks, status.indexed_vectors) == ("ok", 1, 1)
    assert status.model_name == "test/bag-of-words"

    seed_document("course_materials", text="gamma delta")
    assert state_of("course_materials").state == "stale"

    builder.build_indexes(BagOfWordsEmbedder())
    for chunk_owner in [d["document_id"] for d in database.list_documents()]:
        database.delete_document(chunk_owner)
    assert state_of("course_materials").state == "orphaned"

    (isolated_index_dir / "course_materials.index.faiss").write_bytes(b"garbage")
    assert state_of("course_materials").state == "damaged"


def test_status_detects_a_swapped_document_with_the_same_chunk_count(isolated_index_dir):
    old_id, _ = seed_document("course_materials", text="old document")
    builder.build_indexes(BagOfWordsEmbedder())
    database.delete_document(old_id)
    seed_document("course_materials", text="new document")  # same number of chunks
    assert state_of("course_materials").state == "stale"
