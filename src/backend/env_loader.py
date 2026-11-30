"""
Loads backend/.env into the environment (standard library only).

- Existing environment variables always win over the file.
- Lines look like NAME=value. Lines starting with # are comments.
- Set RAG_SKIP_DOTENV=1 to skip the file (the automated tests do this).
"""

import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / ".env"


def load(path: Path = ENV_FILE) -> int:
    if os.environ.get("RAG_SKIP_DOTENV") == "1" or not path.is_file():
        return 0
    loaded = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip().strip('"').strip("'")
        if name and name not in os.environ:
            os.environ[name] = value
            loaded += 1
    return loaded


load()
