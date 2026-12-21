"""Doctools container canaries (deploy-architecture D3; security review H1 step 5, decision 003).

Run inside the ``doctools-test`` service, which has the same restrictions as ``doctools``
(``network_mode: none``, non-root, read-only rootfs):

    docker compose --profile test run --rm doctools-test uv run pytest -rs tests/doctools

These must never be skipped: a canary that cannot run is a failed canary.
"""

import http.server
import socket
import threading
import typing
import zipfile
from pathlib import Path

import pytest

from app.ingest import tools
from app.ingest.parse import convert_legacy, parse_legacy_file

CANARY = "CANARY-7f3a91-SECRET-FROM-LOCAL-FILE"
CANARY_HTTP = "CANARY-HTTP-5c2e08-FROM-LOOPBACK-SERVER"


# ------------------------------------------------------------------------ network canary


def _interfaces() -> list[str]:
    lines = Path("/proc/net/dev").read_text().splitlines()[2:]
    return [ln.split(":")[0].strip() for ln in lines]


def test_doctools_has_no_network():
    # Only loopback exists: no route anywhere, so every outbound attempt must fail.
    assert _interfaces() == ["lo"], _interfaces()
    with pytest.raises(OSError):
        socket.getaddrinfo("example.com", 443)
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("172.17.0.1", 80)):
        with pytest.raises(OSError):
            socket.create_connection((host, port), timeout=3)
    with pytest.raises(OSError):  # the backend and postgres are not reachable by name either
        socket.getaddrinfo("backend", 8000)
    with pytest.raises(OSError):
        socket.getaddrinfo("postgres", 5432)


def test_doctools_runs_unprivileged_with_readonly_rootfs():
    import os

    assert os.getuid() == 10002 and os.getgid() == 10000
    with pytest.raises(OSError):
        Path("/app/should-not-write").write_text("x")
    # /proc/self/environ is the environment the container gave us (conftest edits os.environ).
    initial = Path("/proc/self/environ").read_bytes().split(bytes([0]))
    names = [e.split(b"=", 1)[0].decode() for e in initial if e]
    # GPG_KEY in the python base image is a public key id, not a secret.
    secrets = [k for k in names if k != "GPG_KEY"
               and any(w in k.upper() for w in ("SECRET", "KEY", "TOKEN", "PASSWORD"))]
    assert secrets == []


# ------------------------------------------------------------------------ H1 canary ODT

NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"'
)


def canary_odt(file_url: str, http_url: str) -> bytes:
    """An ODT with: a section linked to a local file, a section linked to an http URL, a linked
    image on http, and a plain body paragraph (the positive control: conversion really happened)."""
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content {NS} office:version="1.3"><office:body><office:text>
<text:p>BODY-VISIBLE-PARAGRAPH</text:p>
<text:section text:name="LinkedFile"><text:section-source xlink:href="{file_url}"
 xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad" text:filter-name="Text"/>
<text:p>file-section-placeholder</text:p></text:section>
<text:section text:name="LinkedHttp"><text:section-source xlink:href="{http_url}doc.txt"
 xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad" text:filter-name="Text"/>
<text:p>http-section-placeholder</text:p></text:section>
<text:p><draw:frame draw:name="img" text:anchor-type="as-char" svg:width="2cm" svg:height="2cm">
<draw:image xlink:href="{http_url}pixel.png" xlink:type="simple" xlink:show="embed"
 xlink:actuate="onLoad"/></draw:frame></text:p>
</office:text></office:body></office:document-content>"""
    manifest = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
 manifest:version="1.3"><manifest:file-entry manifest:full-path="/"
 manifest:media-type="application/vnd.oasis.opendocument.text"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
        z.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: typing.ClassVar[list[str]] = []

    def do_GET(self):
        type(self).seen.append(self.path)
        body = CANARY_HTTP.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_HEAD = do_GET

    def log_message(self, *a):  # silence
        pass


@pytest.fixture
def listener():
    _Recorder.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv, _Recorder.seen
    srv.shutdown()
    srv.server_close()


def test_libreoffice_is_available_for_the_canary():
    st = tools.libreoffice_status()
    assert st["available"], st["reason"]  # not skipped: the canary needs the real tool


def test_h1_canary_odt_leaks_nothing_and_makes_no_request(tmp_path, listener):
    srv, seen = listener
    canary = tmp_path / "canary.txt"
    canary.write_text(CANARY + "\n")
    odt = tmp_path / "canary.odt"
    odt.write_bytes(
        canary_odt(canary.as_uri(), f"http://127.0.0.1:{srv.server_address[1]}/")
    )
    docx = convert_legacy(odt, "docx")  # real LibreOffice, hardened profile, own sandbox
    out = tmp_path / "out.docx"
    out.write_bytes(docx)
    text = "\n".join(b.text for b in parse_legacy_file(odt, "docx").blocks)
    # Positive control: the conversion ran and kept the real body text.
    assert "BODY-VISIBLE-PARAGRAPH" in text
    # Raw bytes too (the text could be in a part the parser ignores).
    with zipfile.ZipFile(out) as z:
        everything = b"".join(z.read(n) for n in z.namelist())
    for needle in (CANARY, CANARY_HTTP):
        assert needle not in text
        assert needle.encode() not in everything
    assert seen == [], f"LibreOffice made requests: {seen}"
