"""The Part F ingestion report: counts, ZIP reconciliation, integrity verdict and CLI exit code."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import cli
from app.ingest.report import build_report, format_report, integrity_problems
from app.models import Case, Chunk, Document, DocumentStatus

S = DocumentStatus
NOW = datetime.now(UTC)


async def add_case(kb_db, notice="2026-1", *, links=(), synced=True) -> uuid.UUID:
    async with kb_db.maker() as s, s.begin():
        c = Case(
            notice_number=notice, title=f"Case {notice}", status="open",
            document_links=[{"url": u, "text": "x"} for u in links],
            last_synced_at=NOW if synced else None,
        )
        s.add(c)
    return c.id


async def add_doc(kb_db, case_id, name, status=S.embedded, error=None, **kw) -> uuid.UUID:
    kw.setdefault("kind", "filing")
    async with kb_db.maker() as s, s.begin():
        d = Document(case_id=case_id, source_url=f"https://example.test/{name}", title=name,
                     status=status, error=error, **kw)
        s.add(d)
    return d.id


async def add_chunk(kb_db, case_id, doc_id, n, **kw):
    async with kb_db.maker() as s, s.begin():
        for i in range(n):
            s.add(Chunk(document_id=doc_id, case_id=case_id, para_start=i, para_end=i, text=f"t{i}",
                        embedding=[0.0] * 384, **kw))


async def report(kb_db, notice=None, **kw):
    async with kb_db.maker() as s:
        return await build_report(s, notice, **kw)


@pytest.fixture
def cli_db(kb_db, monkeypatch):
    monkeypatch.setattr(cli, "SessionLocal", kb_db.maker)


async def test_report_counts_per_case(kb_db):
    a, b = await add_case(kb_db, "2026-1"), await add_case(kb_db, "2026-2")
    await add_doc(kb_db, a, "ok1", n_segments=5, numbering="source")
    await add_doc(kb_db, a, "ok2", n_segments=3, numbering="synthetic")
    await add_doc(kb_db, a, "scan", S.failed, "needs_ocr: no text layer; install Tesseract to read scanned pages")
    await add_doc(kb_db, a, "part", S.embedded, pages_needing_ocr=2, n_segments=1)
    await add_doc(kb_db, a, "png", S.skipped, "needs_ocr: image; install Tesseract")
    await add_doc(kb_db, a, "old", S.skipped, "needs_libreoffice: install LibreOffice")
    await add_doc(kb_db, a, "odd", S.skipped, "unsupported_type: unknown")
    await add_doc(kb_db, a, "blk", S.blocked, "robots_disallowed: robots.txt disallows this path")
    await add_doc(kb_db, a, "bad", S.failed, "malformed: the file is corrupt")
    await add_doc(kb_db, a, "wait", S.pending)
    await add_doc(kb_db, b, "only", n_segments=2)

    r = await report(kb_db)
    ca = next(c for c in r["cases"] if c["notice_number"] == "2026-1")
    assert ca["files"] == 10 and ca["embedded"] == 3 and ca["failed"] == 2
    assert ca["blocked"] == 1 and ca["skipped"] == 3 and ca["pending"] == 1
    assert ca["needs_ocr"] == 3  # failed needs_ocr + skipped image + partly scanned embedded
    assert ca["unsupported"] == 2  # needs_libreoffice + unsupported_type
    assert ca["incomplete"] == 1 and ca["segments"] == 9
    assert ca["reasons"]["blocked:robots_disallowed"] == 1 and ca["reasons"]["failed:needs_ocr"] == 1
    assert r["totals"]["cases"] == 2 and r["totals"]["files"] == 11
    assert "non_embedded" not in ca  # titles only when asked

    one = await report(kb_db, "2026-2", details=True)
    assert [c["notice_number"] for c in one["cases"]] == ["2026-2"]
    detailed = await report(kb_db, "2026-1", details=True)
    reasons = {d["title"]: d["reason"] for d in detailed["cases"][0]["non_embedded"]}
    assert reasons["scan"].startswith("needs_ocr") and "part" in reasons  # partly scanned is listed too
    text = format_report(r)
    assert "example.test" not in text and "ok1" not in text  # no titles/URLs: it goes to log files


async def test_zip_mismatch_is_an_integrity_problem_exit_1(kb_db, cli_db, capsys):
    c = await add_case(kb_db)
    zid = await add_doc(kb_db, c, "bundle.zip", kind="archive", expected_members=3)
    await add_doc(kb_db, c, "m1", kind="archive_member", parent_id=zid)
    await add_doc(kb_db, c, "m2", kind="archive_member", parent_id=zid)
    r = await report(kb_db)
    assert r["cases"][0]["zip"]["mismatches"] == [
        {"document_id": str(zid), "expected": 3, "actual": 2, "ok": False}
    ]
    (problem,) = r["integrity_problems"]
    assert "MISMATCH" in problem and "3" in problem and "2" in problem
    assert "bundle" not in problem
    assert await cli._main(["report"]) == 1
    assert "INTEGRITY PROBLEMS (1)" in capsys.readouterr().out

    await add_doc(kb_db, c, "m3", kind="archive_member", parent_id=zid)  # now the books balance
    assert (await report(kb_db))["integrity_problems"] == []
    assert await cli._main(["report"]) == 0


async def test_interventions_link_with_zero_filings_is_flagged(kb_db, cli_db):
    link = "https://applications.crtc.gc.ca/portail-portal/eng/listes-lists/interventions/2026-1"
    bad = await add_case(kb_db, "2026-1", links=[link])
    ok = await add_case(kb_db, "2026-2", links=[link.replace("2026-1", "2026-2")])
    unsynced = await add_case(kb_db, "2026-3", links=[link], synced=False)
    await add_doc(kb_db, ok, "filing1", kind="filing")
    await add_doc(kb_db, bad, "notice", kind="notice")  # documents, but no filing
    r = await report(kb_db)
    assert r["interventions_without_filings"] == ["2026-1"]  # never synced (2026-3) is not "lost"
    assert any(p.startswith("2026-1") and "no filings" in p for p in r["integrity_problems"])
    assert unsynced and ok
    assert await cli._main(["report"]) == 1


async def test_numbering_and_ocr_statistics(kb_db):
    c = await add_case(kb_db)
    d1 = await add_doc(kb_db, c, "a", numbering="source", n_segments=4)
    await add_doc(kb_db, c, "b", numbering="source", n_segments=4)
    await add_doc(kb_db, c, "c", numbering="synthetic", n_segments=4)
    d4 = await add_doc(kb_db, c, "d", numbering="synthetic", n_segments=4, ocr_pages=2, ocr_confidence=42.5)
    await add_doc(kb_db, c, "e", numbering="synthetic", n_segments=4, ocr_pages=1, ocr_confidence=88.0)
    await add_chunk(kb_db, c, d1, 6, source="text")
    await add_chunk(kb_db, c, d4, 1, source="ocr")
    await add_chunk(kb_db, c, d4, 1, source="mixed")
    r = (await report(kb_db))["cases"][0]
    assert r["pct_docs_source_numbered"] == 40.0  # 2 of 5
    assert r["pct_chunks_ocr"] == 25.0  # 2 of 8
    assert r["low_confidence_docs"] == 1  # only the 42.5
    assert r["segments"] == 20


async def test_clean_case_exits_0(kb_db, cli_db, capsys):
    c = await add_case(kb_db)
    await add_doc(kb_db, c, "ok", n_segments=3)
    await add_doc(kb_db, c, "blocked", S.blocked, "robots_disallowed: x")  # reported, not an alarm
    await add_doc(kb_db, c, "scan", S.failed, "needs_ocr: no text layer")  # likewise
    await add_doc(kb_db, c, "old", S.skipped, "needs_libreoffice: x")
    assert await cli._main(["report"]) == 0
    assert "Integrity: OK" in capsys.readouterr().out
    assert await cli._main(["report", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity_problems"] == []
    assert integrity_problems({"cases": [], "interventions_without_filings": []}) == []


async def test_stale_pending_and_internal_errors_are_problems(kb_db):
    c = await add_case(kb_db)
    await add_doc(kb_db, c, "stuck", S.pending, attempted_at=NOW - timedelta(hours=30))
    await add_doc(kb_db, c, "fresh", S.pending, attempted_at=NOW - timedelta(hours=1))
    await add_doc(kb_db, c, "boom", S.failed, "internal_error: RuntimeError")
    problems = (await report(kb_db))["integrity_problems"]
    assert len(problems) == 2
    assert any("pending for over 24 hours" in p for p in problems)
    assert any("internal_error" in p for p in problems)
    async with kb_db.maker() as s:
        assert (await s.scalar(select(Case.id))) == c


async def test_failed_container_with_old_expected_members_is_not_reconciled(kb_db, cli_db, capsys):
    """Review MF1: a ZIP that failed (its children deleted) must not raise a MISMATCH."""
    c = await add_case(kb_db)
    top = await add_doc(kb_db, c, "bundle.zip", kind="archive", expected_members=2)
    await add_doc(kb_db, c, "inner.zip", S.failed, "unsafe_archive: path_traversal",
                  kind="archive_member", parent_id=top, expected_members=2)
    await add_doc(kb_db, c, "other", kind="archive_member", parent_id=top, n_segments=2)
    r = await report(kb_db)
    assert r["integrity_problems"] == []
    assert r["cases"][0]["zip"]["containers"] == 1  # only the embedded container is reconciled
    assert await cli._main(["report"]) == 0
    assert "Integrity: OK" in capsys.readouterr().out


async def test_old_revision_documents_are_a_warning_not_zero_segments(kb_db, cli_db, capsys):
    from app.ingest.pipeline import INGEST_REVISION

    old, new = await add_case(kb_db, "2026-1"), await add_case(kb_db, "2026-2")
    await add_doc(kb_db, old, "a", n_segments=None, ingest_revision=None)
    await add_doc(kb_db, old, "b", n_segments=None, ingest_revision=2)
    await add_doc(kb_db, old, "z.zip", kind="archive", expected_members=None)  # never reconciled
    await add_doc(kb_db, new, "c", n_segments=4, ingest_revision=INGEST_REVISION)
    r = await report(kb_db)
    by = {c["notice_number"]: c for c in r["cases"]}
    assert by["2026-1"]["stale_revision"] == 3 and by["2026-2"]["stale_revision"] == 0
    assert r["totals"]["stale_revision"] == 3
    assert r["integrity_problems"] == []  # a warning, not a problem
    assert any(w.startswith("3 documents on ingest revision < ") for w in r["warnings"])
    assert any(w.startswith("2026-1: 3 documents on ingest revision") for w in r["warnings"])
    assert not any(w.startswith("2026-2") for w in r["warnings"])
    assert await cli._main(["report"]) == 0
    out = capsys.readouterr().out
    assert "WARNING: 3 documents on ingest revision < " in out
    assert "not re-chunked yet; the weekly 'all' run or a sync will update them" in out
    row1 = next(ln for ln in out.splitlines() if ln.startswith("2026-1 "))
    assert "stale" in row1 and "  0 " not in row1.split("  ")[-1]
    row2 = next(ln for ln in out.splitlines() if ln.startswith("2026-2 "))
    assert "stale" not in row2


async def test_case_report_alert_carries_no_notice_number(kb_db, cli_db, monkeypatch):
    from app.jobs import alert

    c = await add_case(kb_db, "2026-77")
    await add_doc(kb_db, c, "m", S.failed, "internal_error: boom")
    sent = []

    async def fake_send(payload, **kw):
        sent.append(payload)
        return True

    monkeypatch.setattr(alert, "send_alert", fake_send)
    assert await cli._main(["report", "--case", "2026-77"]) == 1
    (payload,) = sent
    assert payload["scope"] == "case" and "2026-77" not in str(payload)
    assert payload["integrity_problems"] == 1
