"""Backend side of container mode: talk to the doctools service over a Unix socket.

Selected by ``KB_DOCTOOLS_SOCKET`` (docs/engineering/deploy-architecture.md 1.1/1.2). In this mode
the backend never starts the parse worker, Tesseract or LibreOffice; ``parse.parse_file``,
``parse.convert_legacy`` and ``tools.ocr_status`` / ``libreoffice_status`` delegate here.

Doctools is treated as untrusted, exactly like the local worker:

* parse output goes through ``parse._validate`` (schema, size and count caps) and is read with a
  hard byte cap, so a lying or runaway service cannot make us buffer without bound;
* converted bytes are capped and must ``detect_type`` as the requested format;
* error codes are accepted only from ``ALLOWED_CODES``; anything else becomes ``crashed``;
* the ``/v1/status`` answer is re-built field by field, never passed through.

Failure mapping (``ParseFailed`` codes, see ``pipeline.PERMANENT_FAILURES``):

* cannot connect, or ``503`` busy, after the retries -> ``doctools_unavailable`` / ``doctools_busy``.
  Neither is in PERMANENT_FAILURES, so the document is ``failed`` *retryable* and the next sync
  picks it up. Only connect errors and 503 are retried (nothing has been accepted yet);
* the read timed out -> ``timeout`` / ``conversion_timeout``, **never retried**: a hostile file
  that hung the parser is not run twice;
* the connection broke after the request was accepted, or any unexpected reply -> ``crashed``.

Document bytes, text, titles and URLs are never logged.
"""

import logging
import re
import threading
import time
from pathlib import Path

import httpx

from app.config import get_tool_settings
from app.ingest import filetype, parse
from app.ingest.parse import ParsedDocument, ParseFailed

log = logging.getLogger(__name__)

# Every code the parse/convert path can legitimately produce. Doctools may only use these.
ALLOWED_CODES = frozenset(
    {
        "needs_ocr", "encrypted", "malformed", "too_many_pages", "too_much_text", "too_large",
        "empty", "timeout", "crashed", "out_of_memory", "ocr_limit", "ocr_empty", "ocr_failed",
        "sandbox_unavailable", "parser_unavailable",
        "needs_libreoffice", "conversion_failed", "conversion_timeout",
    }
)
UNREACHABLE = "doctools unreachable"
FAILED_STATUS_TTL_S = 5.0  # a dead doctools is re-probed soon; a healthy answer uses the TTL
MAX_ERROR_BYTES = 16 * 1024
MAX_STATUS_BYTES = 64 * 1024
MAX_DETAIL_CHARS = 200
_LEGACY_TARGETS = ("docx", "xlsx", "pptx")
_LANG_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")

_lock = threading.Lock()
_client: httpx.Client | None = None
_client_key: str | None = None
_transport_factory = None  # tests: callable(socket_path) -> httpx.BaseTransport
_status_cache: tuple[float, dict] | None = None
_sleep = time.sleep
_monotonic = time.monotonic  # tests: a fake clock
_warned = False


def reset() -> None:
    """Forget the connection and the cached status (tests, config changes)."""
    global _client, _client_key, _status_cache, _warned
    with _lock:
        if _client is not None:
            _client.close()
        _client = _client_key = _status_cache = None
        _warned = False


def socket_path() -> str:
    return str(getattr(get_tool_settings(), "kb_doctools_socket", "") or "").strip()


def warn_if_local_tool_paths() -> None:
    """One WARNING when container mode is on but local tool paths are also set (they are ignored)."""
    global _warned
    s = get_tool_settings()
    if _warned or not socket_path():
        return
    _warned = True
    if s.kb_tesseract_path or s.kb_soffice_path:
        log.warning(
            "KB_DOCTOOLS_SOCKET is set: container mode. KB_TESSERACT_PATH and KB_SOFFICE_PATH "
            "are ignored; no local tool is ever started."
        )


def _get_client() -> httpx.Client:
    global _client, _client_key
    path = socket_path()
    with _lock:
        if _client is None or _client_key != path:
            if _client is not None:
                _client.close()
            transport = (
                _transport_factory(path) if _transport_factory else httpx.HTTPTransport(uds=path)
            )
            _client = httpx.Client(transport=transport, base_url="http://doctools")
            _client_key = path
        return _client


def _timeout(read_s: float) -> httpx.Timeout:
    s = get_tool_settings()
    return httpx.Timeout(
        connect=s.kb_doctools_connect_timeout_s, read=read_s, write=read_s, pool=read_s
    )


class _Reply:
    def __init__(self, status: int, body: bytes, overflow: bool) -> None:
        self.status, self.body, self.overflow = status, body, overflow


def _send(
    method: str,
    url: str,
    *,
    params: dict | None = None,
    path: Path | None = None,
    read_timeout_s: float,
    max_bytes: int,
    retries: int,
) -> _Reply:
    """One logical call. Retries (with backoff) ONLY when nothing was accepted: a connect error
    or a 503. Raises ParseFailed ``doctools_unavailable`` / ``doctools_busy`` when those run out,
    ``timeout`` after a read timeout (never retried), ``crashed`` if the connection breaks later."""
    client = _get_client()
    # Hard wall-clock cap for the WHOLE call (all retries). httpx's read timeout only measures the
    # gap between bytes, so a doctools that drips one byte at a time would never trip it. The cap
    # comes from OUR settings (callers pass min(reported, local) + margin), never from doctools.
    deadline = _monotonic() + read_timeout_s

    def check_deadline() -> None:
        if _monotonic() > deadline:
            raise ParseFailed("timeout", "doctools did not finish in time")

    headers = {"Content-Type": "application/octet-stream"}
    size = path.stat().st_size if path is not None else 0
    if path is not None:
        headers["Content-Length"] = str(size)

    def body():
        with open(path, "rb") as f:  # type: ignore[arg-type]
            while chunk := f.read(1 << 20):
                yield chunk

    last = "unreachable"
    for attempt in range(retries + 1):
        if attempt:
            _sleep(min(0.5 * 2 ** (attempt - 1), 4.0))
        check_deadline()
        try:
            with client.stream(
                method,
                url,
                params=params,
                content=body() if path is not None else None,
                headers=headers if path is not None else None,
                timeout=_timeout(read_timeout_s),
            ) as resp:
                if resp.status_code == 503:
                    last = "busy"
                    continue
                declared = resp.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > max_bytes:
                    return _Reply(resp.status_code, b"", True)
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    check_deadline()
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        return _Reply(resp.status_code, b"", True)
                check_deadline()
                return _Reply(resp.status_code, bytes(buf), False)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            last = "unreachable"
            continue
        except (httpx.ReadTimeout, httpx.WriteTimeout) as e:
            raise ParseFailed("timeout", "doctools did not answer in time") from e
        except httpx.TransportError as e:
            raise ParseFailed("crashed", f"doctools connection failed ({type(e).__name__})") from e
        except OSError as e:  # the local file could not be read
            raise ParseFailed("crashed", f"could not read file ({type(e).__name__})") from e
    if last == "busy":
        raise ParseFailed("doctools_busy", "doctools is busy; will retry on the next sync")
    raise ParseFailed("doctools_unavailable", f"{UNREACHABLE}; will retry on the next sync")


def _clean_detail(detail: object) -> str:
    if not isinstance(detail, str):
        return ""
    return re.sub(r"[^\x20-\x7e]", "", detail)[:MAX_DETAIL_CHARS]


def _error_from_reply(reply: _Reply) -> ParseFailed:
    """Map a non-200 reply to a ParseFailed with an allowed code."""
    if reply.status == 413:
        return ParseFailed("too_large", "file larger than the doctools limit")
    if reply.status == 422 and not reply.overflow and len(reply.body) <= MAX_ERROR_BYTES:
        try:
            data = httpx.Response(200, content=reply.body).json()
        except ValueError:
            data = None
        if isinstance(data, dict):
            code = data.get("code")
            if isinstance(code, str) and code in ALLOWED_CODES:
                return ParseFailed(code, _clean_detail(data.get("detail")))
    return ParseFailed("crashed", f"unexpected reply from doctools (HTTP {reply.status})")


def validate_output(raw: bytes) -> ParsedDocument:
    """``parse._validate`` plus the allowlist: a failure code doctools made up becomes ``crashed``."""
    try:
        return parse._validate(raw)
    except ParseFailed as e:
        if e.code in ALLOWED_CODES:
            raise
        raise ParseFailed("crashed", "doctools returned an unknown error code") from e


# --------------------------------------------------------------------------- status


def _unavailable(reason: str) -> dict:
    tool = {
        "available": False, "path": "doctools", "version": None, "langs": [], "reason": reason,
    }
    return {
        "ocr": {**tool, "usable_langs": [], "missing_langs": []},
        "libreoffice": dict(tool),
        "limits": {},
    }


def _num(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def _sanitize_tool(raw: object, *, ocr: bool) -> dict:
    d = raw if isinstance(raw, dict) else {}

    def langs(key: str) -> list[str]:
        v = d.get(key)
        if not isinstance(v, list):
            return []
        return [x for x in v[:64] if isinstance(x, str) and _LANG_RE.match(x)]

    version = d.get("version")
    reason = d.get("reason")
    tool = {
        "available": d.get("available") is True,
        "path": "doctools",
        "version": _clean_detail(version) if isinstance(version, str) else None,
        "langs": langs("langs"),
        "reason": _clean_detail(reason) if isinstance(reason, str) else None,
    }
    if ocr:
        tool["usable_langs"] = langs("usable_langs")
        tool["missing_langs"] = langs("missing_langs")
    return tool


def status() -> dict:
    """``{"ocr": ..., "libreoffice": ..., "limits": {...}}``, cached (KB_DOCTOOLS_STATUS_TTL_S).
    Never raises: an unreachable doctools is ``available: false, reason: "doctools unreachable"``."""
    global _status_cache
    s = get_tool_settings()
    now = time.monotonic()
    cached = _status_cache
    if cached and cached[0] > now:
        return cached[1]
    try:
        reply = _send(
            "GET", "/v1/status", read_timeout_s=10.0, max_bytes=MAX_STATUS_BYTES, retries=0
        )
        data = httpx.Response(200, content=reply.body).json()
        if reply.status != 200 or reply.overflow or not isinstance(data, dict):
            raise ValueError("bad status reply")
        limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
        result = {
            "ocr": _sanitize_tool(data.get("ocr"), ocr=True),
            "libreoffice": _sanitize_tool(data.get("libreoffice"), ocr=False),
            "limits": {
                k: v for k in (
                    "parse_timeout_s", "ocr_parse_timeout_s", "convert_timeout_s", "max_body_bytes"
                ) if (v := _num(limits.get(k))) is not None
            },
        }
        ttl = s.kb_doctools_status_ttl_s
    except (ParseFailed, ValueError):
        result, ttl = _unavailable(UNREACHABLE), min(FAILED_STATUS_TTL_S, s.kb_doctools_status_ttl_s)
    _status_cache = (now + ttl, result)
    return result


def _limit(name: str, fallback: float) -> float:
    """Doctools may report a SHORTER limit than ours, never a longer one (a compromised doctools
    cannot extend the deadline)."""
    return min(float(status()["limits"].get(name, fallback)), float(fallback))


# --------------------------------------------------------------------------- operations


def parse_raw(path: Path, kind: str) -> bytes:
    """POST the file to /v1/parse and return the raw (unvalidated) JSON body."""
    s = get_tool_settings()
    ocr_kind = kind in ("pdf", "image") and bool(status()["ocr"]["available"])
    base = (
        _limit("ocr_parse_timeout_s", s.kb_ocr_parse_timeout_s)
        if ocr_kind
        else _limit("parse_timeout_s", s.kb_parse_timeout_s)
    )
    cap = parse.MAX_OUTPUT_BYTES
    reply = _send(
        "POST", "/v1/parse", params={"kind": kind}, path=path,
        read_timeout_s=base + s.kb_doctools_timeout_margin_s,
        max_bytes=cap, retries=s.kb_doctools_retries,
    )
    if reply.status == 200:
        if reply.overflow:
            raise ParseFailed("malformed", "doctools output too large")
        return reply.body
    raise _error_from_reply(reply)


def convert(path: Path, target: str) -> bytes:
    """Convert a legacy/OpenDocument file via doctools. Same guarantees as the local
    ``convert_legacy``: size cap, and the bytes must be the requested type."""
    if target not in _LEGACY_TARGETS:
        raise ValueError(f"unsupported conversion target: {target}")
    s = get_tool_settings()
    base = _limit("convert_timeout_s", s.kb_convert_timeout_s)
    try:
        reply = _send(
            "POST", "/v1/convert", params={"target": target}, path=path,
            read_timeout_s=base + s.kb_doctools_timeout_margin_s,
            max_bytes=s.crtc_max_document_bytes, retries=s.kb_doctools_retries,
        )
    except ParseFailed as e:
        if e.code == "timeout":
            raise ParseFailed("conversion_timeout", "doctools conversion timed out") from e
        raise
    if reply.status != 200:
        raise _error_from_reply(reply)
    if reply.overflow:
        raise ParseFailed("conversion_failed", "converted file is too large")
    if filetype.detect_type(reply.body).type != target:
        raise ParseFailed("conversion_failed", f"output is not a {target} file")
    return reply.body
