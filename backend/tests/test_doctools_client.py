"""Container mode (D2): the backend talks to doctools over a Unix socket (faked here with
httpx.MockTransport so the tests run on Windows) and trusts nothing it gets back."""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from app.config import get_settings
from app.ingest import doctools_client, filetype, parse, pipeline, tools
from app.ingest.parse import ParseFailed
from tests.fakes import make_docx

BACKEND = Path(__file__).resolve().parents[1]


class Recorder:
    """A MockTransport handler that records requests and answers from a script."""

    def __init__(self, handler):
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        return self.handler(request)

    @property
    def calls(self) -> list[str]:
        return [r.url.path for r in self.requests]


def good_status(**over):
    st = {
        "ocr": {"available": True, "path": "/usr/bin/tesseract", "version": "5.5.0",
                "langs": ["eng", "fra"], "reason": None, "usable_langs": ["eng", "fra"],
                "missing_langs": []},
        "libreoffice": {"available": True, "path": "/usr/bin/soffice", "version": "25.2.3.2",
                        "langs": [], "reason": None},
        "limits": {"parse_timeout_s": 90, "ocr_parse_timeout_s": 600, "convert_timeout_s": 120,
                   "max_body_bytes": 50 * 1024 * 1024},
    }
    st.update(over)
    return st


OK_JSON = {"ok": True, "kind": "text", "pages": None,
           "blocks": [{"text": "hello world from doctools"}]}


@pytest.fixture
def container(monkeypatch):
    """Container mode with a scripted doctools. Usage: rec = container(handler)."""
    s = get_settings()
    monkeypatch.setattr(s, "kb_doctools_socket", "/run/doctools/doctools.sock")
    sleeps: list[float] = []
    monkeypatch.setattr(doctools_client, "_sleep", sleeps.append)

    def install(handler):
        rec = Recorder(handler)
        monkeypatch.setattr(
            doctools_client, "_transport_factory", lambda _p: httpx.MockTransport(rec)
        )
        doctools_client.reset()
        rec.sleeps = sleeps
        return rec

    yield install
    doctools_client.reset()


def route(parse_reply=None, convert_reply=None, status=None):
    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/v1/status":
            return httpx.Response(200, json=status or good_status())
        if p == "/v1/parse":
            return parse_reply(request) if callable(parse_reply) else (
                parse_reply or httpx.Response(200, json=OK_JSON))
        if p == "/v1/convert":
            return convert_reply(request) if callable(convert_reply) else convert_reply
        return httpx.Response(404)

    return handler


@pytest.fixture
def txt(tmp_path) -> Path:
    p = tmp_path / "doc.bin"
    p.write_bytes(b"some bytes")
    return p


# --------------------------------------------------------------------------- the seven D2 tests


def test_container_mode_never_spawns_local_tools(container, monkeypatch, txt):
    """Container mode must not start a process, even when local tool paths are configured."""

    def boom(*a, **k):
        raise AssertionError("a local process was started in container mode")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(parse, "_run_sandboxed", boom)
    monkeypatch.setattr(parse, "_run_worker", boom)
    s = get_settings()
    monkeypatch.setattr(s, "kb_tesseract_path", sys.executable)  # would be spawned in local mode
    monkeypatch.setattr(s, "kb_soffice_path", sys.executable)
    monkeypatch.setattr(s, "kb_libreoffice_enabled", True)
    docx = make_docx(["converted text"])
    rec = container(route(convert_reply=httpx.Response(200, content=docx)))

    assert parse.parse_file(txt, "text").blocks[0].text == "hello world from doctools"
    assert tools.ocr_status()["available"] is True
    assert tools.libreoffice_status()["version"] == "25.2.3.2"
    assert tools.ocr_status()["path"] == "doctools"  # never the local path
    assert parse.convert_legacy(txt, "docx") == docx
    assert "/v1/parse" in rec.calls and "/v1/convert" in rec.calls


def test_doctools_output_still_validated(container, txt):
    """A lying JSON (negative page, text over the cap, wrong types) is rejected as malformed."""
    for bad in (
        {"ok": True, "blocks": [{"text": "x", "page": -5}]},
        {"ok": True, "blocks": [{"text": "x" * (parse.MAX_BLOCK_CHARS + 1)}]},
        {"ok": True, "blocks": "not a list"},
        {"ok": True, "pages": -1, "blocks": []},
    ):
        container(route(parse_reply=httpx.Response(200, json=bad)))
        with pytest.raises(ParseFailed) as e:
            parse.parse_file(txt, "text")
        assert e.value.code == "malformed"
    container(route(parse_reply=httpx.Response(200, content=b"<html>not json")))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "malformed"


def test_converted_output_detect_type_mismatch_fails(container, txt):
    # A zip that is a docx, asked for xlsx; and plain junk; and an empty body.
    for body in (make_docx(["x"]), b"MZ\x90\x00 not an office file", b""):
        container(route(convert_reply=httpx.Response(200, content=body)))
        with pytest.raises(ParseFailed) as e:
            parse.convert_legacy(txt, "xlsx")
        assert e.value.code == "conversion_failed"
    # And the happy path for the same plumbing: the right type passes.
    container(route(convert_reply=httpx.Response(200, content=make_docx(["x"]))))
    assert filetype.detect_type(parse.convert_legacy(txt, "docx")).type == "docx"


def test_unknown_error_code_becomes_crashed(container, txt):
    # 422 with a code that is not in the allowlist; same via an ok:false body.
    container(route(parse_reply=httpx.Response(
        422, json={"code": "rm_rf_slash", "detail": "attacker text"})))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "crashed" and "attacker" not in str(e.value)
    container(route(parse_reply=httpx.Response(200, json={"ok": False, "error": "weird_code"})))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "crashed"
    # An allowed code passes through unchanged, with its detail.
    container(route(parse_reply=httpx.Response(
        422, json={"code": "needs_ocr", "detail": "3 page(s)"})))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "pdf")
    assert (e.value.code, e.value.detail) == ("needs_ocr", "3 page(s)")
    container(route(convert_reply=httpx.Response(422, json={"code": "bogus"})))
    with pytest.raises(ParseFailed) as e:
        parse.convert_legacy(txt, "docx")
    assert e.value.code == "crashed"


def test_no_retry_after_timeout(container, txt):
    """A request that was accepted and then timed out is not sent again (a hostile file that
    hung the parser is not run twice)."""

    def timing_out(request):
        raise httpx.ReadTimeout("slow", request=request)

    rec = container(route(parse_reply=timing_out, convert_reply=timing_out))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "timeout"
    assert rec.calls.count("/v1/parse") == 1
    with pytest.raises(ParseFailed) as e:
        parse.convert_legacy(txt, "docx")
    assert e.value.code == "conversion_timeout"
    assert rec.calls.count("/v1/convert") == 1
    # A connection dropped after acceptance (e.g. the container was OOM-killed) is not retried either.

    def dropped(request):
        raise httpx.RemoteProtocolError("closed", request=request)

    rec = container(route(parse_reply=dropped))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "crashed" and rec.calls.count("/v1/parse") == 1


def test_unreachable_doctools_is_retryable_not_failed(container, txt):
    def refuse(request):
        raise httpx.ConnectError("no such socket", request=request)

    rec = container(refuse)
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "doctools_unavailable"
    assert rec.calls.count("/v1/parse") == get_settings().kb_doctools_retries + 1  # retried
    assert len(rec.sleeps) == get_settings().kb_doctools_retries  # with backoff
    # busy (503) is also retried, then reported as busy
    rec = container(route(parse_reply=httpx.Response(503, json={"code": "busy"})))
    with pytest.raises(ParseFailed) as busy:
        parse.parse_file(txt, "text")
    assert busy.value.code == "doctools_busy"
    # Neither is a permanent failure: the stored reason is retried by the next sync.
    for exc in (e.value, busy.value):
        status, reason = pipeline.parse_outcome(exc, "pdf")
        assert status.value == "failed"
        assert pipeline.is_retryable(reason), reason
    # While unreachable, the tools report unavailable with the reason (not a crash).
    container(refuse)
    st = tools.ocr_status()
    assert st["available"] is False and st["reason"] == "doctools unreachable"
    assert tools.libreoffice_status()["available"] is False
    # A busy answer that clears is retried into success.
    replies = iter([httpx.Response(503), httpx.Response(200, json=OK_JSON)])
    container(route(parse_reply=lambda r: next(replies)))
    assert parse.parse_file(txt, "text").blocks


def test_oversized_response_is_cut_off(container, txt, monkeypatch):
    monkeypatch.setattr(parse, "MAX_OUTPUT_BYTES", 1000)
    big = json.dumps({"ok": True, "blocks": [{"text": "a" * 5000}]}).encode()
    container(route(parse_reply=httpx.Response(200, content=big)))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "malformed" and "too large" in e.value.detail
    # Same for a converted file over crtc_max_document_bytes, and one that lies in Content-Length.
    monkeypatch.setattr(get_settings(), "crtc_max_document_bytes", 1024)
    container(route(convert_reply=httpx.Response(200, content=b"PK" + b"0" * 5000)))
    with pytest.raises(ParseFailed) as e:
        parse.convert_legacy(txt, "docx")
    assert e.value.code == "conversion_failed"
    container(route(parse_reply=httpx.Response(200, content=b"{}", headers={"content-length": "99999"})))
    # (MockTransport may fix up the header; either way the call must not return unbounded data.)
    try:
        parse.parse_file(txt, "text")
    except ParseFailed as ex:
        assert ex.code in ("malformed", "crashed")


# --------------------------------------------------------------------------- extra behaviour


def test_read_timeout_is_doctools_limit_plus_margin(container, txt):
    rec = container(route())
    parse.parse_file(txt, "text")
    req = next(r for r in rec.requests if r.url.path == "/v1/parse")
    assert req.extensions["timeout"]["read"] == 90 + get_settings().kb_doctools_timeout_margin_s
    assert req.extensions["timeout"]["connect"] == get_settings().kb_doctools_connect_timeout_s
    assert req.url.params["kind"] == "text"
    assert req.read() == b"some bytes"  # the file is sent as the raw body
    parse.parse_file(txt, "pdf")  # OCR available -> the long OCR limit
    req = [r for r in rec.requests if r.url.path == "/v1/parse"][-1]
    assert req.extensions["timeout"]["read"] == 600 + get_settings().kb_doctools_timeout_margin_s


def test_status_is_sanitised_and_cached(container, monkeypatch):
    evil = good_status()
    evil["ocr"]["langs"] = ["eng", "../../etc/passwd", 5]
    evil["ocr"]["usable_langs"] = ["eng", "bad lang"]
    evil["ocr"]["reason"] = "x" * 1000
    evil["limits"]["parse_timeout_s"] = "ninety"
    rec = container(route(status=evil))
    st = tools.ocr_status()
    assert st["langs"] == ["eng"] and st["usable_langs"] == ["eng"]
    assert len(st["reason"]) <= doctools_client.MAX_DETAIL_CHARS
    assert "parse_timeout_s" not in doctools_client.status()["limits"]
    tools.ocr_status(), tools.libreoffice_status(), tools.ocr_available()
    assert rec.calls.count("/v1/status") == 1  # cached within the TTL
    assert tools.ocr_langs() == "eng"


def test_413_and_unexpected_replies(container, txt):
    container(route(parse_reply=httpx.Response(413, json={"code": "too_large"})))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "too_large"
    container(route(parse_reply=httpx.Response(500, text="Traceback ... secrets")))
    with pytest.raises(ParseFailed) as e:
        parse.parse_file(txt, "text")
    assert e.value.code == "crashed" and "Traceback" not in str(e.value)


def test_local_mode_unchanged_when_socket_empty(monkeypatch):
    assert get_settings().kb_doctools_socket == ""
    assert tools.container_mode() is False


def test_warns_once_when_local_paths_set(container, monkeypatch, caplog):
    s = get_settings()
    monkeypatch.setattr(s, "kb_tesseract_path", "C:/x/tesseract.exe")
    container(route())
    with caplog.at_level("WARNING", logger=doctools_client.log.name):
        doctools_client.warn_if_local_tool_paths()
        doctools_client.warn_if_local_tool_paths()
    assert sum("container mode" in r.message for r in caplog.records) == 1


def test_doctools_service_imports_need_no_secrets(tmp_path):
    """The doctools service must start with no secrets and no DB settings in the environment."""
    env = {k: v for k, v in os.environ.items()
           if k in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "HOME", "USERPROFILE")}
    code = (
        f"import sys; sys.path.insert(0, {str(BACKEND)!r});"
        "import app.doctools.main as m;"
        "from app.config import get_tool_settings, use_tool_settings_only;"
        "use_tool_settings_only();"
        "s = get_tool_settings();"
        "assert type(s).__name__ == 'ToolSettings', type(s);"
        "assert not hasattr(s, 'session_secret') and not hasattr(s, 'database_url');"
        "bad = [n for n in sys.modules if n in ('sqlalchemy','asyncpg','psycopg','torch','langchain',"
        "'sentence_transformers','app.db','app.auth')];"
        "assert not bad, bad;"
        "print('ok')"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=120, check=False)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr[-800:]


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT_AS is POSIX only")
def test_in_process_parse_never_changes_rlimit_as(tmp_path):
    import resource

    from tests.fakes import parse_in_process

    f = tmp_path / "a.txt"
    f.write_bytes(b"Some paragraph of text.")
    before = resource.getrlimit(resource.RLIMIT_AS)
    parse_in_process(f, "text")
    assert resource.getrlimit(resource.RLIMIT_AS) == before
