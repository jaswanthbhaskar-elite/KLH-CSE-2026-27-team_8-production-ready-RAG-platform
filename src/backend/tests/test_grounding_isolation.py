"""
Slice 1 isolation: the grounding package is offline and not wired into the
live pipeline. These tests fail if that changes before Slice 2 is approved.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
PKG = BACKEND / "grounding"
FORBIDDEN_IN_PKG = {"socket", "requests", "httpx", "urllib", "urllib3", "aiohttp", "http", "ftplib", "smtplib",
                    "sqlite3", "faiss", "sentence_transformers", "torch", "ollama", "subprocess", "fastapi",
                    "main", "database", "llm", "auth", "governance", "retrieval", "ingestion", "routers"}


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0]


def test_package_imports_nothing_that_touches_network_db_or_the_app():
    seen = {}
    for py in PKG.glob("*.py"):
        for name in _imports(py):
            if name in FORBIDDEN_IN_PKG:
                seen.setdefault(py.name, []).append(name)
    assert seen == {}


def test_package_does_not_open_files_other_than_its_own_lexicon():
    for py in PKG.glob("*.py"):
        src = py.read_text(encoding="utf-8")
        assert "open(" not in src.replace("def open(", ""), py.name
        if py.name == "config.py":  # Slice 2a: the one module allowed to read GROUNDING_MODE
            assert src.count("os.environ.get(") == 1 and "getenv" not in src
            continue
        assert "environ" not in src and "getenv" not in src, py.name


def _grounding_imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names if a.name.split(".")[0] == "grounding")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and node.module.split(".")[0] == "grounding":
            yield node.module


def test_only_main_imports_grounding():
    """Slice 2a: main.py is the single integration point; every other live module stays free of grounding imports."""
    offenders = []
    for target in [BACKEND / "schemas.py", *BACKEND.glob("llm/*.py"), *BACKEND.glob("routers/*.py"),
                   *BACKEND.glob("auth/*.py"), *BACKEND.glob("retrieval/*.py"), *BACKEND.glob("governance/*.py"),
                   *BACKEND.glob("ingestion/*.py")]:
        if list(_grounding_imports(target)):
            offenders.append(str(target.relative_to(BACKEND)))
    assert offenders == []
    assert sorted(set(_grounding_imports(BACKEND / "main.py"))) == ["grounding.config", "grounding.pipeline"] or \
        set(_grounding_imports(BACKEND / "main.py")) <= {"grounding", "grounding.config", "grounding.pipeline"}


def test_importing_the_package_does_not_import_the_app():
    import sys
    import importlib

    importlib.import_module("grounding.evalkit")
    for name in ("grounding.text", "grounding.facts", "grounding.match", "grounding.question", "grounding.lexicon"):
        mod = sys.modules[name]
        assert not any(k in vars(mod) for k in ("requests", "httpx", "socket", "sqlite3"))
