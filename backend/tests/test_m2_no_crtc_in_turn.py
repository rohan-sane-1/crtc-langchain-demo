# ruff: noqa: F401, F811  (pytest fixtures imported from other test modules)
"""M2 (decision 005): a chat turn makes no CRTC request and never blocks on a sync; the shared
record-listing cache; the per-turn coverage line."""

import asyncio
import time
import uuid
from types import SimpleNamespace

import pytest

from app.agent.context import CaseContext, coverage_line
from app.agent.tools import kb_sync
from app.config import get_settings
from app.crtc import record_cache
from app.crtc.client import CrtcClient
from app.crtc.records import RecordListingError
from app.ingest import runner
from app.ingest.check import check_case_missing_documents
from app.ingest.pipeline import sync_case_knowledge_base
from app.main import app
from tests.fakes import fast_parse, filing_row, filings_payload
from tests.test_messages_api import FakeAgent, env, parse_sse, post
from tests.test_pipeline import scenario

APPS = "https://applications.crtc.gc.ca"
LIST = f"{APPS}/portail-portal/eng/listes-lists/21/data?f=2026-259&g=num"
LIST_PATH = "/listes-lists/21/data"


def case():
    return SimpleNamespace(notice_number="2026-259", source_url=None, document_links=[])


def one_filing():
    return filings_payload([filing_row(docs=[(5, "A.PDF", "1 KB")])])


# --------------------------------------------------------------------- a question turn is DB-only


async def test_question_turn_makes_no_crtc_request_and_carries_the_coverage_line(env, monkeypatch):
    sent: list[str] = []

    async def counting_request(self, *a, **kw):
        sent.append("request")
        raise AssertionError("a chat turn must not touch the CRTC")

    monkeypatch.setattr(CrtcClient, "_request", counting_request)
    agent = FakeAgent(["Rates should fall [c1]."])
    app.state.agent = agent
    events = parse_sse((await post(env, {"content": "what is this about?"})).text)
    assert events[-1][0] == "final"
    assert sent == []
    # The model sees the coverage line first, then the user's question.
    assert agent.calls[0].startswith("<kb_coverage>Coverage now:")
    assert agent.calls[0].endswith("what is this about?")


# --------------------------------------------------------------------- refresh does not wait


def _ctx():
    return CaseContext(user_id=None, chat_id=None, case_id=uuid.uuid4(), notice_number="n")


async def test_refresh_returns_immediately_while_the_sync_keeps_running(monkeypatch):
    started = []
    monkeypatch.setattr(runner, "start_background_sync", lambda cid, *a, **k: started.append(cid) or True)
    ctx = _ctx()
    t0 = time.monotonic()
    out = await kb_sync.refresh_knowledge_base.coroutine(SimpleNamespace(context=ctx))
    assert time.monotonic() - t0 < 1.0
    assert started == [ctx.case_id]
    assert '"status": "started"' in out


async def test_refresh_reports_in_progress_when_a_sync_is_already_running(monkeypatch):
    monkeypatch.setattr(runner, "start_background_sync", lambda *a, **k: False)
    out = await kb_sync.refresh_knowledge_base.coroutine(SimpleNamespace(context=_ctx()))
    assert '"status": "in_progress"' in out


# --------------------------------------------------------------------- shared listing cache


async def test_cache_serves_second_caller_and_expires_after_ttl(make_client, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "crtc_record_cache_ttl_s", 300.0)
    clock = {"t": 1000.0}
    monkeypatch.setattr(record_cache, "_now", lambda: clock["t"])
    site.add_json(LIST, one_filing())
    client = make_client(site)

    def n():
        return len(site.requests("GET", LIST_PATH))

    a = await record_cache.cached_listing(case(), client, sign_archives=False)
    clock["t"] += 299
    b = await record_cache.cached_listing(case(), client, sign_archives=False)
    assert n() == 1 and len(a.documents) == len(b.documents) == 1
    clock["t"] += 2  # 301 s after the fetch
    await record_cache.cached_listing(case(), client, sign_archives=False)
    assert n() == 2
    await record_cache.cached_listing(case(), client, sign_archives=False, force=True)
    assert n() == 3  # force bypasses a fresh entry


async def test_concurrent_callers_share_one_in_flight_request(make_client, site):
    site.add_json(LIST, one_filing())
    client = make_client(site)
    results = await asyncio.gather(
        *[record_cache.cached_listing(case(), client, sign_archives=False) for _ in range(5)]
    )
    assert len(site.requests("GET", LIST_PATH)) == 1  # even with the TTL at 0
    assert all(len(r.documents) == 1 for r in results)


async def test_a_failed_listing_is_not_cached(make_client, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "crtc_record_cache_ttl_s", 300.0)
    site.add(LIST, b"boom", status=500)
    client = make_client(site, max_retries=0)
    with pytest.raises(RecordListingError):
        await record_cache.cached_listing(case(), client, sign_archives=False)
    site.add_json(LIST, one_filing())
    assert len((await record_cache.cached_listing(case(), client, sign_archives=False)).documents) == 1


async def test_check_and_sync_running_together_make_one_list_request(
    kb_db, make_deps, scenario, site, monkeypatch
):
    monkeypatch.setattr(get_settings(), "crtc_record_cache_ttl_s", 300.0)
    case_row = await scenario()
    deps = make_deps(parse=fast_parse)
    await asyncio.gather(
        check_case_missing_documents(case_row.id, deps),
        sync_case_knowledge_base(case_row.id, deps=deps),
    )
    assert len(site.requests("GET", LIST_PATH)) == 1
    # A later check inside the TTL costs no CRTC request at all.
    before = len(site.log)
    await check_case_missing_documents(case_row.id, deps)
    assert len(site.log) == before


# --------------------------------------------------------------------- coverage line


def cov(total, embedded=0, blocked=0, failed=0, skipped=0, pending=0, chunks=0, complete=False, state="partial"):
    return {
        "record_state": state,
        "total_docs_on_record": total,
        "embedded": embedded,
        "chunks": chunks,
        "complete": complete,
        "incomplete_count": 0,
        "counts": {"embedded": embedded, "blocked": blocked, "failed": failed, "skipped": skipped, "pending": pending},
    }


NONE_ON_RECORD = "no documents on the public record"


def test_line_says_no_documents_only_when_the_checked_record_is_empty():
    assert NONE_ON_RECORD in coverage_line(cov(0, state="empty"))
    never_checked = coverage_line(cov(0, state="not_synced"))
    assert "do NOT say" in never_checked and NONE_ON_RECORD not in never_checked


def test_line_when_everything_is_blocked_says_so_and_points_to_the_documents_panel():
    line = coverage_line(cov(1725, blocked=1700, pending=25, chunks=0))
    assert "1,725 documents on record, 0 searchable" in line and "1,700 on the CRTC site only" in line
    assert "On the CRTC site" in line and "Documents panel" in line
    assert NONE_ON_RECORD not in line


def test_line_embedded_rows_without_chunks_do_not_count_as_searchable():
    assert "0 searchable" in coverage_line(cov(10, embedded=10, chunks=0))


def test_line_partial_and_syncing():
    line = coverage_line(cov(100, embedded=90, blocked=10, chunks=500), {"running": True, "done": 3, "total": 20})
    assert "100 documents on record, 90 searchable (10 on the CRTC site only" in line
    assert "Coverage note" in line and "A sync is running (3/20 done)" in line
    assert NONE_ON_RECORD not in line


def test_line_complete():
    line = coverage_line(cov(5, embedded=5, chunks=30, complete=True, state="complete"))
    assert "5 documents on record, 5 searchable." in line and "complete" in line and "Coverage note" not in line
