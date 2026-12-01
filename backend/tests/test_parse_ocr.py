"""OCR in the sandboxed worker.

Three groups:
  * "without Tesseract" tests force the tool absent (they run everywhere);
  * [T] tests need the real Tesseract and ``pytest.skip`` without it;
  * "stub" tests drive the worker's real OCR plumbing (render -> pipe PNG -> read TSV -> blocks,
    caps, failures) against a stand-in executable from ``tests/fake_tools.py``. They prove OUR
    code, not Tesseract's recognition quality (that is what the [T] tests are for).
"""

from pathlib import Path

import pytest

from app.ingest import tools
from app.ingest.parse import ParseFailed, parse_file
from tests import doc_builders as db
from tests import fake_tools
from tests.fakes import make_blank_pdf

TEXT_PAGE = ["Opening page with a real text layer.", "It has more than fifty characters of text."]


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


@pytest.fixture
def no_tesseract(monkeypatch):
    fake_tools.set_tool_paths(monkeypatch, tesseract="")


@pytest.fixture
def tesseract():
    st = tools.ocr_status()
    if not st["available"]:
        pytest.skip(tools.TESSERACT_MISSING)


# ----------------------------------------------------------------------------- without Tesseract


def test_without_tesseract_scanned_pdf_fails_with_install_reason(tmp_path, no_tesseract):
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "scan.pdf", db.make_scanned_pdf([db.SCAN_LINES, db.SCAN_LINES])), "pdf")
    assert e.value.code == "needs_ocr"
    assert e.value.detail == "2 page(s)"


def test_without_tesseract_a_blank_pdf_still_needs_ocr(tmp_path, no_tesseract):
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "blank.pdf", make_blank_pdf(3)), "pdf")
    assert e.value.code == "needs_ocr"


def test_without_tesseract_mixed_pdf_counts_pages_needing_ocr(tmp_path, no_tesseract):
    pdf = db.make_mixed_pdf(TEXT_PAGE, db.SCAN_LINES)
    out = parse_file(write(tmp_path, "mixed.pdf", pdf), "pdf")
    assert out.pages == 2 and out.pages_needing_ocr == 1 and out.ocr_pages == 0
    assert out.ocr_confidence is None
    assert {b.page for b in out.blocks} == {1}  # page 2 contributed nothing, but it is counted
    assert out.notes and out.notes[0].startswith("needs_ocr: 1 page(s) not OCR'd")
    assert "tesseract unavailable" in out.notes[0]


def test_without_tesseract_an_image_needs_ocr(tmp_path, no_tesseract):
    for name, data in (("a.png", db.make_png()), ("a.tif", db.make_tiff([db.SCAN_LINES]))):
        with pytest.raises(ParseFailed) as e:
            parse_file(write(tmp_path, name, data), "image")
        assert e.value.code == "needs_ocr"


def test_a_non_image_given_as_an_image_is_malformed(tmp_path, monkeypatch):
    stub = fake_tools.fake_tesseract(tmp_path)
    fake_tools.set_tool_paths(monkeypatch, tesseract=stub)
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "x.png", b"not an image at all"), "image")
    assert e.value.code == "malformed"


# ----------------------------------------------------------------------------- stub Tesseract (our plumbing)


def _stub(tmp_path, monkeypatch, **kw) -> Path:
    stub = fake_tools.fake_tesseract(tmp_path, **kw)
    fake_tools.set_tool_paths(monkeypatch, tesseract=stub)
    return stub


def test_stub_ocr_blocks_replace_the_empty_text_layer_and_carry_confidence(tmp_path, monkeypatch):
    tsv = fake_tools.tsv_words(
        (1, [("Commission", 96.0), ("approves", 94.0), ("the", 90.0), ("tariff", 92.0), ("amendment", 98.0)], 20),
        (2, [("Rates", 80.0), ("remain", 70.0), ("unchanged", 60.0), ("for", 65.0), ("roaming", 75.0)], 120),
    )
    _stub(tmp_path, monkeypatch, tsv=tsv)
    out = parse_file(write(tmp_path, "mixed.pdf", db.make_mixed_pdf(TEXT_PAGE, db.SCAN_LINES)), "pdf")
    assert out.pages == 2 and out.ocr_pages == 1 and out.pages_needing_ocr == 0
    p1 = [b for b in out.blocks if b.page == 1]
    p2 = [b for b in out.blocks if b.page == 2]
    assert p1 and all(b.source == "text" and b.ocr_confidence is None for b in p1)
    assert [b.text for b in p2] == ["Commission approves the tariff amendment", "Rates remain unchanged for roaming"]
    assert all(b.source == "ocr" for b in p2)
    assert [b.ocr_confidence for b in p2] == [94.0, 70.0]  # mean of each block's word confidences
    assert 0 <= p2[0].y0 < p2[0].y1 <= 1 and p2[0].y1 < p2[1].y0 + 0.5
    assert out.ocr_confidence == 82.0  # mean over all ten words
    assert out.notes == []


def test_stub_ocr_failure_is_counted_not_fatal(tmp_path, monkeypatch):
    _stub(tmp_path, monkeypatch, exit_code=1)
    out = parse_file(write(tmp_path, "mixed.pdf", db.make_mixed_pdf(TEXT_PAGE, db.SCAN_LINES)), "pdf")
    assert out.pages_needing_ocr == 1 and out.ocr_pages == 0
    assert "ocr error" in out.notes[0]
    # ...and an all-scanned document says so with a distinct code
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "scan.pdf", db.make_scanned_pdf()), "pdf")
    assert e.value.code == "ocr_failed"


def test_stub_ocr_page_cap_leaves_the_rest_needing_ocr(tmp_path, monkeypatch):
    from app.config import get_settings

    tsv = fake_tools.tsv_words((1, [("Some", 90.0), ("recognised", 90.0), ("scanned", 90.0), ("words", 90.0),
                                    ("on", 90.0), ("this", 90.0), ("page", 90.0), ("only", 90.0),
                                    ("here", 90.0), ("now", 90.0)], 20))
    _stub(tmp_path, monkeypatch, tsv=tsv)
    monkeypatch.setattr(get_settings(), "kb_ocr_max_pages", 1)
    out = parse_file(write(tmp_path, "scan.pdf", db.make_scanned_pdf([db.SCAN_LINES] * 3)), "pdf")
    assert out.ocr_pages == 1 and out.pages_needing_ocr == 2
    assert "page cap" in out.notes[0]
    assert {b.page for b in out.blocks} == {1}


def test_stub_ocr_cap_with_nothing_read_is_ocr_limit(tmp_path, monkeypatch):
    from app.config import get_settings

    _stub(tmp_path, monkeypatch, exit_code=0)  # header-only TSV: no words
    monkeypatch.setattr(get_settings(), "kb_ocr_max_pages", 1)
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "scan.pdf", db.make_scanned_pdf([db.SCAN_LINES] * 3)), "pdf")
    assert e.value.code == "ocr_limit"
    assert e.value.detail == "2 page(s)"


def test_stub_ocr_slow_page_is_cut_off_by_the_page_timeout(tmp_path, monkeypatch):
    from app.config import get_settings

    _stub(tmp_path, monkeypatch, sleep=30)
    monkeypatch.setattr(get_settings(), "kb_ocr_page_timeout_s", 1.0)
    out = parse_file(write(tmp_path, "mixed.pdf", db.make_mixed_pdf(TEXT_PAGE, db.SCAN_LINES)), "pdf", timeout_s=60)
    assert out.pages_needing_ocr == 1 and "ocr error" in out.notes[0]


def test_stub_image_pages_are_frames_and_empty_ocr_is_ocr_empty(tmp_path, monkeypatch):
    words = [(w, 88.0) for w in ("alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa")]
    _stub(tmp_path, monkeypatch, tsv=fake_tools.tsv_words((1, words, 30)))
    out = parse_file(write(tmp_path, "m.tif", db.make_tiff([db.SCAN_LINES, db.SCAN_LINES, db.SCAN_LINES])), "image")
    assert out.pages == 3 and out.ocr_pages == 3
    assert [b.page for b in out.blocks] == [1, 2, 3]
    assert all(b.source == "ocr" and b.ocr_confidence == 88.0 for b in out.blocks)
    assert out.ocr_confidence == 88.0

    _stub(tmp_path, monkeypatch)  # header-only TSV
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "a.png", db.make_png()), "image")
    assert e.value.code == "ocr_empty"


# ----------------------------------------------------------------------------- [T] real Tesseract


def _words(text: str) -> str:
    return " ".join(text.lower().split())


def test_mixed_pdf_page_2_is_ocr_with_confidence(tmp_path, tesseract):
    out = parse_file(write(tmp_path, "mixed.pdf", db.make_mixed_pdf(TEXT_PAGE, db.SCAN_LINES)), "pdf")
    assert out.pages == 2 and out.ocr_pages == 1 and out.pages_needing_ocr == 0
    p1 = [b for b in out.blocks if b.page == 1]
    p2 = [b for b in out.blocks if b.page == 2]
    assert p1 and all(b.source == "text" for b in p1)
    assert p2 and all(b.source == "ocr" and b.ocr_confidence is not None and 0 < b.ocr_confidence <= 100 for b in p2)
    text = _words(" ".join(b.text for b in p2))
    assert "tariff" in text and "roaming" in text
    assert out.ocr_confidence is not None and out.ocr_confidence > 50


def test_png_is_ocred_as_page_1(tmp_path, tesseract):
    out = parse_file(write(tmp_path, "scan.png", db.make_png()), "image")
    assert out.pages == 1 and out.ocr_pages == 1
    assert {b.page for b in out.blocks} == {1} and all(b.source == "ocr" for b in out.blocks)
    assert "tariff" in _words(" ".join(b.text for b in out.blocks))


def test_multipage_tiff_pages_are_frames(tmp_path, tesseract):
    pages = [["First frame mentions tariffs."], ["Second frame mentions roaming."], ["Third frame mentions comments."]]
    out = parse_file(write(tmp_path, "m.tif", db.make_tiff(pages)), "image")
    assert out.pages == 3
    by_page = {p: _words(" ".join(b.text for b in out.blocks if b.page == p)) for p in (1, 2, 3)}
    assert "tariffs" in by_page[1] and "roaming" in by_page[2] and "comments" in by_page[3]


def test_blank_image_says_ocr_found_no_text(tmp_path, tesseract):
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "blank.png", db.make_blank_png()), "image")
    assert e.value.code == "ocr_empty"
    assert e.value.detail == "1 page(s)"
