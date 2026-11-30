"""
OPTIONAL check with the REAL all-MiniLM-L6-v2 model. Skipped by default.

The normal test suite uses a fake embedder so it needs no download. This file
checks that the real model gives genuinely SEMANTIC results (matching meaning,
not just shared words). Run it once on a machine with internet access (or a
cached model):

    PowerShell:   $env:RUN_REAL_EMBEDDING_TESTS = "1"; pytest tests/test_real_model.py -v

It needs `pip install sentence-transformers`. The first run downloads ~90 MB.
"""

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_REAL_EMBEDDING_TESTS") != "1",
    reason="Set RUN_REAL_EMBEDDING_TESTS=1 to run tests that load the real embedding model.",
)

from retrieval import builder
from retrieval.embedder import SentenceTransformerEmbedder
from retrieval.service import RetrievalService
from retrieval_helpers import seed_document


@pytest.fixture(scope="module")
def real_embedder():
    return SentenceTransformerEmbedder()


def test_model_produces_384_dimensional_unit_vectors(real_embedder):
    vectors = real_embedder.embed_texts(["hello world", "another sentence"])
    assert vectors.shape == (2, 384)
    assert abs(float((vectors[0] ** 2).sum()) - 1.0) < 1e-4


def test_synonyms_with_no_shared_words_are_closer_than_unrelated_text(real_embedder):
    query = real_embedder.embed_query("How much money do I owe the university each term?")
    related = real_embedder.embed_query("Semester tuition charges are due before enrolment closes.")
    unrelated = real_embedder.embed_query("The cafeteria serves vegetarian pizza on Fridays.")
    assert float(query @ related) > float(query @ unrelated)


def test_end_to_end_semantic_retrieval(real_embedder):
    seed_document("course_materials", "fees.txt",
                  text="Semester tuition charges are due before enrolment closes.")
    seed_document("course_materials", "food.txt",
                  text="The cafeteria serves vegetarian pizza on Fridays.")
    builder.build_indexes(real_embedder)
    service = RetrievalService(embedder_provider=lambda: real_embedder)
    result = service.retrieve(role="student", purpose="academic", requested_scopes=["course_materials"],
                              question="How much money do I owe the university each term?", top_k=2)
    assert result.hits[0].filename == "fees.txt"
