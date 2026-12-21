"""End-to-end acceptance for ingestion completeness (plan M5): real parser code, the real pipeline,
a fake CRTC site, a fake embedder and a throwaway Postgres.

Tool-dependent tests: [T] needs the real Tesseract and [L] the real LibreOffice; they skip with the
plan's exact reasons when the tool is absent. Tests that need a tool to be ABSENT force that (so they
behave the same on a machine where it is installed). The "stub" tests prove our plumbing with the
stand-in executables from tests/fake_tools.py; they never claim real OCR or real conversion works.
"""

import io
import warnings
import zipfile

import pymupdf
import pytest
from sqlalchemy import select, update

from app.ingest import cite, pipeline, tools
from app.ingest.pipeline import sync_case_knowledge_base
from app.ingest.report import build_report
from app.ingest.status import coverage
from app.models import Case, Chunk, Document, DocumentStatus
from tests import doc_builders as db
from tests import fake_tools
from tests.fakes import (
    APPS,
    LISTING,
    HashEmbedder,
    fast_parse,
    fast_parse_legacy,
    filings_payload,
    make_zip,
)

NOTICE = "2026-259"
ZIP_URL = f"{APPS}/TransferToWeb/2026/2026-259_Bundle.zip"
LISTING_URL = f"{LISTING}?f=2026-259&g=num"

NUMBERED_TEXT = [f"{i}. The applicant states point {i} about the proposed tariff change." for i in range(1, 7)]


# ----------------------------------------------------------------------------- fixtures / helpers


@pytest.fixture
def no_tools(monkeypatch):
    """Tesseract and LibreOffice absent, whatever this machine has."""
    fake_tools.set_tool_paths(monkeypatch, tesseract="", soffice="")


@pytest.fixture
def real_tesseract():
    if not tools.ocr_status()["available"]:
        pytest.skip(tools.TESSERACT_MISSING)


@pytest.fixture
def bundle(make_case, site, make_deps):
    """Serve `members` as the case's one ZIP; returns (case, deps, set_members)."""

    async def build(members: dict[str, bytes] | bytes, **deps_kw):
        case = await make_case(NOTICE, document_links=[{"url": ZIP_URL, "text": "Bundle"}])
        site.add_json(LISTING_URL, filings_payload([]))
        data = members if isinstance(members, bytes) else make_zip(members)
        site.add_zip(ZIP_URL, data)
        deps = make_deps(parse=fast_parse, parse_legacy=fast_parse_legacy, **deps_kw)
        return case, deps

    return build


def numbered_page_pdf() -> bytes:
    """Four A4 pages with a running header and footer on every page and 8 numbered paragraphs;
    paragraph 7 starts at the bottom of page 2 and ends at the top of page 3."""
    pages = [
        ["1. The applicant asks the Commission to approve the tariff.",
         "2. The proposed rates apply from the first of January.",
         "3. Rogers says the change reflects higher network costs."],
        ["4. The intervener disagrees with the proposed increase.",
         "5. Evidence on cost allocation was filed on time.",
         "6. The Commission asked a round of questions.",
         "7. The Commission considers that the proposal would"],
        ["increase prices for consumers in rural areas.",
         "8. The Commission therefore denies the application."],
        ["9. This decision takes effect immediately.",
         "10. Parties may seek review within thirty days."],
    ]
    doc = pymupdf.open()
    for n, paras in enumerate(pages, 1):
        page = doc.new_page()
        page.insert_text((50, 30), "Notice of Consultation CRTC 2026-259", fontsize=9)
        page.insert_text((50, 820), "Confidential - for Commission use", fontsize=9)
        page.insert_text((280, 835), f"Page {n} of 4", fontsize=9)
        for i, text in enumerate(paras):
            page.insert_text((50, 100 + i * 70), text, fontsize=11)
    out = doc.tobytes()
    doc.close()
    return out


def dates_and_amounts_pdf() -> bytes:
    lines = [
        "On March 3, 2026 the company filed its application.",
        "$1,200 per subscriber was proposed as the monthly fee.",
        "2026-259 is the number of this proceeding at the Commission.",
        "30 days after the decision parties may file comments.",
        "5 GB of data is included in the proposed plan.",
    ]
    doc = pymupdf.open()
    page = doc.new_page()
    for i, text in enumerate(lines):
        page.insert_text((50, 80 + i * 70), text, fontsize=11)
    out = doc.tobytes()
    doc.close()
    return out


async def rows(kb_db, case_id, **where):
    async with kb_db.maker() as s:
        q = select(Document).where(Document.case_id == case_id)
        for k, v in where.items():
            q = q.where(getattr(Document, k) == v)
        return list(await s.scalars(q.order_by(Document.member_path, Document.source_url)))


async def member(kb_db, case_id, path: str) -> Document:
    (d,) = [d for d in await rows(kb_db, case_id) if d.member_path and (d.member_path.endswith("/" + path))]
    return d


async def chunks_of(kb_db, doc_id):
    async with kb_db.maker() as s:
        return list(await s.scalars(
            select(Chunk).where(Chunk.document_id == doc_id).order_by(Chunk.ordinal_start, Chunk.id)
        ))


async def snapshot(kb_db, case_id):
    """Everything about a case's documents and chunks except ids and timestamps."""
    out = []
    for d in await rows(kb_db, case_id):
        ch = await chunks_of(kb_db, d.id)
        out.append((
            d.source_url, d.member_path, d.kind, d.status.value, d.error, d.sha256, d.numbering,
            d.n_segments, d.ocr_pages, d.pages_needing_ocr, d.expected_members, d.ingest_revision,
            [(c.text, c.para_start, c.para_end, c.page, c.page_end, c.para_label_start,
              c.para_label_end, c.ordinal_start, c.ordinal_end, c.page_pos_start, c.page_pos_end,
              c.sheet, c.row_start, c.row_end, c.source, list(c.embedding)) for c in ch],
        ))
    return out


def hostile_zip() -> bytes:
    """Nested ZIPs, duplicate names, an encrypted member, a CRC-corrupt member, OS junk, a scanned
    PDF, a PNG, an XLSX and a legacy .doc: 11 entries in the outer archive."""
    deepest = make_zip({"deepest.txt": b"Text at depth three about the tariff and the rates. " * 3})
    inner = make_zip({"deep.pdf": numbered_page_pdf(), "deeper.zip": deepest})
    corrupt_payload = b"CORRUPT-ME-" * 30
    members: list[tuple[str, bytes]] = [
        ("scan.pdf", db.make_scanned_pdf()),
        ("photo.png", db.make_png()),
        ("rates.xlsx", db.make_xlsx_workbook({
            "Rates": [["Carrier", "Rate per month"], ["Rogers", "12 dollars per month"],
                      ["Bell Canada", "15 dollars per month"]],
        })),
        ("legacy.doc", db.make_ole_stub("WordDocument")),
        ("inner.zip", inner),
        ("dup.txt", b"First file with this name: tariff paragraph about roaming rates."),
        ("dup.txt", b"Second file with this name: different paragraph about toll rates."),
        ("secret.pdf", b"%PDF-1.4 pretend encrypted " + b"x" * 80),
        ("bad.txt", corrupt_payload),
        ("__MACOSX/._rates.xlsx", b"junk"),
        ("good.pdf", numbered_page_pdf()),
    ]
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # duplicate names are the point
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for name, data in members:
                z.writestr(name, data)
    raw = bytearray(buf.getvalue())
    i = bytes(raw).find(corrupt_payload) + 40
    raw[i] ^= 0xFF  # CRC mismatch in ONE member
    name = b"secret.pdf"
    local = bytes(raw).find(name) - 30
    raw[local + 6] |= 0x1  # "encrypted" flag, local header
    central = bytes(raw).find(name, local + 40) - 46
    raw[central + 8] |= 0x1  # and central directory
    return bytes(raw)


# ----------------------------------------------------------------------------- ZIP, every member


async def test_hostile_zip_every_member_tracked_and_reconciled(kb_db, bundle, no_tools):
    case, deps = await bundle(hostile_zip())
    res = await sync_case_knowledge_base(case.id, deps=deps)
    assert res["status"] == "synced"

    by = {d.member_path.removeprefix("Bundle.zip/") if d.member_path else None: d for d in await rows(kb_db, case.id)}
    outer = next(d for d in await rows(kb_db, case.id) if d.kind == "archive")
    assert outer.expected_members == 11

    def state(name):
        d = next(x for p, x in by.items() if p and (p == name or p.endswith("/" + name)))
        return d.status.value, (d.error or "").split(":")[0]

    assert state("scan.pdf") == ("failed", "needs_ocr")
    assert state("photo.png") == ("skipped", "needs_ocr")
    assert state("rates.xlsx")[0] == "embedded"
    assert state("legacy.doc") == ("skipped", "needs_libreoffice")
    assert state("secret.pdf") == ("failed", "password_protected")
    assert state("bad.txt") == ("failed", "corrupt_member")
    assert state("__MACOSX/._rates.xlsx") == ("skipped", "os_junk")
    assert state("deepest.txt")[0] == "embedded"  # depth 3
    assert state("inner.zip/deep.pdf")[0] == "embedded"
    dups = [d for d in await rows(kb_db, case.id) if d.member_path and d.member_path.endswith("dup.txt")]
    assert len(dups) == 2 and {d.status for d in dups} == {DocumentStatus.embedded}
    assert len({d.source_url for d in dups}) == 2
    assert state("good.pdf")[0] == "embedded"  # after every bad member

    async with kb_db.maker() as s:
        report = await build_report(s)
    (c,) = report["cases"]
    assert c["zip"] == {"containers": 3, "ok": 3, "mismatches": []}  # outer, inner.zip, deeper.zip
    assert report["integrity_problems"] == []
    # needs_ocr: scan.pdf (failed) + photo.png (skipped); failed: scan.pdf, secret.pdf, bad.txt
    assert c["needs_ocr"] == 2 and c["unsupported"] == 1 and c["failed"] == 3
    assert c["failed"] + c["skipped"] + c["embedded"] + c["blocked"] + c["pending"] == c["files"]


# ----------------------------------------------------------------------------- idempotence


async def test_two_syncs_give_identical_documents_and_chunks(kb_db, bundle, no_tools):
    case, deps = await bundle(hostile_zip())
    await sync_case_knowledge_base(case.id, deps=deps)
    first = await snapshot(kb_db, case.id)
    assert any(row[-1] for row in first)

    await sync_case_knowledge_base(case.id, deps=deps, force=True)
    assert await snapshot(kb_db, case.id) == first

    # And from scratch: wipe every row and rebuild from the same bytes.
    async with kb_db.maker() as s, s.begin():
        await s.execute(Document.__table__.delete().where(Document.case_id == case.id))
        await s.execute(update(Case).where(Case.id == case.id).values(record_fingerprint=None))
    await sync_case_knowledge_base(case.id, deps=deps, force=True)
    assert await snapshot(kb_db, case.id) == first


# ----------------------------------------------------------------------------- PDF citations


async def test_numbered_pdf_para_7_spans_a_page_break(kb_db, bundle, no_tools):
    case, deps = await bundle({"decision.pdf": numbered_page_pdf()})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "decision.pdf")
    assert doc.status == DocumentStatus.embedded and doc.numbering == "source"
    ch = await chunks_of(kb_db, doc.id)
    text = "\n".join(c.text for c in ch)
    assert "Notice of Consultation" not in text and "Confidential" not in text  # headers/footers gone
    assert "Page 2 of 4" not in text
    (c7,) = [c for c in ch if c.para_label_start == "7"]
    assert (c7.page, c7.page_end) == (2, 3)
    assert "would increase prices for consumers" in c7.text and c7.text.startswith("7. ")
    assert cite.render_citation(
        page=c7.page, page_end=c7.page_end, label_start=c7.para_label_start,
        label_end=c7.para_label_end, source=c7.source,
    ) == "pp. 2–3, ¶7"


async def test_pdf_with_dates_and_amounts_gets_positional_citations(kb_db, bundle, no_tools):
    case, deps = await bundle({"letter.pdf": dates_and_amounts_pdf()})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "letter.pdf")
    assert doc.status == DocumentStatus.embedded and doc.numbering == "synthetic"
    ch = await chunks_of(kb_db, doc.id)
    assert all(c.para_label_start is None for c in ch)  # no author label was invented
    for c in ch:
        out = cite.render_citation(
            page=c.page, page_end=c.page_end, label_start=c.para_label_start,
            page_pos_start=c.page_pos_start, page_pos_end=c.page_pos_end,
            ordinal_start=c.ordinal_start, ordinal_end=c.ordinal_end, source=c.source,
        )
        assert "¶" not in out and "(position on page)" in out and out.startswith("p. 1, paragraph")


# ----------------------------------------------------------------------------- DOCX


async def test_docx_auto_numbering_end_to_end(kb_db, bundle, no_tools):
    case, deps = await bundle({"order.docx": db.make_numbered_docx()})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "order.docx")
    assert doc.status == DocumentStatus.embedded, doc.error
    assert doc.numbering == "source"  # Word's automatic "1." "2." "3." became author labels
    ch = await chunks_of(kb_db, doc.id)
    text = "\n\n".join(c.text for c in ch)
    assert "1. First paragraph." in text and "2. Second paragraph." in text
    assert "3. Third paragraph." in text
    assert any(c.para_label_start == "2(a)" or c.para_label_end == "2(a)" for c in ch) or "(a) Sub item alpha." in text
    assert all(c.page is None for c in ch)  # DOCX has no pages


async def test_docx_table_rows_end_to_end(kb_db, bundle, no_tools):
    table = db.docx_table([["Carrier", "Rate"], ["Rogers", "12 dollars per month"],
                           ["Bell Canada", "15 dollars per month"]])
    body = db.docx_p("Rates proposed by each carrier for the new roaming tariff:") + table
    case, deps = await bundle({"rates.docx": db.make_docx_package(body)})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "rates.docx")
    assert doc.status == DocumentStatus.embedded, doc.error
    text = "\n".join(c.text for c in await chunks_of(kb_db, doc.id))
    assert "Rogers | 12 dollars per month" in text and "Bell Canada | 15 dollars per month" in text


# ----------------------------------------------------------------------------- XLSX


async def test_xlsx_two_sheets_cite_sheet_and_row(kb_db, bundle, no_tools):
    xlsx = db.make_xlsx_workbook({
        "Rates": [["Carrier", "Rate per month"], ["Rogers", "12 dollars per month"],
                  ["Bell Canada", "15 dollars per month"]],
        "Fees": [["Item", "Fee amount"], ["Setup of a new account", "5 dollars one time"]],
    })
    case, deps = await bundle({"rates.xlsx": xlsx})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "rates.xlsx")
    assert doc.status == DocumentStatus.embedded, doc.error
    ch = await chunks_of(kb_db, doc.id)
    assert {c.sheet for c in ch} == {"Rates", "Fees"}
    fees = next(c for c in ch if c.sheet == "Fees")
    assert fees.row_start == 2 and "Item: Setup of a new account" in fees.text
    rates = next(c for c in ch if c.sheet == "Rates")
    assert cite.render_citation(sheet=rates.sheet, row_start=rates.row_start, row_end=rates.row_end) in (
        "Rates, row 2", "Rates, rows 2–3"
    )
    assert cite.render_citation(sheet="Fees", row_start=2, row_end=2) == "Fees, row 2"


# ----------------------------------------------------------------------------- OCR


async def test_partly_scanned_pdf_without_tesseract_is_reported_incomplete(kb_db, bundle, no_tools):
    pdf = db.make_mixed_pdf(
        ["Opening page with a real text layer.", "It has more than fifty characters of text."],
        db.SCAN_LINES,
    )
    case, deps = await bundle({"mixed.pdf": pdf})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "mixed.pdf")
    assert doc.status == DocumentStatus.embedded  # its text page is searchable
    assert doc.pages_needing_ocr == 1 and doc.ocr_pages == 0
    assert "needs_ocr" in (doc.note or "")
    async with kb_db.maker() as s:
        cov = await coverage(s, case.id)
        report = await build_report(s)
    assert cov["complete"] is False and cov["incomplete_count"] == 1
    assert report["cases"][0]["needs_ocr"] == 1 and report["cases"][0]["incomplete"] == 1


async def test_mixed_pdf_is_embedded_with_page_2_from_ocr(kb_db, bundle, real_tesseract):  # [T]
    pdf = db.make_mixed_pdf(
        ["Opening page with a real text layer.", "It has more than fifty characters of text."],
        db.SCAN_LINES,
    )
    case, deps = await bundle({"mixed.pdf": pdf})
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "mixed.pdf")
    assert doc.status == DocumentStatus.embedded and doc.ocr_pages == 1 and not doc.pages_needing_ocr
    ch = await chunks_of(kb_db, doc.id)
    p2 = [c for c in ch if c.page == 2]
    assert p2 and all(c.source == "ocr" and c.ocr_confidence for c in p2)
    assert "tariff" in " ".join(c.text for c in p2).lower()
    assert cite.render_citation(page=2, ordinal_start=p2[0].ordinal_start, page_pos_start=p2[0].page_pos_start,
                                source="ocr").endswith("(OCR)")


async def test_png_and_tiff_are_ocred_with_pages(kb_db, bundle, real_tesseract):  # [T]
    case, deps = await bundle({
        "photo.png": db.make_png(),
        "scan.tiff": db.make_tiff([db.SCAN_LINES, ["Second frame says the rates remain unchanged for now."]]),
    })
    await sync_case_knowledge_base(case.id, deps=deps)
    png = await member(kb_db, case.id, "photo.png")
    tiff = await member(kb_db, case.id, "scan.tiff")
    assert png.status == tiff.status == DocumentStatus.embedded, (png.error, tiff.error)
    assert {c.page for c in await chunks_of(kb_db, png.id)} == {1}
    assert {c.page for c in await chunks_of(kb_db, tiff.id)} == {1, 2}
    assert all(c.source == "ocr" for c in await chunks_of(kb_db, tiff.id))


async def test_installing_a_tool_reprocesses_needs_ocr_documents(kb_db, bundle, site, monkeypatch, tmp_path):
    """Plumbing test with a stub Tesseract (not real recognition): the revision suffix changes when
    the tool appears, so the once-per-case reprocess reaches documents that were failed `needs_ocr`."""
    fake_tools.set_tool_paths(monkeypatch, tesseract="", soffice="")
    case, deps = await bundle({"scan.pdf": db.make_scanned_pdf(), "ok.pdf": numbered_page_pdf()})
    await sync_case_knowledge_base(case.id, deps=deps)
    scan = await member(kb_db, case.id, "scan.pdf")
    assert (scan.status, scan.error.split(":")[0]) == (DocumentStatus.failed, "needs_ocr")
    gets = len(site.document_gets())

    words = ["The", "Commission", "approves", "the", "tariff", "amendment", "for", "wholesale",
             "roaming", "rates", "remain", "unchanged"]
    stub = fake_tools.fake_tesseract(tmp_path, tsv=fake_tools.tsv_words((1, [(w, 91.0) for w in words], 40)))
    fake_tools.set_tool_paths(monkeypatch, tesseract=stub)  # "installed"

    res = await sync_case_knowledge_base(case.id, deps=deps)  # no force, no flags
    assert res["status"] == "synced"
    scan = await member(kb_db, case.id, "scan.pdf")
    assert scan.status == DocumentStatus.embedded, scan.error
    assert scan.ocr_pages == 1 and scan.ocr_confidence == 91.0
    ch = await chunks_of(kb_db, scan.id)
    assert ch and all(c.source == "ocr" for c in ch)
    assert len(site.document_gets()) == gets  # the archive came from the originals store
    async with kb_db.maker() as s:
        assert (await s.get(Case, case.id)).record_fingerprint.endswith("#r3o")


# ----------------------------------------------------------------------------- legacy formats


async def test_legacy_doc_and_xls_embedded_or_skipped_with_reason(kb_db, bundle, tmp_path):
    if tools.libreoffice_available():  # [L] real conversion
        from tests.test_convert import lo_convert

        docx = tmp_path / "src.docx"
        docx.write_bytes(db.make_numbered_docx())
        xlsx = tmp_path / "src.xlsx"
        xlsx.write_bytes(db.make_xlsx_workbook({"Rates": [["Carrier", "Rate"], ["Rogers", "12 dollars a month"],
                                                          ["Bell Canada", "15 dollars a month"]]}))
        files = {"a.doc": lo_convert(tools.libreoffice_status()["path"], docx, "doc", tmp_path / "d").read_bytes(),
                 "b.xls": lo_convert(tools.libreoffice_status()["path"], xlsx, "xls", tmp_path / "x").read_bytes()}
        case, deps = await bundle(files)
        await sync_case_knowledge_base(case.id, deps=deps)
        for name in ("a.doc", "b.xls"):
            d = await member(kb_db, case.id, name)
            assert d.status == DocumentStatus.embedded, d.error
            assert d.detected_type == "ole" and await chunks_of(kb_db, d.id)
        return
    case, deps = await bundle({"a.doc": db.make_ole_stub("WordDocument"),
                               "b.xls": db.make_ole_stub("Workbook"),
                               "c.msg": db.make_ole_stub(None)})
    await sync_case_knowledge_base(case.id, deps=deps)
    for name in ("a.doc", "b.xls"):
        d = await member(kb_db, case.id, name)
        assert d.status == DocumentStatus.skipped and d.error.startswith("needs_libreoffice:")
        assert "install LibreOffice" in d.error
    msg = await member(kb_db, case.id, "c.msg")  # not an Office file: never a LibreOffice problem
    assert msg.status == DocumentStatus.skipped and msg.error == "unsupported_type: ole"


async def test_legacy_doc_converts_through_a_stub_soffice(kb_db, bundle, monkeypatch, tmp_path):
    """Plumbing only: the stub returns a DOCX, so this proves detect -> convert -> parse -> chunk
    -> commit, not that LibreOffice converts real .doc files (that is the [L] test above)."""
    from app.config import get_settings

    docx = db.make_numbered_docx()
    stub = fake_tools.fake_soffice(tmp_path, outputs=[("out.docx", docx)])
    fake_tools.set_tool_paths(monkeypatch, tesseract="", soffice=stub)
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", True)
    case, deps = await bundle({"old.doc": db.make_ole_stub("WordDocument")})
    await sync_case_knowledge_base(case.id, deps=deps)
    d = await member(kb_db, case.id, "old.doc")
    assert d.status == DocumentStatus.embedded, d.error
    assert d.detected_type == "ole" and d.numbering == "source"


# ----------------------------------------------------------------------------- revisions


async def test_revision_bump_rechunks_embedded_documents_without_download(kb_db, bundle, site, no_tools):
    embedder = HashEmbedder()
    case, deps = await bundle({"decision.pdf": numbered_page_pdf()}, embedder=embedder)
    await sync_case_knowledge_base(case.id, deps=deps)
    doc = await member(kb_db, case.id, "decision.pdf")
    before = await chunks_of(kb_db, doc.id)
    assert before and before[0].ordinal_start is not None
    gets, embedded = len(site.document_gets()), embedder.texts_embedded

    # Pretend these chunks were written by revision 2 (no new columns) in a case last synced then.
    async with kb_db.maker() as s, s.begin():
        await s.execute(update(Document).where(Document.id == doc.id).values(ingest_revision=2, n_segments=None))
        await s.execute(update(Chunk).where(Chunk.document_id == doc.id).values(
            ordinal_start=None, ordinal_end=None, page_pos_start=None, page_pos_end=None, source=None,
            para_label_start=None, para_label_end=None, page_end=None))
        c = await s.get(Case, case.id)
        c.record_fingerprint = c.record_fingerprint.split("#")[0] + "#r2"

    res = await sync_case_knowledge_base(case.id, deps=deps)  # no flags
    assert res["status"] == "synced"
    assert len(site.document_gets()) == gets  # re-parsed from the originals store
    assert embedder.texts_embedded > embedded  # and re-embedded
    doc = await member(kb_db, case.id, "decision.pdf")
    assert doc.ingest_revision == pipeline.INGEST_REVISION and doc.n_segments
    after = await chunks_of(kb_db, doc.id)
    assert [c.text for c in after] == [c.text for c in before]
    assert all(c.ordinal_start is not None and c.source == "text" for c in after)
    assert any(c.page_end == 3 and c.para_label_start == "7" for c in after)

    # the next sync does not do it again
    embedded = embedder.texts_embedded
    await sync_case_knowledge_base(case.id, deps=deps, force=True)
    assert embedder.texts_embedded == embedded
