"""Settings for semantic retrieval (all in one place)."""

import os
from pathlib import Path

# The embedding model. all-MiniLM-L6-v2 is small (~90 MB), free, runs on a
# normal laptop CPU and produces 384-number vectors. Override with the
# EMBEDDING_MODEL environment variable (the index records which model built it).
DEFAULT_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

# Where the vector indexes are stored: backend/data/index/ (Git-ignored).
DEFAULT_INDEX_DIR = Path(__file__).resolve().parent.parent / "data" / "index"

DEFAULT_TOP_K = 5          # chunks returned when the caller does not choose
MAX_TOP_K = 20             # hard upper limit for top_k
OVERFETCH_FACTOR = 3       # search top_k * 3, because stale vectors may be dropped
EMBED_BATCH_SIZE = 32      # chunks embedded per batch while building an index
MAX_QUESTION_CHARS = 1000  # same limit as the /query request
EXCERPT_CHARS = 200        # length of the text excerpt returned with a source

# Bump this when the index file layout changes. Older files are then rejected.
INDEX_FORMAT_VERSION = 1


def get_model_name() -> str:
    """Model name, read each time so tests and scripts can change it."""
    return os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL_NAME)


def get_index_dir() -> Path:
    """Index folder, read each time so tests can point it at a temp folder."""
    return Path(os.environ.get("RETRIEVAL_INDEX_DIR", str(DEFAULT_INDEX_DIR)))
