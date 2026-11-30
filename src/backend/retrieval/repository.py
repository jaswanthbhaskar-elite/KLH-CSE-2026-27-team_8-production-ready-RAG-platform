"""
Read-only access to document and chunk rows in SQLite.

SQLite is the single source of truth. The vector index only stores IDs, so
after a search every result is looked up here. A vector whose chunk or
document was deleted simply finds no row, and its text is never returned.
All SQL is parameterized.
"""

import sqlite3
from dataclasses import dataclass
from typing import Iterable

import database
from retrieval.errors import RetrievalError

_STATUS_READY = "ready"
_LOOKUP_BATCH = 500  # stays well below SQLite's limit on bound parameters


@dataclass(frozen=True)
class ChunkRecord:
    """One chunk together with the metadata of the document it came from."""

    chunk_id: str
    document_id: str
    chunk_index: int
    text: str
    page_number: int | None
    filename: str
    knowledge_scope: str


def _row_to_record(row: sqlite3.Row) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=row["chunk_id"],
        document_id=row["document_id"],
        chunk_index=row["chunk_index"],
        text=row["text"],
        page_number=row["page_number"],
        filename=row["filename"],
        knowledge_scope=row["knowledge_scope"],
    )


_SELECT = """
    SELECT c.chunk_id, c.document_id, c.chunk_index, c.text, c.page_number,
           d.filename, d.knowledge_scope
    FROM chunks AS c
    JOIN documents AS d ON d.document_id = c.document_id
    WHERE d.status = ?
"""


def chunks_grouped_by_scope() -> dict[str, list[ChunkRecord]]:
    """All chunks of ready documents, grouped by knowledge scope, in reading order."""
    try:
        with database.get_connection() as connection:
            rows = connection.execute(
                _SELECT + " ORDER BY d.knowledge_scope, c.document_id, c.chunk_index",
                (_STATUS_READY,),
            ).fetchall()
    except sqlite3.Error:
        raise RetrievalError("storage_error", "The document database could not be read.") from None

    grouped: dict[str, list[ChunkRecord]] = {}
    for row in rows:
        record = _row_to_record(row)
        grouped.setdefault(record.knowledge_scope, []).append(record)
    return grouped


def fetch_chunks(chunk_ids: Iterable[str]) -> dict[str, ChunkRecord]:
    """Look up chunks by ID. IDs that do not exist are simply absent from the result."""
    unique_ids = list(dict.fromkeys(chunk_ids))
    found: dict[str, ChunkRecord] = {}
    try:
        with database.get_connection() as connection:
            for start in range(0, len(unique_ids), _LOOKUP_BATCH):
                batch = unique_ids[start:start + _LOOKUP_BATCH]
                placeholders = ",".join("?" * len(batch))  # only "?" marks are formatted in
                rows = connection.execute(
                    _SELECT + f" AND c.chunk_id IN ({placeholders})",
                    (_STATUS_READY, *batch),
                ).fetchall()
                for row in rows:
                    record = _row_to_record(row)
                    found[record.chunk_id] = record
    except sqlite3.Error:
        raise RetrievalError("storage_error", "The document database could not be read.") from None
    return found


def chunk_ids_by_scope() -> dict[str, set[str]]:
    """Chunk IDs per scope (ready documents only). Used to detect a stale index."""
    try:
        with database.get_connection() as connection:
            rows = connection.execute(
                "SELECT c.chunk_id AS chunk_id, d.knowledge_scope AS scope "
                "FROM chunks AS c JOIN documents AS d ON d.document_id = c.document_id "
                "WHERE d.status = ?",
                (_STATUS_READY,),
            ).fetchall()
    except sqlite3.Error:
        raise RetrievalError("storage_error", "The document database could not be read.") from None

    grouped: dict[str, set[str]] = {}
    for row in rows:
        grouped.setdefault(row["scope"], set()).add(row["chunk_id"])
    return grouped
