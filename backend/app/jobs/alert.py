"""Counts-only alert for scheduled jobs that exit non-zero.

The payload never carries titles, URLs, reasons, notice numbers or document text: only the job
name, scope, exit code, and integer counts (``integrity_problems`` is a COUNT, not a list). The
webhook URL is a secret: it is never logged. Failure to alert is logged and swallowed.
"""

import asyncio
import logging
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

_FIELDS = ("job", "scope", "exit_code", "cases", "errors", "integrity_problems")


def build_payload(
    job: str, scope: str | None, exit_code: int, *, cases: int = 0, errors: int = 0,
    integrity_problems: int = 0,
) -> dict:
    return {
        "job": job,
        "scope": scope,
        "exit_code": int(exit_code),
        "cases": int(cases),
        "errors": int(errors),
        "integrity_problems": int(integrity_problems),
        "at": datetime.now(UTC).isoformat(),
    }


async def send_alert(
    payload: dict, *, transport: httpx.AsyncBaseTransport | None = None, url: str | None = None
) -> bool:
    """POST the payload to ALERT_WEBHOOK_URL (https only). Returns True if delivered."""
    url = get_settings().alert_webhook_url.strip() if url is None else url
    if not url:
        return False
    if urlsplit(url).scheme != "https":
        log.warning("alert not sent: the webhook URL is not https")
        return False
    body = {k: payload.get(k) for k in (*_FIELDS, "at")}  # whitelist: nothing else can leak
    for attempt in (1, 2):
        try:
            async with httpx.AsyncClient(
                timeout=10.0, transport=transport, follow_redirects=False
            ) as client:
                resp = await client.post(url, json=body)
            if resp.status_code < 300:
                return True
            log.warning("alert webhook answered HTTP %s (attempt %d)", resp.status_code, attempt)
        except httpx.HTTPError as e:
            log.warning("alert webhook failed (%s, attempt %d)", type(e).__name__, attempt)
        if attempt == 1:
            await asyncio.sleep(1.0)
    return False
