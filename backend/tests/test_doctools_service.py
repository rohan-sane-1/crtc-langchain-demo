"""The doctools service (app/doctools/main.py), driven in-process, and a full round trip with the
backend client wired to it. Local mode inside the service, as in the container."""

import json
import logging
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.doctools import main as dt
from app.ingest import doctools_client, parse, tools
from app.ingest.parse import ParseFailed


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setattr(dt, "_in_flight", 0)
    return TestClient(dt.app)


def test_healthz_and_status(svc):
    assert svc.get("/healthz").json() == {"ok": True}
    st = svc.get("/v1/status").json()
    assert set(st) == {"ocr", "libreoffice", "limits"}
    assert set(st["limits"]) == {
        "parse_timeout_s", "ocr_parse_timeout_s", "convert_timeout_s", "max_body_bytes"}
    assert st["libreoffice"]["available"] is False  # off by default (decision 002)


def test_parse_runs_the_real_worker(svc):
    r = svc.post("/v1/parse", params={"kind": "text"}, content=b"First paragraph.\n\nSecond one.")
    assert r.status_code == 200
    out = r.json()
    assert out["ok"] is True and [b["text"] for b in out["blocks"]] == [
        "First paragraph.", "Second one."]


def test_bad_kind_and_target_rejected(svc):
    assert svc.post("/v1/parse", params={"kind": "exe"}, content=b"x").status_code == 400
    assert svc.post("/v1/parse", content=b"x").status_code == 400
    assert svc.post("/v1/convert", params={"target": "pdf"}, content=b"x").status_code == 400


def test_body_over_cap_is_413(svc, monkeypatch):
    monkeypatch.setattr(get_settings(), "doctools_max_body_bytes", 10)
    r = svc.post("/v1/parse", params={"kind": "text"}, content=b"x" * 11)
    assert r.status_code == 413 and r.json()["code"] == "too_large"
    assert svc.post("/v1/parse", params={"kind": "text"}, content=b"x" * 10).status_code == 200


def test_busy_when_at_concurrency_limit(svc, monkeypatch):
    monkeypatch.setattr(dt, "_in_flight", get_settings().doctools_max_concurrency)
    r = svc.post("/v1/parse", params={"kind": "text"}, content=b"hello")
    assert r.status_code == 503 and r.json()["code"] == "busy"


def test_parse_failed_is_422_with_code(svc, monkeypatch):
    def boom(*a, **k):
        raise ParseFailed("timeout", "parser exceeded 1s")

    monkeypatch.setattr(parse, "_run_worker", boom)
    r = svc.post("/v1/parse", params={"kind": "pdf"}, content=b"%PDF")
    assert r.status_code == 422 and r.json() == {"code": "timeout", "detail": "parser exceeded 1s"}


def test_unexpected_error_is_500_without_details(svc, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret path /etc/shadow")

    monkeypatch.setattr(parse, "_run_worker", boom)
    r = svc.post("/v1/parse", params={"kind": "text"}, content=b"x")
    assert r.status_code == 500 and "shadow" not in r.text
    assert dt._in_flight == 0  # the slot is released on every path


def test_convert_disabled_is_422_needs_libreoffice(svc):
    r = svc.post("/v1/convert", params={"target": "docx"}, content=b"\xd0\xcf\x11\xe0")
    assert r.status_code == 422 and r.json()["code"] == "needs_libreoffice"


def test_logs_have_no_document_content(svc, caplog):
    with caplog.at_level(logging.INFO, logger="doctools"):
        svc.post("/v1/parse", params={"kind": "text"}, content=b"TOP SECRET PARAGRAPH TEXT")
    line = json.loads(caplog.records[-1].message)
    assert set(line) == {"op", "what", "bytes_in", "bytes_out", "ms", "outcome"}
    assert "SECRET" not in caplog.text and line["outcome"] == "ok"


def test_round_trip_backend_client_to_service(svc, monkeypatch, tmp_path):
    """Backend in container mode, doctools service behind it (in-process): same result as local."""

    def forward(request: httpx.Request) -> httpx.Response:
        r = svc.request(request.method, request.url.path, params=dict(request.url.params),
                        content=request.read())
        return httpx.Response(r.status_code, content=r.content, headers={
            "content-type": r.headers["content-type"]})

    monkeypatch.setattr(get_settings(), "kb_doctools_socket", "/run/doctools/doctools.sock")
    # Settings are process-wide here, but the real service has no socket setting (always local
    # mode): so only the test's main thread is "the backend"; the service runs in other threads.
    monkeypatch.setattr(
        tools, "container_mode", lambda: threading.current_thread() is threading.main_thread()
    )
    monkeypatch.setattr(doctools_client, "_transport_factory",
                        lambda _p: httpx.MockTransport(forward))
    doctools_client.reset()
    f = tmp_path / "a.txt"
    f.write_bytes(b"Alpha paragraph here.\n\nBeta paragraph here.")
    try:
        doc = parse.parse_file(f, "text")
        assert [b.text for b in doc.blocks] == ["Alpha paragraph here.", "Beta paragraph here."]
        with pytest.raises(ParseFailed) as e:  # LibreOffice off in the service
            parse.convert_legacy(f, "docx")
        assert e.value.code == "needs_libreoffice"
    finally:
        doctools_client.reset()
