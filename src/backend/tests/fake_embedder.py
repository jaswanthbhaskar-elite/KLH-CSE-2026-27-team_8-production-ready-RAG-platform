"""
A tiny fake embedder for tests: no model, no download, fully deterministic.

It hashes each word into one of `dimension` slots and counts words, so two
texts that SHARE words get similar vectors. That is lexical overlap, not true
semantic understanding. It is enough to test the retrieval pipeline
(ranking, persistence, authorization, metadata). Real semantic quality is
checked separately by tests/test_real_model.py, which is skipped by default.
"""

import re
import zlib
from typing import Sequence

import numpy as np

from retrieval.embedder import to_unit_matrix

_WORD = re.compile(r"[a-z0-9]+")


class BagOfWordsEmbedder:
    def __init__(self, dimension: int = 512, model_name: str = "test/bag-of-words"):
        self.model_name = model_name
        self._dimension = dimension
        self.calls = 0  # how many times embed_texts ran (to prove it was or was not used)

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        self.calls += 1
        matrix = np.zeros((len(texts), self._dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                matrix[row, zlib.crc32(word.encode()) % self._dimension] += 1.0
        return to_unit_matrix(matrix, expected_dimension=self._dimension)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_texts([text])[0]


class ExplodingEmbedder:
    """Fails the test if anything tries to embed text (proves a code path never ran)."""

    model_name = "test/bag-of-words"
    dimension = 512

    def embed_texts(self, texts):
        raise AssertionError("embedder must not be used on this code path")

    def embed_query(self, text):
        raise AssertionError("embedder must not be used on this code path")
