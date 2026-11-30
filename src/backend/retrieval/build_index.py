"""
Command-line tool: build or inspect the vector indexes.

Run from the backend folder (the one that contains main.py):

    python -m retrieval.build_index             build/rebuild all indexes
    python -m retrieval.build_index --status    show whether indexes are up to date

The first build downloads the embedding model (about 90 MB) once.
It prints only scope names and counts, never document text.
"""

import argparse
import sys

from retrieval import builder, config
from retrieval.embedder import SentenceTransformerEmbedder
from retrieval.errors import RetrievalError


def _print_status() -> int:
    statuses = builder.index_status()
    print(f"Index folder: {config.get_index_dir()}")
    print(f"{'scope':<28}{'state':<10}{'chunks in SQLite':>18}{'vectors indexed':>17}")
    for item in statuses:
        print(f"{item.scope:<28}{item.state:<10}{item.sqlite_chunks:>18}{item.indexed_vectors:>17}")
    needs_rebuild = [s.scope for s in statuses if s.state in {"missing", "stale", "orphaned", "damaged"}]
    if needs_rebuild:
        print("\nRebuild needed for: " + ", ".join(needs_rebuild))
        print("Run: python -m retrieval.build_index")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or inspect the semantic search indexes.")
    parser.add_argument("--status", action="store_true", help="only show index status")
    parser.add_argument("--model", default=None, help=f"embedding model (default {config.DEFAULT_MODEL_NAME})")
    args = parser.parse_args(argv)

    try:
        if args.status:
            return _print_status()

        embedder = SentenceTransformerEmbedder(args.model)
        print(f"Building indexes with {embedder.model_name} ...")
        report = builder.build_indexes(embedder)
    except RetrievalError as error:
        print(f"Error [{error.code}]: {error.message}", file=sys.stderr)
        return 1

    if not report.built:
        print("No documents found, so no indexes were built.")
    for scope, count in report.built.items():
        print(f"  built {scope}: {count} vector(s), dimension {report.dimension}")
    for scope in report.removed:
        print(f"  removed empty index: {scope}")
    print(f"Indexes saved in {config.get_index_dir()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
