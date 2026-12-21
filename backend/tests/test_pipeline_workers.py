"""Within one sync, downloads overlap with parsing/embedding (kb_ingest_workers > 1) without
changing the request order, the request rate or the outcome."""

import asyncio

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.ingest.pipeline import sync_case_knowledge_base
from app.models import Document
from tests.fakes import APPS, LISTING, fast_parse, filings_payload, make_pdf, make_zip

NOTICE = "2026-300"
ZIPS = [f"{APPS}/TransferToWeb/2026/{NOTICE}_part{i}.zip" for i in range(1, 4)]


def pdf(tag: str) -> bytes:
    return make_pdf([f"The {tag} paragraph {i} explains the proposed tariff in detail." for i in range(1, 4)])


@pytest.fixture
def three_zips(make_case, site):
    """A case with three related-documents ZIPs of two PDFs each."""

    async def build():
        case = await make_case(
            NOTICE, document_links=[{"url": u, "text": f"Part {i}"} for i, u in enumerate(ZIPS, 1)]
        )
        site.add_json(f"{LISTING}?f={NOTICE}&g=num", filings_payload([]))
        for i, u in enumerate(ZIPS, 1):
            site.add_zip(u, make_zip({f"DM#{i}1 - a{i}.pdf": pdf(f"a{i}"), f"DM#{i}2 - b{i}.pdf": pdf(f"b{i}")}))
        return case

    return build


def slow_parse(site, seen: list[tuple[int, int]]):
    """fast_parse that takes a moment and records how many ZIPs were downloaded before and after."""

    async def parse(path, kind):
        before = len(site.requests("GET", "TransferToWeb"))
        await asyncio.sleep(0.15)
        seen.append((before, len(site.requests("GET", "TransferToWeb"))))
        return await fast_parse(path, kind)

    return parse


def polite(deps, interval: float = 0.1):
    """Make the fake client really wait between requests, like the real 1 request / 5 s."""
    deps.client._sleep = asyncio.sleep
    deps.client.min_interval_s = interval
    return deps


async def statuses(kb_db, case_id) -> dict[str, str]:
    async with kb_db.maker() as s:
        rows = await s.scalars(select(Document).where(Document.case_id == case_id))
        return {d.title: d.status.value for d in rows}


async def test_downloads_continue_while_documents_are_parsed(kb_db, make_deps, three_zips, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_ingest_workers", 2)
    case = await three_zips()
    seen: list[tuple[int, int]] = []
    res = await sync_case_knowledge_base(case.id, deps=polite(make_deps(parse=slow_parse(site, seen))))
    assert res["newly_embedded"] == 6 and res["elapsed_s"] >= 0
    assert any(after > before for before, after in seen)  # a ZIP arrived during a parse
    gets = site.requests("GET", "TransferToWeb")
    assert gets == ZIPS  # same order, each downloaded once


async def test_one_worker_is_the_sequential_loop(kb_db, make_deps, three_zips, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_ingest_workers", 1)
    case = await three_zips()
    seen: list[tuple[int, int]] = []
    res = await sync_case_knowledge_base(case.id, deps=polite(make_deps(parse=slow_parse(site, seen))))
    assert res["newly_embedded"] == 6
    assert all(after == before for before, after in seen)  # nothing downloads during a parse


@pytest.mark.parametrize("workers", [1, 3])
async def test_outcome_does_not_depend_on_the_worker_count(kb_db, make_deps, three_zips, monkeypatch, workers):
    monkeypatch.setattr(get_settings(), "kb_ingest_workers", workers)
    case = await three_zips()
    res = await sync_case_knowledge_base(case.id, deps=make_deps(parse=fast_parse))
    got = await statuses(kb_db, case.id)
    assert res["newly_embedded"] == 6 and res["counts"]["pending"] == 0
    assert sorted(got.values()) == ["embedded"] * 9  # 3 archives + 6 members


async def test_a_cancelled_sync_leaves_no_tasks_behind(kb_db, make_deps, three_zips, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_ingest_workers", 2)
    case = await three_zips()
    started = asyncio.Event()

    async def hanging_parse(path, kind):
        started.set()
        await asyncio.Event().wait()  # never finishes

    before = set(asyncio.all_tasks())
    sync = asyncio.create_task(sync_case_knowledge_base(case.id, deps=make_deps(parse=hanging_parse)))
    await asyncio.wait_for(started.wait(), 5)
    sync.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sync
    await asyncio.sleep(0)
    leftover = {t for t in asyncio.all_tasks() - before if t is not asyncio.current_task() and not t.done()}
    assert leftover == set()
