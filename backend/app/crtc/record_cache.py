"""One shared, short-lived fetch of a case's public-record listing.

``check_kb_status`` (agent tool), ``GET /cases/{id}/kb-check`` and the sync pipeline all need the
CRTC filings list. Without this they each send their own request, and each waits in the client's
5 s politeness queue behind the others. Here a case's list is fetched at most once per
``crtc_record_cache_ttl_s`` and concurrent callers share the one in-flight request (single-flight).

Every fetch still goes through ``app/crtc/client.py`` (robots, SSRF, the minimum interval); this
module only decides *whether* to ask. Archive signatures (HEAD requests) are never cached: they
are the change detector, so a sync that needs them always takes them fresh.
"""

import asyncio
import hashlib
import json
import time
from typing import Any

from app.config import get_settings
from app.crtc import records
from app.crtc.client import CrtcClient
from app.crtc.records import RecordListing

_cache: dict[str, tuple[float, RecordListing]] = {}  # key -> (monotonic fetched_at, unsigned listing)
_inflight: dict[str, asyncio.Future[RecordListing]] = {}


def _now() -> float:
    return time.monotonic()


def clear() -> None:
    _cache.clear()
    _inflight.clear()


def _key(case: Any) -> str:
    raw = json.dumps(
        [case.notice_number, case.source_url, case.document_links], sort_keys=True, default=str
    )
    return hashlib.sha256(raw.encode()).hexdigest()


async def _fetch(key: str, case: Any, client: CrtcClient) -> RecordListing:
    listing = await records.list_record_documents(case, client, sign_archives=False)
    if listing.listing_ok and get_settings().crtc_record_cache_ttl_s > 0:
        _cache[key] = (_now(), listing)  # a partial listing is never cached: retry next time
    return listing


async def cached_listing(
    case: Any, client: CrtcClient, *, sign_archives: bool = True, force: bool = False
) -> RecordListing:
    """The case's record listing. `force` skips a cached copy (but still joins a request that is
    already in flight, which is as fresh as one we would start now). Raises
    ``records.RecordListingError`` like ``list_record_documents``."""
    key = _key(case)
    listing: RecordListing | None = None
    hit = _cache.get(key)
    ttl = get_settings().crtc_record_cache_ttl_s
    if hit is not None and not force and _now() - hit[0] < ttl:
        listing = hit[1]
    if listing is None:
        fut = _inflight.get(key)
        if fut is None:
            fut = asyncio.ensure_future(_fetch(key, case, client))
            _inflight[key] = fut
            fut.add_done_callback(lambda f, k=key: _done(k, f))
        # shield: one caller being cancelled (a closed chat) must not cancel the shared request
        listing = await asyncio.shield(fut)
    if sign_archives:
        return await records.sign_listing(listing, client)
    return listing


def _done(key: str, fut: asyncio.Future) -> None:
    if _inflight.get(key) is fut:
        del _inflight[key]
    if not fut.cancelled():
        fut.exception()  # mark retrieved so an error nobody awaits is not logged as unhandled
