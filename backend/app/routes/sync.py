"""Knowledge-base sync endpoints.

POST /cases/{id}/sync        start a sync in the background (login + CSRF origin check + rate limit)
POST /cases/{id}/ensure-fresh  automatic check when a chat opens a case: syncs only if stale/missing
POST /cases/{id}/upload      upload a ZIP/file the user downloaded from the CRTC site by hand
GET  /cases/{id}/sync-status progress of a running sync, the last result and live coverage

CSRF: the app-wide ``check_origin`` dependency (main.py) rejects any non-GET request whose
Origin is not our frontend, in addition to the SameSite=Lax session cookie.
"""

import asyncio
import math
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.config import get_settings
from app.db import get_session
from app.ingest import runner
from app.ingest.check import check_case_missing_documents
from app.ingest.pipeline import Deps, case_is_fresh, default_deps, permitted_by_exceptions
from app.ingest.status import coverage, progress_registry
from app.models import Case, Chat, Document, DocumentStatus, User
from app.ratelimit import SlidingWindowLimiter

router = APIRouter(prefix="/cases", tags=["sync"])

_s = get_settings()
sync_limiter = SlidingWindowLimiter(_s.kb_sync_rate_limit, _s.kb_sync_rate_window_s)
auto_user_limiter = SlidingWindowLimiter(_s.kb_auto_sync_user_limit, _s.kb_auto_sync_window_s)
auto_global_limiter = SlidingWindowLimiter(_s.kb_auto_sync_global_limit, _s.kb_auto_sync_window_s)
_auto_started: dict[uuid.UUID, float] = {}  # case id -> monotonic time of its last auto sync
deps_factory: Callable[[], Deps] = default_deps  # tests replace this with fakes


def background_tasks() -> set[asyncio.Task]:
    return runner.background_tasks()


def rate_limited(user: User = Depends(current_user)) -> User:
    """Per-user limit on starting syncs. 429 with a Retry-After header when exceeded."""
    wait = sync_limiter.hit(str(user.id))
    if wait is not None:
        raise HTTPException(
            http_status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many sync requests; try again shortly",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    return user


async def _case_or_404(session: AsyncSession, case_id: uuid.UUID) -> Case:
    case = await session.get(Case, case_id)
    if case is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Case not found")
    return case


@router.post("/{case_id}/sync", status_code=http_status.HTTP_202_ACCEPTED)
async def start_sync(
    case_id: uuid.UUID,
    response: Response,
    _user: User = Depends(rate_limited),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _case_or_404(session, case_id)
    if not runner.start_background_sync(case_id, lambda: deps_factory()):
        return {"state": progress_registry.get(case_id).phase, "started": False}
    return {"state": "queued", "started": True}


def _auto_user_limited(user: User = Depends(current_user)) -> User:
    """Loose per-user backstop on ensure-fresh (the real throttle is per case, see below)."""
    wait = auto_user_limiter.hit(str(user.id))
    if wait is not None:
        raise HTTPException(
            http_status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests; try again shortly",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    return user


def _ensure_fresh_body(state: str, cov: dict[str, Any], retry_after: int | None = None) -> dict[str, Any]:
    return {
        "state": state,
        "counts": cov["counts"],
        "pending": cov["pending"],
        "failed": len(cov["failed"]),
        "blocked": len(cov["blocked"]),  # these can only be added by uploading the CRTC zip
        "last_synced_at": cov["last_synced_at"],
        "retry_after": retry_after,
    }


@router.post("/{case_id}/ensure-fresh")
async def ensure_fresh(
    case_id: uuid.UUID,
    user: User = Depends(_auto_user_limited),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Idempotent "open this case" hook: start a background sync only if the case is stale or
    missing documents. ``state`` is one of ``fresh`` (nothing to do, no CRTC request),
    ``started``, ``queued``/``running`` (a sync is already in flight), or ``deferred`` (a
    per-case cooldown or the global cap says wait ``retry_after`` seconds).

    The cases are shared public data, so the throttle is per case and global, not per user; a
    user can only trigger it for a case they have a chat on. Unforced: it only processes
    stale or missing documents, never re-downloads an unchanged record."""
    attached = await session.scalar(
        select(Chat.id).where(Chat.user_id == user.id, Chat.case_id == case_id).limit(1)
    )
    case = await session.get(Case, case_id) if attached else None
    if case is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Case not found")
    cov = await coverage(session, case_id)

    if runner.is_running(case_id) or progress_registry.running(case_id):
        phase = progress_registry.get(case_id).phase
        return _ensure_fresh_body("queued" if phase == "queued" else "running", cov)

    rows = list(await session.scalars(select(Document).where(Document.case_id == case_id)))
    if case_is_fresh(case, rows, datetime.now(UTC), permitted_by_exceptions()):
        return _ensure_fresh_body("fresh", cov)

    s = get_settings()
    since = time.monotonic() - _auto_started.get(case_id, -math.inf)
    if since < s.kb_auto_sync_cooldown_s:
        return _ensure_fresh_body("deferred", cov, math.ceil(s.kb_auto_sync_cooldown_s - since))
    wait = auto_global_limiter.peek("global")  # spent only once a sync really starts
    if wait is not None:
        return _ensure_fresh_body("deferred", cov, max(1, math.ceil(wait)))

    if not runner.start_background_sync(case_id, lambda: deps_factory(), force=False):
        return _ensure_fresh_body("running", cov)
    auto_global_limiter.hit("global")
    _auto_started[case_id] = time.monotonic()
    return _ensure_fresh_body("started", cov)


@router.post("/{case_id}/upload", status_code=http_status.HTTP_202_ACCEPTED)
async def upload_documents(
    case_id: uuid.UUID,
    file: UploadFile = File(...),
    document_id: uuid.UUID | None = Form(None),
    _user: User = Depends(rate_limited),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The user downloaded the proceeding's ZIP (or a single file) from the CRTC site in their
    own browser and uploads it here. Streamed to a temp file under the size cap, then ingested
    in the background; progress and the per-file result come from GET /sync-status.

    ``document_id``: the missing document this one file is (the user chose it), so the file fills
    that row instead of being matched by name."""
    await _case_or_404(session, case_id)
    if document_id is not None:
        doc = await session.get(Document, document_id)
        if (
            doc is None
            or doc.case_id != case_id
            or doc.kind == "archive"
            or doc.status not in (DocumentStatus.blocked, DocumentStatus.failed, DocumentStatus.pending)
        ):
            raise HTTPException(http_status.HTTP_400_BAD_REQUEST, "That document is not missing from this case")
    if progress_registry.running(case_id) or runner.is_running(case_id):
        raise HTTPException(http_status.HTTP_409_CONFLICT, "A sync or upload is already running for this case")
    limit = get_settings().kb_max_upload_bytes
    name = (file.filename or "upload").replace("\\", "/").rsplit("/", 1)[-1][:200] or "upload"
    fd = tempfile.NamedTemporaryFile(prefix="crtc-upload-", delete=False)
    path = Path(fd.name)
    try:
        size = 0
        with fd:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(
                        http_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        f"The file is larger than the {limit // (1024 * 1024)} MB upload limit",
                    )
                fd.write(chunk)
        if size == 0:
            raise HTTPException(http_status.HTTP_400_BAD_REQUEST, "The file is empty")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if not runner.start_background_upload(case_id, name, path, lambda: deps_factory(), document_id):
        path.unlink(missing_ok=True)
        raise HTTPException(http_status.HTTP_409_CONFLICT, "A sync or upload is already running for this case")
    return {"state": "queued", "started": True}


@router.get("/{case_id}/sync-status")
async def sync_status(
    case_id: uuid.UUID,
    _user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _case_or_404(session, case_id)
    progress = progress_registry.peek(case_id)
    return {
        "state": progress.phase if progress else "idle",
        "progress": progress.as_dict() if progress else None,
        "last_result": progress.result if progress else None,
        "coverage": await coverage(session, case_id),
    }


@router.get("/{case_id}/kb-check")
async def kb_check(
    case_id: uuid.UUID,
    _user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Read-only: one listing request to the CRTC, compared with what is in the knowledge base."""
    await _case_or_404(session, case_id)
    return await check_case_missing_documents(case_id, deps_factory())
