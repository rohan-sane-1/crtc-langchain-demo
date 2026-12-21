"""Serve the stored original of an ingested document (the target of a citation's Download button)."""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi import status as http_status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.db import get_session
from app.ingest.store import OriginalsStore
from app.models import Document, User

router = APIRouter(prefix="/documents", tags=["documents"])

_EXT = {
    "pdf": ".pdf",
    "docx": ".docx",
    "html": ".html",
    "rtf": ".rtf",
    "zip": ".zip",
    "txt": ".txt",
    "csv": ".csv",
    "xlsx": ".xlsx",
    "pptx": ".pptx",
}
_UNSAFE = re.compile(r"[^\w.\- ()]+", re.UNICODE)


def download_name(title: str | None, detected_type: str | None) -> str:
    """A safe filename from the document title. Never contains path separators or controls."""
    ext = _EXT.get(detected_type or "", "")
    stem = _UNSAFE.sub("_", (title or "").strip()).strip("._ ")[:120] or "document"
    if ext and stem.lower().endswith(ext):
        stem = stem[: -len(ext)]
    return stem + ext


def get_store() -> OriginalsStore:
    return OriginalsStore()


@router.get("/{document_id}/download")
async def download_document(
    document_id: uuid.UUID,
    _user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
    store: OriginalsStore = Depends(get_store),
) -> FileResponse:
    doc = await session.get(Document, document_id)
    if doc is None or not doc.sha256 or not store.has(doc.sha256):
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Document file not available")
    # Always an attachment (never inline): a stored HTML original must not render on the API origin.
    return FileResponse(
        store.path_for(doc.sha256),
        media_type=doc.mime or "application/octet-stream",
        filename=download_name(doc.title, doc.detected_type),
        headers={"X-Content-Type-Options": "nosniff"},
    )
