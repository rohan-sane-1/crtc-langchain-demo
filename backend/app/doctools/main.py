"""Doctools service: the internal API that runs the parse worker, Tesseract and LibreOffice.

Runs in the no-network ``doctools`` container (docs/engineering/deploy-architecture.md 1.1):

    uvicorn app.doctools.main:app --uds /run/doctools/doctools.sock

It imports nothing that needs a secret or the database: only ``ToolSettings`` and the parse/tools
modules (local mode, because ``ToolSettings`` has no ``KB_DOCTOOLS_SOCKET``). Access control is
the shared socket volume; there is no network path to it.

* ``GET  /healthz``           liveness only, no probes
* ``GET  /v1/status``         tool status and the limits the backend derives its timeouts from
* ``POST /v1/parse?kind=``    raw bytes -> the worker's JSON verbatim (the backend validates it)
* ``POST /v1/convert?target=`` raw bytes -> converted bytes

Failures are ``422 {"code","detail"}`` (a ``ParseFailed`` code), ``413`` (body over the cap) or
``503 {"code":"busy"}`` (concurrency cap; never queued). One JSON log line per request with the
kind/target, byte counts, duration and outcome. Document content and names are never logged.
"""

import asyncio
import json
import logging
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.config import get_tool_settings, use_tool_settings_only
from app.ingest import filetype, parse, tools
from app.ingest.parse import ParseFailed

log = logging.getLogger("doctools")

PARSE_KINDS = frozenset(filetype.PARSEABLE)
CONVERT_TARGETS = frozenset({"docx", "xlsx", "pptx"})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    use_tool_settings_only()
    yield


app = FastAPI(title="doctools", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
_in_flight = 0


def _log(op: str, what: str, bytes_in: int, bytes_out: int, started: float, outcome: str) -> None:
    log.info(
        json.dumps(
            {
                "op": op, "what": what, "bytes_in": bytes_in, "bytes_out": bytes_out,
                "ms": int((time.monotonic() - started) * 1000), "outcome": outcome,
            }
        )
    )


def _error(status: int, code: str, detail: str = "") -> JSONResponse:
    return JSONResponse({"code": code, "detail": detail}, status_code=status)


class _TooLarge(Exception):
    pass


async def _save_body(request: Request, dest: Path, cap: int) -> int:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > cap:
        raise _TooLarge
    total = 0
    f = await asyncio.to_thread(open, dest, "wb")
    try:
        async for chunk in request.stream():
            total += len(chunk)
            if total > cap:
                raise _TooLarge
            await asyncio.to_thread(f.write, chunk)
    finally:
        f.close()
    return total


async def _handle(request: Request, op: str, what: str, work) -> Response:
    """Shared envelope: concurrency cap, body cap, temp dir, error mapping, logging."""
    global _in_flight
    s = get_tool_settings()
    started = time.monotonic()
    if _in_flight >= s.doctools_max_concurrency:
        _log(op, what, 0, 0, started, "busy")
        return _error(503, "busy", "doctools is at its concurrency limit")
    _in_flight += 1
    try:
        with tempfile.TemporaryDirectory(prefix="doctools-") as tmp:
            src = Path(tmp) / "input.bin"
            try:
                n_in = await _save_body(request, src, s.doctools_body_cap)
            except _TooLarge:
                _log(op, what, 0, 0, started, "too_large")
                return _error(413, "too_large", "body over the doctools limit")
            try:
                out = await asyncio.to_thread(work, src)
            except ParseFailed as e:
                _log(op, what, n_in, 0, started, e.code)
                return _error(422, e.code, e.detail)
            except Exception as e:  # noqa: BLE001 - never leak details; the type is enough
                _log(op, what, n_in, 0, started, f"error:{type(e).__name__}")
                return _error(500, "crashed", "internal error")
            _log(op, what, n_in, len(out), started, "ok")
            return Response(
                out,
                media_type="application/json" if op == "parse" else "application/octet-stream",
            )
    finally:
        _in_flight -= 1


@app.get("/healthz")
async def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.get("/v1/status")
async def v1_status() -> dict:
    s = get_tool_settings()
    ocr, office = await asyncio.gather(
        asyncio.to_thread(tools.ocr_status), asyncio.to_thread(tools.libreoffice_status)
    )
    return {
        "ocr": ocr,
        "libreoffice": office,
        "limits": {
            "parse_timeout_s": s.kb_parse_timeout_s,
            "ocr_parse_timeout_s": s.kb_ocr_parse_timeout_s,
            "convert_timeout_s": s.kb_convert_timeout_s,
            "max_body_bytes": s.doctools_body_cap,
        },
    }


@app.post("/v1/parse")
async def v1_parse(request: Request, kind: str = "") -> Response:
    if kind not in PARSE_KINDS:
        return _error(400, "bad_request", "unsupported kind")

    def work(src: Path) -> bytes:
        s = get_tool_settings()
        return parse._run_worker(
            kind, src, parse.parse_timeout_for(kind), s.kb_parse_memory_mb, parse.WORKER_SCRIPT
        )

    return await _handle(request, "parse", kind, work)


@app.post("/v1/convert")
async def v1_convert(request: Request, target: str = "") -> Response:
    if target not in CONVERT_TARGETS:
        return _error(400, "bad_request", "unsupported target")
    return await _handle(
        request, "convert", target, lambda src: parse.convert_legacy(src, target)
    )
