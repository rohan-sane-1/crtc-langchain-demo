"""Scheduled knowledge-base refresh ("cron"): keep the cases people care about current.

Scopes: ``chatted`` (cases some chat references), ``active`` (chatted plus every case the CRTC
lists as open), ``all``. Sequential on purpose: the CRTC client already limits itself to one
request every few seconds, and a 6-hourly job has no reason to hurry.

Only one refresh runs at a time, across processes (Postgres advisory lock): the in-app scheduler
and the Windows Task Scheduler entry share it. A second caller gets ``already_running`` (the
overlap is expected, not an alert). The summary's ``errors`` and ``listing_failures`` decide the
exit code (see :func:`exit_code`).
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from langsmith import traceable
from sqlalchemy import case, func, or_, select

from app.config import get_settings
from app.ingest.pipeline import (
    Deps,
    RefreshLock,
    default_deps,
    sync_case_knowledge_base,
)
from app.models import Case, Chat, Document, DocumentStatus

log = logging.getLogger(__name__)

SCOPES = ("chatted", "active", "all")


async def _case_ids(
    scope: str, deps: Deps, now: datetime | None = None, *, only_blocked: bool = False
) -> list[uuid.UUID]:
    """Cases to refresh, open ones first. A closed case nobody has a chat on is skipped while its
    last sync is newer than ``refresh_closed_recheck_s``: its record rarely changes.

    ``only_blocked``: just the cases that still have blocked documents, whatever their last sync
    (a catch-up if access rules ever change; not needed in normal operation)."""
    q = select(Case.id).where(Case.has_documents)
    chatted = Case.id.in_(select(Chat.case_id).where(Chat.case_id.is_not(None)))
    is_open = func.lower(func.trim(Case.status)) == "open"  # same as crtc/cases.py::_normalize_status
    if scope == "chatted":
        q = q.where(chatted)
    elif scope == "active":
        q = q.where(or_(chatted, is_open))
    elif scope != "all":
        raise ValueError(f"unknown scope {scope!r} (use one of {', '.join(SCOPES)})")
    if only_blocked:
        q = q.where(
            Case.id.in_(select(Document.case_id).where(Document.status == DocumentStatus.blocked))
        )
    else:
        now = now or datetime.now(UTC)
        recent = now - timedelta(seconds=get_settings().refresh_closed_recheck_s)
        q = q.where(
            or_(chatted, is_open, Case.last_synced_at.is_(None), Case.last_synced_at < recent)
        )
    async with deps.session_factory() as s:
        return list(await s.scalars(q.order_by(case((is_open, 0), else_=1), Case.notice_number)))


def exit_code(summary: dict[str, Any]) -> int:
    """0 = clean (or another run holds the lock); 1 = a case errored or could not be listed."""
    if summary.get("status") == "already_running":
        return 0
    return 1 if summary.get("errors", 0) > 0 or summary.get("listing_failures", 0) > 0 else 0


@traceable(name="scheduled_kb_refresh", run_type="chain")
async def refresh_all_cases(
    scope: str | None = None, deps: Deps | None = None, *, only_blocked: bool = False
) -> dict[str, Any]:
    scope = scope or get_settings().refresh_case_scope
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r} (use one of {', '.join(SCOPES)})")
    deps = deps or default_deps()
    lock = RefreshLock(deps.engine)
    if not await lock.acquire(0):
        log.info("scheduled refresh skipped: another refresh is running")
        return {"status": "already_running", "scope": scope}
    try:
        return await _refresh_locked(scope, deps, only_blocked)
    finally:
        await lock.release()


async def _refresh_locked(scope: str, deps: Deps, only_blocked: bool = False) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "status": "done", "scope": scope, "cases": 0, "up_to_date": 0, "refreshed": 0,
        "busy": 0, "errors": 0, "listing_failures": 0, "details": [],
    }
    for case_id in await _case_ids(scope, deps, only_blocked=only_blocked):
        summary["cases"] += 1
        try:
            # The sync is its own difference check: one listing request, a HEAD per ZIP (a ZIP
            # republished with more files has a new size/date/etag), then downloads only for what
            # is new, changed or due a retry. An unchanged record costs no downloads. (A separate
            # read-only check first would skip the HEADs and miss grown ZIPs.)
            res = await sync_case_knowledge_base(case_id, deps=deps, force=False)
            status = res.get("status")
            if status == "listing_failed":
                summary["listing_failures"] += 1
            elif status == "in_progress":
                summary["busy"] += 1  # someone else is syncing this case right now
            elif status == "synced":
                summary["refreshed"] += 1
                summary["details"].append(
                    {"case_id": str(case_id), "newly_embedded": res.get("newly_embedded"),
                     "status": status}
                )
            else:
                summary["up_to_date"] += 1
        except Exception as e:
            summary["errors"] += 1
            log.exception("refresh of one case failed (%s)", type(e).__name__)
    log.info(
        "scheduled refresh: %d cases, %d up to date, %d refreshed, %d errors, %d listing failures",
        summary["cases"], summary["up_to_date"], summary["refreshed"], summary["errors"],
        summary["listing_failures"],
    )
    return summary
