"""Detection of Tesseract / LibreOffice: absent tools are a status with a reason, never a crash."""

from app.config import get_settings
from app.ingest import tools
from tests import fake_tools


def test_missing_tool_paths_report_unavailable_with_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", True)
    for status, reason in (
        (tools.ocr_status(""), "Tesseract not installed (set KB_TESSERACT_PATH)"),
        (tools.ocr_status(str(tmp_path / "nope.exe")), "Tesseract not installed (set KB_TESSERACT_PATH)"),
        (tools.libreoffice_status(""), "LibreOffice not installed (set KB_SOFFICE_PATH)"),
        (tools.libreoffice_status(str(tmp_path / "nope.exe")), "LibreOffice not installed (set KB_SOFFICE_PATH)"),
    ):
        assert status["available"] is False
        assert status["reason"] == reason
        assert status["version"] is None and status["langs"] == []
    assert tools.TESSERACT_MISSING == "Tesseract not installed (set KB_TESSERACT_PATH)"
    assert tools.LIBREOFFICE_MISSING == "LibreOffice not installed (set KB_SOFFICE_PATH)"


def test_a_path_that_is_not_the_tool_is_unavailable_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", True)
    junk = tmp_path / "tesseract.exe"
    junk.write_bytes(b"this is not an executable")
    for status in (tools.ocr_status(str(junk)), tools.libreoffice_status(str(junk))):
        assert status["available"] is False and status["reason"]


def test_tool_probe_is_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", True)
    calls: list[list[str]] = []

    def fake_probe(args):
        calls.append(args)
        if args[1] == "--list-langs":
            return 0, 'List of available languages in "x" (2):\neng\nfra\n'
        return 0, "tesseract 5.3.3\n leptonica-1.82.0\n" if "tess" in args[0] else "LibreOffice 24.8.4.2 abc\n"

    monkeypatch.setattr(tools, "_probe_cache", {})
    monkeypatch.setattr(tools, "_run_probe", fake_probe)
    tess = tmp_path / "tess.exe"
    tess.write_bytes(b"x")
    office = tmp_path / "soffice.exe"
    office.write_bytes(b"x")

    first = tools.ocr_status(str(tess))
    assert first["available"] and first["version"] == "5.3.3" and first["langs"] == ["eng", "fra"]
    n = len(calls)
    assert n == 2  # --version and --list-langs, once
    for _ in range(5):
        assert tools.ocr_status(str(tess)) == first
    assert len(calls) == n

    lo = tools.libreoffice_status(str(office))
    assert lo["available"] and lo["version"] == "24.8.4.2"
    n = len(calls)
    tools.libreoffice_status(str(office))
    tools.libreoffice_status(str(office))
    assert len(calls) == n


def test_probe_of_a_real_executable_parses_version_and_languages(tmp_path, monkeypatch):
    stub = fake_tools.fake_tesseract(tmp_path, langs=("eng", "osd"))
    soffice = fake_tools.fake_soffice(tmp_path)
    fake_tools.set_tool_paths(monkeypatch, tesseract=stub, soffice=soffice)
    s = get_settings()
    monkeypatch.setattr(s, "kb_ocr_langs", "eng+fra")
    st = tools.ocr_status()
    assert st["available"] and st["version"] == "5.9.9-stub"
    assert st["langs"] == ["eng", "osd"]
    assert st["usable_langs"] == ["eng"] and st["missing_langs"] == ["fra"]  # fra missing: eng only
    assert tools.ocr_langs() == "eng"
    assert tools.ocr_warnings() and "fra" in tools.ocr_warnings()[0]
    assert tools.ocr_available() and tools.libreoffice_available()
    assert tools.libreoffice_status()["version"] == "99.9.9.9"


def test_tesseract_with_none_of_the_configured_languages_is_unavailable(tmp_path, monkeypatch):
    stub = fake_tools.fake_tesseract(tmp_path, langs=("deu",))
    fake_tools.set_tool_paths(monkeypatch, tesseract=stub)
    st = tools.ocr_status()
    assert st["available"] is False and "none of the configured languages" in st["reason"]


def test_libreoffice_is_off_by_default_with_an_explicit_reason(tmp_path, monkeypatch):
    soffice = fake_tools.fake_soffice(tmp_path)
    fake_tools.set_tool_paths(monkeypatch, soffice=soffice)
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", False)
    assert get_settings().__class__.model_fields["kb_libreoffice_enabled"].default is False
    st = tools.libreoffice_status()
    assert st["available"] is False and not tools.libreoffice_available()
    assert "disabled" in st["reason"] and "KB_LIBREOFFICE_ENABLED=true" in st["reason"]
    assert "security-review-ingestion.md" in st["reason"]


def test_old_libreoffice_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_libreoffice_enabled", True)
    monkeypatch.setattr(tools, "_probe_cache", {})
    monkeypatch.setattr(tools, "_run_probe", lambda args: (0, "LibreOffice 24.8.3.2 abc\n"))
    office = tmp_path / "soffice.exe"
    office.write_bytes(b"x")
    st = tools.libreoffice_status(str(office))
    assert st["available"] is False and "too old" in st["reason"] and "24.8.4" in st["reason"]
    assert tools._version_tuple("25.2.0.3") >= tools.MIN_SOFFICE_VERSION
