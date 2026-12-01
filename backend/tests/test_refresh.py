"""Scheduled refresh: scope, exit codes, the job lock, and the counts-only alert."""

import json
from itertools import pairwise

import httpx
import pytest
from sqlalchemy import select, update

from app import cli
from app.config import get_settings
from app.ingest import pipeline
from app.ingest.pipeline import RefreshLock
from app.jobs import alert, refresh
from app.models import Case, Chat, Document, User
from tests.fakes import APPS, LISTING, fast_parse, filings_payload, make_pdf, make_zip

LINKS = [{"url": "https://crtc.gc.ca/x", "text": "x"}]


@pytest.fixture
def make_cases(kb_db):
    """notice -> (status, chatted)"""

    async def build(spec: dict[str, tuple[str, bool]], *, links=LINKS):
        async with kb_db.maker() as s, s.begin():
            user = User(google_sub="sub", email="me@example.com")
            s.add(user)
            await s.flush()
            for notice, (status, chatted) in spec.items():
                c = Case(
                    notice_number=notice, title=f"Case {notice}", status=status,
                    document_links=links,
                    record_fingerprint="fp" + pipeline.revision_suffix(),  # current rules: not stale
                )
                s.add(c)
                await s.flush()
                if chatted:
                    s.add(Chat(user_id=user.id, case_id=c.id))

    return build


async def notices(kb_db, ids):
    async with kb_db.maker() as s:
        return sorted([(await s.get(Case, i)).notice_number for i in ids])


async def test_active_scope_is_chatted_plus_open(kb_db, make_deps, make_cases):
    await make_cases({
        "open": ("open", False),
        "OPEN-padded": (" Open ", False),  # same normalisation as crtc/cases.py
        "closed-chatted": ("closed", True),
        "closed": ("closed", False),
        "other": ("other", False),
    })
    deps = make_deps()
    assert await notices(kb_db, await refresh._case_ids("active", deps)) == [
        "OPEN-padded", "closed-chatted", "open",
    ]
    assert await notices(kb_db, await refresh._case_ids("chatted", deps)) == ["closed-chatted"]
    assert len(await refresh._case_ids("all", deps)) == 5
    with pytest.raises(ValueError):
        await refresh._case_ids("everything", deps)


async def test_active_scope_ignores_cases_without_documents(kb_db, make_deps, make_cases):
    await make_cases({"open-empty": ("open", True)}, links=[])
    assert await refresh._case_ids("active", make_deps()) == []


async def test_closed_unchatted_cases_are_rechecked_weekly_and_open_cases_come_first(
    kb_db, make_deps, make_cases
):
    from datetime import UTC, datetime, timedelta

    await make_cases({
        "a-closed-recent": ("closed", False),
        "b-closed-old": ("closed", False),
        "c-closed-never": ("closed", False),
        "d-closed-chatted-recent": ("closed", True),
        "z-open-recent": ("open", False),
    })
    now = datetime(2026, 12, 1, tzinfo=UTC)
    synced = {
        "a-closed-recent": now - timedelta(days=1),
        "b-closed-old": now - timedelta(days=8),
        "c-closed-never": None,
        "d-closed-chatted-recent": now - timedelta(hours=1),
        "z-open-recent": now - timedelta(hours=1),
    }
    async with kb_db.maker() as s, s.begin():
        for notice, at in synced.items():
            await s.execute(update(Case).where(Case.notice_number == notice).values(last_synced_at=at))
    deps = make_deps()

    async def ordered(scope):
        ids = await refresh._case_ids(scope, deps, now=now)
        async with kb_db.maker() as s:
            return [(await s.get(Case, i)).notice_number for i in ids]

    assert await ordered("all") == [
        "z-open-recent", "b-closed-old", "c-closed-never", "d-closed-chatted-recent",
    ]
    assert await ordered("active") == ["z-open-recent", "d-closed-chatted-recent"]
    assert await ordered("chatted") == ["d-closed-chatted-recent"]


def fake_sync(status="up_to_date", **kw):
    async def sync(case_id, **_):
        return {"status": status, **kw}

    return sync


async def test_refresh_all_exits_nonzero_on_errors_and_listing_failures(
    kb_db, make_deps, make_cases, monkeypatch
):
    await make_cases({"2026-1": ("open", False)})
    deps = make_deps()

    monkeypatch.setattr(refresh, "sync_case_knowledge_base", fake_sync("synced", newly_embedded=1))
    clean = await refresh.refresh_all_cases("active", deps)
    assert (clean["cases"], clean["refreshed"], clean["errors"], clean["listing_failures"]) == (1, 1, 0, 0)
    assert clean["details"][0]["newly_embedded"] == 1
    assert refresh.exit_code(clean) == 0

    monkeypatch.setattr(refresh, "sync_case_knowledge_base", fake_sync("up_to_date"))
    quiet = await refresh.refresh_all_cases("active", deps)
    assert (quiet["up_to_date"], quiet["refreshed"]) == (1, 0) and refresh.exit_code(quiet) == 0

    async def boom(case_id, **kw):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(refresh, "sync_case_knowledge_base", boom)
    errored = await refresh.refresh_all_cases("active", deps)
    assert errored["errors"] == 1 and refresh.exit_code(errored) == 1

    monkeypatch.setattr(refresh, "sync_case_knowledge_base", fake_sync("listing_failed"))
    failed = await refresh.refresh_all_cases("active", deps)
    assert failed["listing_failures"] == 1 and failed["errors"] == 0
    assert refresh.exit_code(failed) == 1

    monkeypatch.setattr(refresh, "sync_case_knowledge_base", fake_sync("in_progress"))
    busy = await refresh.refresh_all_cases("active", deps)
    assert busy["busy"] == 1 and refresh.exit_code(busy) == 0


def pdf(tag: str) -> bytes:
    return make_pdf([f"The {tag} submission paragraph {i} discusses the proposed tariff at length." for i in range(1, 4)])


async def test_refresh_picks_up_files_added_to_an_existing_zip(kb_db, make_deps, make_cases, site, monkeypatch):
    """The CRTC republishes a related-documents ZIP under the same URL with more files in it.
    Only a HEAD request shows that (new size/date/etag); the scheduled job must notice."""
    zip_url = f"{APPS}/TransferToWeb/2026/2026-1_Procedural%20requests.zip"
    alpha, beta = pdf("alpha"), pdf("beta")  # built once: identical bytes on republication
    await make_cases({"2026-1": ("open", True)}, links=[{"url": zip_url, "text": "Procedural requests"}])
    async with kb_db.maker() as s, s.begin():  # a never-synced case: no fingerprint yet
        await s.execute(update(Case).values(record_fingerprint=None))
    site.add_json(f"{LISTING}?f=2026-1&g=num", filings_payload([]))
    site.add_zip(zip_url, make_zip({"DM#1 - alpha.pdf": alpha}))
    monkeypatch.setattr(get_settings(), "kb_recheck_min_interval_s", 0.0)  # runs are hours apart
    deps = make_deps(parse=fast_parse)

    first = await refresh.refresh_all_cases("chatted", deps)
    assert first["refreshed"] == 1

    unchanged = await refresh.refresh_all_cases("chatted", deps)
    assert unchanged["up_to_date"] == 1 and unchanged["refreshed"] == 0
    zip_gets = len(site.requests("GET", "TransferToWeb"))

    site.add_zip(
        zip_url,
        make_zip({
            "DM#1 - alpha.pdf": alpha,
            "DM#2 - beta.pdf": beta,
        }),
        last_modified="Wed, 03 Jun 2026 00:00:00 GMT",
    )
    grown = await refresh.refresh_all_cases("chatted", deps)
    assert grown["refreshed"] == 1 and grown["details"][0]["newly_embedded"] == 1
    assert len(site.requests("GET", "TransferToWeb")) == zip_gets + 1
    async with kb_db.maker() as s:
        titles = set(await s.scalars(select(Document.title).where(Document.kind == "archive_member")))
    assert titles == {"DM#1 - alpha", "DM#2 - beta"}


async def test_cli_exit_code_follows_the_summary(kb_db, monkeypatch, capsys):
    sent = []

    async def fake_send(payload, **kw):
        sent.append(payload)
        return True

    async def fake_refresh(scope, **kw):
        return {"status": "done", "scope": scope, "cases": 3, "errors": 1, "listing_failures": 1}

    monkeypatch.setattr(alert, "send_alert", fake_send)
    monkeypatch.setattr(refresh, "refresh_all_cases", fake_refresh)
    assert await cli._main(["refresh-all", "--scope", "active"]) == 1
    (payload,) = sent
    assert payload["job"] == "refresh-all" and payload["scope"] == "active"
    assert payload["exit_code"] == 1 and payload["cases"] == 3 and payload["errors"] == 2
    assert payload["integrity_problems"] == 0

    async def clean_refresh(scope, **kw):
        return {"status": "done", "scope": scope, "cases": 3, "errors": 0, "listing_failures": 0}

    monkeypatch.setattr(refresh, "refresh_all_cases", clean_refresh)
    sent.clear()
    assert await cli._main(["refresh-all", "--scope", "all"]) == 0
    assert sent == []  # a clean run never alerts


async def test_refresh_lock_prevents_overlapping_runs(kb_db, make_deps, make_cases, monkeypatch):
    await make_cases({"2026-1": ("open", False)})
    deps = make_deps()
    calls = []

    async def sync(case_id, **kw):
        calls.append(case_id)
        return {"status": "up_to_date"}

    monkeypatch.setattr(refresh, "sync_case_knowledge_base", sync)

    held = RefreshLock(kb_db.engine)  # "another process" (e.g. the in-app scheduler)
    assert await held.acquire(0)
    try:
        busy = await refresh.refresh_all_cases("active", deps)
        assert busy == {"status": "already_running", "scope": "active"}
        assert refresh.exit_code(busy) == 0  # an expected overlap is not an alert
        assert calls == []
    finally:
        await held.release()

    done = await refresh.refresh_all_cases("active", deps)
    assert done["cases"] == 1 and len(calls) == 1
    # and the lock was released again
    again = RefreshLock(kb_db.engine)
    assert await again.acquire(0)
    await again.release()


async def test_alert_posts_counts_only():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    payload = alert.build_payload("refresh-all", "active", 1, cases=12, errors=2, integrity_problems=3)
    # Even if a caller slipped extra fields in, only the whitelisted counts leave the machine.
    payload.update({"title": "Secret Proceeding Title", "url": "https://crtc.gc.ca/doc.pdf",
                    "reason": "needs_ocr: text of a filing", "notice": "2026-259"})
    ok = await alert.send_alert(payload, transport=httpx.MockTransport(handler), url="https://hooks.example/T0/B0/xyz")
    assert ok and len(seen) == 1
    body = json.loads(seen[0].content)
    assert set(body) == {"job", "scope", "exit_code", "cases", "errors", "integrity_problems", "at"}
    assert body["cases"] == 12 and body["errors"] == 2 and body["integrity_problems"] == 3
    raw = seen[0].content.decode()
    for leak in ("Secret", "crtc.gc.ca", "needs_ocr", "2026-259", "text of a filing"):
        assert leak not in raw


async def test_alert_refuses_plain_http_and_survives_failures(caplog):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    t = httpx.MockTransport(handler)
    p = alert.build_payload("report", "all", 1)
    assert not await alert.send_alert(p, transport=t, url="http://hooks.example/x")
    assert calls == []
    assert not await alert.send_alert(p, transport=t, url="https://hooks.example/secret-token")
    assert len(calls) == 2  # one retry, then it gives up quietly
    assert "secret-token" not in caplog.text and "hooks.example" not in caplog.text


async def test_no_webhook_means_no_post(monkeypatch):
    calls = []
    monkeypatch.setattr(get_settings(), "alert_webhook_url", "")
    ok = await alert.send_alert(
        alert.build_payload("report", "all", 1),
        transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200)),
    )
    assert ok is False and calls == []


async def test_written_permission_makes_the_next_refresh_fetch_every_blocked_filing(
    kb_db, make_deps, make_cases, site, monkeypatch
):
    """The switch the CRTC's written OK turns on: KB_ROBOTS_EXCEPTIONS. With nothing else changed
    (same record, synced moments ago), the next scheduled refresh downloads and indexes the
    filings robots.txt used to forbid, still one request at a time at the polite interval."""
    from tests.fakes import filing_row

    zip_url = f"{APPS}/TransferToWeb/2026/2026-1_Procedural%20requests.zip"
    await make_cases(
        {"2026-1": ("open", True), "2026-2": ("open", False)},
        links=[{"url": zip_url, "text": "Procedural requests"}],
    )
    async with kb_db.maker() as s, s.begin():
        await s.execute(update(Case).values(record_fingerprint=None))
        await s.execute(
            update(Case).where(Case.notice_number == "2026-2")
            .values(document_links=[{"url": zip_url.replace("2026-1", "2026-2"), "text": "Z"}])
        )
    site.add_json(
        f"{LISTING}?f=2026-1&g=num",
        filings_payload([filing_row("Doe, Jane", docs=[(501, "Intervention.pdf", "9 KB"), (502, "Reply.pdf", "9 KB")])]),
    )
    site.add_json(f"{LISTING}?f=2026-2&g=num", filings_payload([]))
    site.add_zip(zip_url, make_zip({"DM#1 - alpha.pdf": pdf("alpha")}))
    site.add_zip(zip_url.replace("2026-1", "2026-2"), make_zip({"DM#9 - other.pdf": pdf("other")}))
    for dmid in (501, 502):
        site.add(f"{APPS}/DocWebBroker/OpenDocument.aspx?DMID={dmid}", pdf(f"filing {dmid}"),
                 headers={"content-type": "application/pdf"})

    await refresh.refresh_all_cases("all", make_deps(parse=fast_parse))
    async with kb_db.maker() as s:
        blocked = list(await s.scalars(select(Document).where(Document.status == "blocked")))
    assert {d.error.split(":")[0] for d in blocked} == {"robots_disallowed"} and len(blocked) == 2
    assert site.requests(contains="DocWebBroker") == []  # never asked without permission

    ids = await refresh._case_ids("all", make_deps(), only_blocked=True)
    assert await notices(kb_db, ids) == ["2026-1"]  # the catch-up only touches cases with gaps

    monkeypatch.setattr(get_settings(), "kb_robots_exceptions", "applications.crtc.gc.ca/DocWebBroker/")
    deps = make_deps(parse=fast_parse, client_kw={"min_interval_s": 5.0})  # the real polite rate
    res = await refresh.refresh_all_cases("all", deps, only_blocked=True)
    assert res["cases"] == 1 and res["refreshed"] == 1 and res["details"][0]["newly_embedded"] == 2
    async with kb_db.maker() as s:
        assert list(await s.scalars(select(Document).where(Document.status == "blocked"))) == []
    assert len(site.requests("GET", "DocWebBroker")) == 2
    waits = deps.client.slept
    assert waits and all(b - a == pytest.approx(5.0, abs=0.5) for a, b in pairwise(waits))


async def test_a_filing_on_several_cases_is_downloaded_once(
    kb_db, make_deps, make_cases, site, monkeypatch
):
    """A filing listed on two cases' records is requested from the CRTC once; the second case
    indexes the stored copy (decision 006: shared URLs are common, up to 57 cases each)."""
    from tests.fakes import filing_row

    monkeypatch.setattr(get_settings(), "kb_robots_exceptions", "applications.crtc.gc.ca/DocWebBroker/")
    await make_cases({"2026-1": ("open", True), "2026-2": ("open", True)})
    async with kb_db.maker() as s, s.begin():
        await s.execute(update(Case).values(record_fingerprint=None))
    for notice in ("2026-1", "2026-2"):
        site.add_json(
            f"{LISTING}?f={notice}&g=num",
            filings_payload([filing_row("Doe, Jane", docs=[(501, "Shared.pdf", "9 KB")])]),
        )
    url = f"{APPS}/DocWebBroker/OpenDocument.aspx?DMID=501"
    site.add(url, pdf("shared filing"), headers={"content-type": "application/pdf"})

    deps = make_deps(parse=fast_parse)
    res = await refresh.refresh_all_cases("all", deps)
    assert res["refreshed"] == 2
    assert len(site.requests("GET", "DocWebBroker")) == 1
    async with kb_db.maker() as s:
        docs = list(await s.scalars(select(Document).where(Document.source_url == url)))
    assert len(docs) == 2 and {d.status for d in docs} == {"embedded"}
    assert docs[0].sha256 == docs[1].sha256


async def test_a_shared_copy_missing_from_the_store_is_downloaded_again(
    kb_db, make_deps, make_cases, site, monkeypatch
):
    from tests.fakes import filing_row

    monkeypatch.setattr(get_settings(), "kb_robots_exceptions", "applications.crtc.gc.ca/DocWebBroker/")
    await make_cases({"2026-1": ("open", True)})
    async with kb_db.maker() as s, s.begin():
        await s.execute(update(Case).values(record_fingerprint=None))
    payload = filings_payload([filing_row("Doe, Jane", docs=[(501, "Shared.pdf", "9 KB")])])
    site.add_json(f"{LISTING}?f=2026-1&g=num", payload)
    url = f"{APPS}/DocWebBroker/OpenDocument.aspx?DMID=501"
    site.add(url, pdf("shared filing"), headers={"content-type": "application/pdf"})
    deps = make_deps(parse=fast_parse)
    await refresh.refresh_all_cases("all", deps)
    async with kb_db.maker() as s:
        sha = (await s.scalars(select(Document.sha256).where(Document.source_url == url))).one()
    deps.store.path_for(sha).unlink()  # the original was cleaned up or lost

    site.add_json(f"{LISTING}?f=2026-2&g=num", payload)
    async with kb_db.maker() as s, s.begin():
        s.add(Case(notice_number="2026-2", title="Case 2026-2", status="open", document_links=LINKS))
    await refresh.refresh_all_cases("all", make_deps(parse=fast_parse))
    assert len(site.requests("GET", "DocWebBroker")) == 2
    async with kb_db.maker() as s:
        statuses = list(await s.scalars(select(Document.status).where(Document.source_url == url)))
    assert sorted(statuses) == ["embedded", "embedded"]
