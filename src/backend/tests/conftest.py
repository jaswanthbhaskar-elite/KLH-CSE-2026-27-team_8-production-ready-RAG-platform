"""
Runs before the tests are collected.

- Sends audit logs to a temporary file (not backend/logs/audit.log) and
  silences console audit output, so test runs stay clean.
- Gives EVERY test its own empty SQLite database and its own empty vector
  index folder, so tests can never read or change the real
  backend/data/knowledge.db or backend/data/index/.
"""

import json
import logging
import os
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault(
    "AUDIT_LOG_FILE",
    str(Path(tempfile.gettempdir()) / "knowledge_platform_test_audit.log"),
)
os.environ.setdefault("AUDIT_LOG_CONSOLE", "0")

# Never read a developer's backend/.env, and never use real secrets or a real
# Ollama in tests. Password hashing is made cheap so the suite stays fast
# (production defaults are in auth/config.py).
os.environ["RAG_SKIP_DOTENV"] = "1"
os.environ["AUTH_SECRET_KEY"] = "test-secret-key-for-automated-tests-only-0123456789"
os.environ["AUTH_ARGON2_TIME_COST"] = "1"
os.environ["AUTH_ARGON2_MEMORY_KIB"] = "8"
os.environ["AUTH_ARGON2_PARALLELISM"] = "1"
os.environ["AUTH_ALLOWED_EMAIL_DOMAINS"] = ""
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:9"  # nothing listens here
os.environ.pop("OLLAMA_MODEL", None)

# Safety net: even code that runs at import time (before any fixture) must
# not touch the real database.
os.environ["KNOWLEDGE_DB_PATH"] = str(
    Path(tempfile.gettempdir()) / "knowledge_platform_test_import.db"
)
os.environ["RETRIEVAL_INDEX_DIR"] = str(
    Path(tempfile.gettempdir()) / "knowledge_platform_test_import_index"
)


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    """Point KNOWLEDGE_DB_PATH at a fresh temporary file for each test."""
    db_path = tmp_path / "test_knowledge.db"
    monkeypatch.setenv("KNOWLEDGE_DB_PATH", str(db_path))
    return db_path


@pytest.fixture(autouse=True)
def isolated_index_dir(tmp_path, monkeypatch):
    """
    Point RETRIEVAL_INDEX_DIR at an empty temporary folder for each test and
    remove any fake embedder afterwards, so tests never read the real
    backend/data/index/ folder and never load the real embedding model.
    """
    index_dir = tmp_path / "test_index"
    monkeypatch.setenv("RETRIEVAL_INDEX_DIR", str(index_dir))
    yield index_dir
    from retrieval import runtime

    runtime.reset()


@pytest.fixture(autouse=True)
def isolated_auth_and_llm():
    """
    Fresh login limiter, and a generator that behaves like "Ollama is not
    running" unless a test installs its own. This guarantees that ordinary
    tests can never reach a real Ollama on the developer's machine.
    """
    from auth.ratelimit import limiter
    from llm import runtime as llm_runtime
    from llm.errors import LLMUnavailable

    class OllamaDown:
        def generate(self, question, hits):
            raise LLMUnavailable()

        def status(self):
            return {"reachable": False, "model": None, "model_ready": False, "installed_models": [],
                    "error_code": "ollama_unavailable", "detail": LLMUnavailable.reason}

    limiter.reset()
    llm_runtime.reset_limits()     # generation slots, per-account query counters, cached model name
    llm_runtime.set_generator_override(OllamaDown())
    yield
    llm_runtime.reset()


class AuditCapture(logging.Handler):
    """Collects audit log lines so tests can inspect them."""

    def __init__(self):
        super().__init__()
        self.raw = []

    def emit(self, record):
        self.raw.append(record.getMessage())

    @property
    def events(self):
        return [json.loads(line) for line in self.raw]


@pytest.fixture
def audit_log():
    """Capture audit events written during a test (used by test_documents.py)."""
    from governance.audit import audit_logger

    handler = AuditCapture()
    audit_logger.addHandler(handler)
    yield handler
    audit_logger.removeHandler(handler)
