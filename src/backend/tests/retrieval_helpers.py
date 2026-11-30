"""Helpers that put documents straight into the temporary test database."""

from datetime import datetime, timezone
from uuid import uuid4

import database
from ingestion.chunking import chunk_pages
from ingestion.extraction import PageText


def seed_document(scope: str, filename: str = "doc.txt", text: str | None = None,
                  pages: list[str] | None = None, chunk_size: int = 500, overlap: int = 50,
                  status: str = "ready", document_id: str | None = None):
    """
    Store a document and its chunks, the same way an upload would.

    Give `text` for a TXT document or `pages` for a PDF-like document.
    Returns (document_id, chunks).
    """
    document_id = document_id or str(uuid4())
    if pages is not None:
        page_objects = [PageText(number, body) for number, body in enumerate(pages, start=1)]
        file_type, page_count = "pdf", len(pages)
    else:
        page_objects = [PageText(None, text or "")]
        file_type, page_count = "txt", None

    chunks = chunk_pages(document_id, page_objects, chunk_size=chunk_size, overlap=overlap)
    joined = " ".join(page.text for page in page_objects)
    database.insert_document(
        {
            "document_id": document_id,
            "filename": filename,
            "original_filename": filename,
            "file_type": file_type,
            "knowledge_scope": scope,
            "uploaded_by": "admin001",
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            "page_count": page_count,
            "chunk_count": len(chunks),
            "word_count": len(joined.split()),
            "file_size_bytes": len(joined.encode()),
            "content_sha256": "0" * 64,
            "status": status,
        },
        chunks,
    )
    return document_id, chunks
