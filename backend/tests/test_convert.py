"""Legacy .doc/.xls/.ppt and OpenDocument files via headless LibreOffice (parent-side sandbox).

[L] tests need the real LibreOffice and ``pytest.skip`` without it. The stub tests drive our own
sandbox/validation code (timeout, single-output check, type check) with a stand-in executable.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from app.ingest import filetype, tools
from app.ingest.parse import ParseFailed, convert_legacy, parse_legacy_file
from tests import doc_builders as db
from tests import fake_tools
from tests.fakes import make_docx

OLE = db.make_ole_stub("WordDocument")


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


@pytest.fixture
def libreoffice():
    st = tools.libreoffice_status()
    if not st["available"]:
        pytest.skip(tools.LIBREOFFICE_MISSING)
    return st["path"]


def lo_convert(soffice: str, src: Path, fmt: str, out_dir: Path) -> Path:
    """Use LibreOffice itself to make a legacy fixture (a fresh profile, like the product does)."""
    out_dir.mkdir()
    subprocess.run(
        [soffice, "--headless", "--norestore", "--nolockcheck", "--nodefault",
         f"-env:UserInstallation={(out_dir / 'profile').as_uri()}", "--convert-to", fmt,
         "--outdir", str(out_dir), str(src)],
        check=True, timeout=180, capture_output=True,
    )
    return next(p for p in out_dir.iterdir() if p.suffix == f".{fmt}")


# ----------------------------------------------------------------------------- tool absent


def test_missing_libreoffice_is_reported_not_crashed(tmp_path, monkeypatch):
    fake_tools.set_tool_paths(monkeypatch, soffice="")
    src = write(tmp_path, "a.doc", OLE)
    with pytest.raises(ParseFailed) as e:
        convert_legacy(src, "docx")
    assert e.value.code == "needs_libreoffice"
    assert tools.LIBREOFFICE_MISSING in str(e.value)
    with pytest.raises(ParseFailed) as e2:
        parse_legacy_file(src, "docx")
    assert e2.value.code == "needs_libreoffice"


def test_unknown_conversion_target_is_a_programming_error(tmp_path):
    with pytest.raises(ValueError):
        convert_legacy(write(tmp_path, "a.doc", OLE), "pdf")


# ----------------------------------------------------------------------------- stub soffice (our sandbox + checks)


def _stub(tmp_path, monkeypatch, **kw):
    stub = fake_tools.fake_soffice(tmp_path, **kw)
    fake_tools.set_tool_paths(monkeypatch, soffice=stub)


def test_stub_conversion_returns_the_single_checked_output(tmp_path, monkeypatch):
    docx = make_docx(["1. Converted paragraph of text."])
    _stub(tmp_path, monkeypatch, outputs=[("in.docx", docx)])
    assert convert_legacy(write(tmp_path, "a.doc", OLE), "docx") == docx
    out = parse_legacy_file(write(tmp_path, "b.doc", OLE), "docx")
    assert [b.text for b in out.blocks] == ["1. Converted paragraph of text."]


def test_stub_conversion_failures_have_distinct_codes(tmp_path, monkeypatch):
    src = write(tmp_path, "a.doc", OLE)
    docx = make_docx(["x"])
    cases = [
        ({"exit_code": 1}, "conversion_failed"),  # non-zero exit
        ({"outputs": []}, "conversion_failed"),  # no output
        ({"outputs": [("a.docx", docx), ("b.docx", docx)]}, "conversion_failed"),  # more than one output
        ({"outputs": [("in.docx", b"%PDF-1.7 not a docx")]}, "conversion_failed"),  # wrong type
        ({"outputs": [("in.docx", docx)], "sleep": 30}, "conversion_timeout"),  # hangs
    ]
    for kw, code in cases:
        _stub(tmp_path, monkeypatch, **kw)
        with pytest.raises(ParseFailed) as e:
            convert_legacy(src, "docx", timeout_s=2.0)
        assert e.value.code == code, (kw, e.value)


def test_stub_conversion_output_over_the_size_cap_is_refused(tmp_path, monkeypatch):
    from app.config import get_settings

    docx = make_docx(["x" * 5000])
    _stub(tmp_path, monkeypatch, outputs=[("in.docx", docx)])
    monkeypatch.setattr(get_settings(), "crtc_max_document_bytes", 100)
    with pytest.raises(ParseFailed) as e:
        convert_legacy(write(tmp_path, "a.doc", OLE), "docx")
    assert e.value.code == "conversion_failed" and "too large" in str(e.value)


def test_stub_conversion_leaves_no_temp_files_behind(tmp_path, monkeypatch):
    import tempfile

    before = {p.name for p in Path(tempfile.gettempdir()).glob("kbconv-*")}
    _stub(tmp_path, monkeypatch, outputs=[("in.docx", make_docx(["x"]))])
    convert_legacy(write(tmp_path, "a.doc", OLE), "docx")
    after = {p.name for p in Path(tempfile.gettempdir()).glob("kbconv-*")}
    assert after <= before


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job object kills the whole tree")
def test_stub_conversion_timeout_kills_the_process_tree(tmp_path, monkeypatch):
    import time

    _stub(tmp_path, monkeypatch, sleep=60)
    t = time.monotonic()
    with pytest.raises(ParseFailed) as e:
        convert_legacy(write(tmp_path, "a.doc", OLE), "docx", timeout_s=1.5)
    assert e.value.code == "conversion_timeout" and time.monotonic() - t < 30


# ----------------------------------------------------------------------------- [L] real LibreOffice


def test_legacy_doc_converts_and_parses(tmp_path, libreoffice):
    docx = write(tmp_path, "src.docx", db.make_numbered_docx())
    legacy = lo_convert(libreoffice, docx, "doc", tmp_path / "doc_out")
    data = legacy.read_bytes()
    assert filetype.detect_type(data).type == filetype.OLE
    assert filetype.ole_kind(data) == filetype.DOCX
    out = parse_legacy_file(legacy, "docx")
    joined = "\n".join(b.text for b in out.blocks)
    assert "First paragraph." in joined and "Third paragraph." in joined
    assert "Plain unnumbered paragraph." in joined


def test_legacy_xls_converts_with_sheet_rows(tmp_path, libreoffice):
    xlsx = write(tmp_path, "src.xlsx", db.make_xlsx_workbook({
        "Rates": [["Carrier", "Rate"], ["Rogers", "12"], ["Bell", "15"]],
        "Fees": [["Item", "Fee"], ["Setup", "5"]],
    }))
    legacy = lo_convert(libreoffice, xlsx, "xls", tmp_path / "xls_out")
    assert filetype.ole_kind(legacy.read_bytes()) == filetype.XLSX
    out = parse_legacy_file(legacy, "xlsx")
    rows = {(b.sheet, b.row): b.text for b in out.blocks}
    assert rows[("Rates", 2)] == "Rates row 2: Carrier: Rogers | Rate: 12"
    assert rows[("Fees", 2)] == "Fees row 2: Item: Setup | Fee: 5"


def test_real_libreoffice_made_legacy_files_convert_through_the_hardened_product_path(
    tmp_path, libreoffice
):
    """Regression guard: the source files are made by LibreOffice itself (not by our OOXML builders),
    so a failure here means the hardened profile / invocation broke conversion, not a fixture."""
    work = tmp_path / "lo"
    work.mkdir()
    txt = write(work, "src.txt", b"1. Alpha paragraph.\nBeta paragraph.\n")
    csv = write(work, "src.csv", b"Carrier,Rate\nRogers,12\nBell,15\n")
    docx = lo_convert(libreoffice, txt, "docx", tmp_path / "o1")
    xlsx = lo_convert(libreoffice, csv, "xlsx", tmp_path / "o2")
    doc = lo_convert(libreoffice, docx, "doc", tmp_path / "o3")
    xls = lo_convert(libreoffice, xlsx, "xls", tmp_path / "o4")
    assert filetype.ole_kind(doc.read_bytes()) == filetype.DOCX
    assert filetype.ole_kind(xls.read_bytes()) == filetype.XLSX
    joined = "\n".join(b.text for b in parse_legacy_file(doc, "docx").blocks)
    assert "Alpha paragraph." in joined and "Beta paragraph." in joined
    rows = {b.row: b.text for b in parse_legacy_file(xls, "xlsx").blocks}
    assert "Carrier: Rogers | Rate: 12" in rows[2] and "Carrier: Bell | Rate: 15" in rows[3]


def test_hardened_profile_is_written_before_launch(tmp_path, monkeypatch):
    """The stub records what was in the profile dir when it started."""
    from app.ingest import parse

    seen: dict = {}
    real = parse._run_sandboxed

    def spy(cmd, **kw):
        from urllib.parse import unquote, urlsplit
        from urllib.request import url2pathname

        uri = next(a for a in cmd if a.startswith("-env:UserInstallation=")).split("=", 1)[1]
        prof = Path(url2pathname(unquote(urlsplit(uri).path)))  # portable: file:///C:/x or file:///tmp/x
        xcu = prof / "user" / "registrymodifications.xcu"
        seen["text"] = xcu.read_text(encoding="utf-8") if xcu.exists() else None
        return real(cmd, **kw)

    monkeypatch.setattr(parse, "_run_sandboxed", spy)
    fake_tools.set_tool_paths(monkeypatch, soffice=fake_tools.fake_soffice(tmp_path, outputs=[]))
    with pytest.raises(ParseFailed):  # stub makes no output; we only care about the profile
        convert_legacy(write(tmp_path, "a.doc", OLE), "docx")
    text = seen["text"]
    assert text is not None
    for needle in ("MacroSecurityLevel", "DisableMacrosExecution", "BlockUntrustedRefererLinks",
                   "Office.Calc/Content/Update", "Office.Writer/Content/Update",
                   "OOXMLRecalcMode", "ODFRecalcMode"):
        assert needle in text, needle
    import xml.etree.ElementTree as ET

    ET.fromstring(text)  # well-formed


def test_disabled_libreoffice_ends_as_needs_libreoffice(tmp_path, monkeypatch):
    from app.config import get_settings

    fake_tools.set_tool_paths(monkeypatch, soffice=fake_tools.fake_soffice(tmp_path))
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", False)
    with pytest.raises(ParseFailed) as e:
        convert_legacy(write(tmp_path, "a.doc", OLE), "docx")
    assert e.value.code == "needs_libreoffice" and "disabled" in str(e.value)
