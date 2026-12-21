"""Safe document parsing: run the extractor in a separate, constrained process.

A hostile or broken file can hang, crash or exhaust memory in the parser. That must cost us
exactly one document, so each parse runs ``parse_worker.py`` in its own interpreter
(``python -I``) with:

* a wall-clock timeout (the process tree is killed on expiry),
* a memory limit: a Windows **Job object** (process + job memory limit, active-process limit,
  kill-on-close) here, ``RLIMIT_AS`` set inside the worker on POSIX,
* a scrubbed environment, an empty working directory and no inherited stdin,
* a bounded, schema-validated JSON result (the worker itself is treated as untrusted).

``ParseFailed.code`` is a stable machine-readable reason (``timeout``, ``crashed``,
``needs_ocr``, ``encrypted``, ``malformed``, ...). Document text is never logged.

Known limitation (Windows): the Job object limits committed memory, so a parser that tries
to allocate past the limit gets an allocation failure/crash (reported as ``crashed`` or
``out_of_memory``) rather than a graceful message. It does not limit CPU beyond the timeout
or disk writes (the worker never writes).
"""

import asyncio
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import get_tool_settings
from app.ingest import filetype, tools
from app.ingest.chunk import Block

log = logging.getLogger(__name__)

WORKER_SCRIPT = Path(__file__).with_name("parse_worker.py")
MAX_OUTPUT_BYTES = 64 * 1024 * 1024
MAX_BLOCKS = 200_000
MAX_BLOCK_CHARS = 2_000_000


class ParseFailed(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


class _WorkerBlock(BaseModel):
    model_config = ConfigDict(extra="ignore")
    page: int | None = Field(default=None, ge=1, le=100_000)
    text: str = Field(max_length=MAX_BLOCK_CHARS)
    page_end: int | None = Field(default=None, ge=1, le=100_000)
    y0: float | None = Field(default=None, ge=0, le=1)
    y1: float | None = Field(default=None, ge=0, le=1)
    sheet: str | None = Field(default=None, max_length=200)
    row: int | None = Field(default=None, ge=1, le=10_000_000)
    slide: bool = False
    source: Literal["text", "ocr"] = "text"
    ocr_confidence: float | None = Field(default=None, ge=0, le=100)


class _WorkerResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool
    error: str | None = Field(default=None, max_length=64)
    affected: int = Field(default=0, ge=0, le=1_000_000)  # failures only: pages the code is about
    kind: str | None = None
    pages: int | None = Field(default=None, ge=0, le=1_000_000)
    pages_without_text: int = Field(default=0, ge=0, le=1_000_000)
    ocr_pages: int = Field(default=0, ge=0, le=1_000_000)
    pages_needing_ocr: int = Field(default=0, ge=0, le=1_000_000)
    ocr_confidence: float | None = Field(default=None, ge=0, le=100)
    notes: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=20)
    blocks: list[_WorkerBlock] = Field(default_factory=list, max_length=MAX_BLOCKS)


@dataclass(frozen=True)
class ParsedDocument:
    blocks: list[Block]
    pages: int | None
    pages_without_text: int
    ocr_pages: int = 0
    pages_needing_ocr: int = 0
    ocr_confidence: float | None = None
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- Windows Job object


class _WindowsJob:
    """Job object: memory limit, at most a few processes, everything killed when closed."""

    def __init__(self, memory_mb: int, active_processes: int = 6) -> None:
        import ctypes
        from ctypes import wintypes

        self._ct = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32 = k32

        class BASIC(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class EXT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BASIC),
                ("IoInfo", IO),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        ACTIVE_PROCESS, PROCESS_MEMORY, JOB_MEMORY, KILL_ON_CLOSE = 0x8, 0x100, 0x200, 0x2000
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        self._job = k32.CreateJobObjectW(None, None)
        if not self._job:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = EXT()
        info.BasicLimitInformation.LimitFlags = (
            ACTIVE_PROCESS | PROCESS_MEMORY | JOB_MEMORY | KILL_ON_CLOSE
        )
        # parse worker: venv launcher + interpreter + tesseract (+ slack); LibreOffice: 8
        info.BasicLimitInformation.ActiveProcessLimit = active_processes
        info.ProcessMemoryLimit = memory_mb * 1024 * 1024
        info.JobMemoryLimit = memory_mb * 1024 * 1024
        # 9 = JobObjectExtendedLimitInformation
        if not k32.SetInformationJobObject(self._job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            err = ctypes.get_last_error()
            k32.CloseHandle(self._job)
            raise OSError(err, "SetInformationJobObject failed")

    def assign(self, process_handle: int) -> None:
        if not self._k32.AssignProcessToJobObject(self._job, int(process_handle)):
            raise OSError(self._ct.get_last_error(), "AssignProcessToJobObject failed")

    def terminate(self) -> None:
        self._k32.TerminateJobObject(self._job, 1)

    def close(self) -> None:
        if self._job:
            self._k32.CloseHandle(self._job)
            self._job = None


def _resume_windows_process(handle: int) -> None:
    import ctypes

    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    ntdll.NtResumeProcess(int(handle))


def _scrubbed_env(memory_mb: int, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "KB_PARSE_MEMORY_MB": str(memory_mb),
    }
    for key in ("SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "PATH", "LANG"):
        if key in os.environ:
            env[key] = os.environ[key]
    env.update(extra or {})
    return env


def _worker_env(kind: str, memory_mb: int) -> dict[str, str]:
    """The KB_* settings the worker needs (its environment is scrubbed, so they are explicit)."""
    s = get_tool_settings()
    extra = {
        "KB_XLSX_MAX_ROWS": str(s.kb_xlsx_max_rows),
        "KB_OCR_MIN_PAGE_CHARS": str(s.kb_ocr_min_page_chars),
        "KB_OCR_PAGE_TIMEOUT_S": str(s.kb_ocr_page_timeout_s),
        "KB_OCR_PARSE_TIMEOUT_S": str(s.kb_ocr_parse_timeout_s),
        "KB_OCR_MAX_PAGES": str(s.kb_ocr_max_pages),
    }
    if kind in ("pdf", "image"):
        st = tools.ocr_status()
        if st["available"]:
            extra["KB_TESSERACT_PATH"] = st["path"]
            extra["KB_OCR_LANGS"] = "+".join(st["usable_langs"])
    return _scrubbed_env(memory_mb, extra)


def _kill_tree(proc: subprocess.Popen, job: "_WindowsJob | None") -> None:
    if job is not None:
        job.terminate()
    elif sys.platform != "win32":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    proc.kill()


def _run_sandboxed(
    cmd: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    timeout_s: float,
    memory_mb: int,
    active_processes: int,
    capture_stdout: bool = True,
    posix_rlimit_mb: int = 0,
) -> tuple[int, bytes]:
    """Blocking. Runs ``cmd`` in the sandbox (Windows Job object / POSIX process group with an
    optional RLIMIT_AS), kills the whole process tree on timeout. Returns (exit code, stdout).
    Raises ParseFailed: ``sandbox_unavailable``, ``crashed`` (could not start), ``timeout``."""
    is_windows = sys.platform == "win32"
    job: _WindowsJob | None = None
    flags = 0
    preexec = None
    if is_windows:
        # CREATE_SUSPENDED: the process must be in the Job before it runs a single instruction.
        flags = subprocess.CREATE_NO_WINDOW | 0x00000004
        try:
            job = _WindowsJob(memory_mb, active_processes)
        except OSError as e:  # fail closed: do not parse unconstrained
            raise ParseFailed("sandbox_unavailable", f"job object: {e}") from e
    elif posix_rlimit_mb:

        def preexec() -> None:  # pragma: no cover - POSIX only, runs in the child
            import resource

            limit = posix_rlimit_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture_stdout else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=cwd,
            env=env,
            creationflags=flags,
            close_fds=True,
            start_new_session=not is_windows,
            preexec_fn=preexec,  # noqa: PLW1509 - only sets an rlimit (POSIX)
        )
    except OSError as e:
        if job:
            job.close()
        raise ParseFailed("crashed", f"could not start process: {type(e).__name__}") from e
    try:
        if job is not None:
            try:
                job.assign(proc._handle)  # type: ignore[attr-defined]
            except OSError as e:
                proc.kill()
                raise ParseFailed("sandbox_unavailable", f"assign: {e}") from e
            _resume_windows_process(proc._handle)  # type: ignore[attr-defined]
        # Bounded read (review L2): stdout is drained in a thread; past MAX_OUTPUT_BYTES the
        # whole tree is killed instead of buffering an unbounded stream in this process.
        buf = bytearray()
        overflow = threading.Event()

        def drain() -> None:
            stream = proc.stdout
            if stream is None:
                return
            while chunk := stream.read(65536):
                if not overflow.is_set():
                    buf.extend(chunk)
                    if len(buf) > MAX_OUTPUT_BYTES:
                        overflow.set()
                        _kill_tree(proc, job)
                        del buf[:]

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired as e:
            _kill_tree(proc, job)
            proc.wait()
            reader.join(5)
            raise ParseFailed("timeout", f"exceeded {timeout_s:g}s") from e
        reader.join(10)
        if overflow.is_set():
            raise ParseFailed("malformed", "worker output too large")
        return proc.returncode, bytes(buf)
    finally:
        if proc.poll() is None:
            _kill_tree(proc, job)
        if job is not None:
            job.close()


def _run_worker(
    kind: str, path: Path, timeout_s: float, memory_mb: int, worker: Path
) -> bytes:
    """Blocking. Returns the worker's stdout or raises ParseFailed."""
    cmd = [sys.executable, "-I", str(worker), kind, str(path)]
    with tempfile.TemporaryDirectory(prefix="kbparse-") as cwd:
        try:
            code, out = _run_sandboxed(
                cmd,
                cwd=cwd,
                env=_worker_env(kind, memory_mb),
                timeout_s=timeout_s,
                memory_mb=memory_mb,
                active_processes=6,  # launcher + interpreter + tesseract + slack
            )
        except ParseFailed as e:
            if e.code == "timeout":
                raise ParseFailed("timeout", f"parser exceeded {timeout_s:g}s") from e
            raise
    if code != 0:
        raise ParseFailed("crashed", f"worker exited with status {code}")
    if len(out) > MAX_OUTPUT_BYTES:
        raise ParseFailed("malformed", "worker output too large")
    return out


def _validate(raw: bytes) -> ParsedDocument:
    try:
        result = _WorkerResult.model_validate(json.loads(raw))
    except (ValueError, ValidationError, RecursionError) as e:
        raise ParseFailed("malformed", "worker produced invalid output") from e
    if not result.ok:
        detail = f"{result.affected} page(s)" if result.affected else ""
        raise ParseFailed(result.error or "malformed", detail)
    return ParsedDocument(
        blocks=[Block(**b.model_dump()) for b in result.blocks],
        pages=result.pages,
        pages_without_text=result.pages_without_text,
        ocr_pages=result.ocr_pages,
        pages_needing_ocr=result.pages_needing_ocr,
        ocr_confidence=result.ocr_confidence,
        notes=result.notes,
    )


def parse_timeout_for(kind: str) -> float:
    s = get_tool_settings()
    ocr_kind = kind in ("pdf", "image") and tools.ocr_available()
    return s.kb_ocr_parse_timeout_s if ocr_kind else s.kb_parse_timeout_s


def parse_file(
    path: Path,
    kind: str,
    *,
    timeout_s: float | None = None,
    memory_mb: int | None = None,
    worker: Path | None = None,
) -> ParsedDocument:
    """Blocking parse of `path` (a pdf/image/docx/... file we saved ourselves).

    Kinds ``pdf`` and ``image`` get the long OCR time limit when Tesseract is available.
    In container mode the file is sent to the doctools service and nothing is spawned here; the
    reply is validated exactly like a local worker's output."""
    if tools.container_mode():
        from app.ingest import doctools_client

        return doctools_client.validate_output(doctools_client.parse_raw(path, kind))
    s = get_tool_settings()
    if timeout_s is None:
        timeout_s = parse_timeout_for(kind)
    out = _run_worker(
        kind,
        path,
        timeout_s,
        memory_mb or s.kb_parse_memory_mb,
        worker or WORKER_SCRIPT,
    )
    return _validate(out)


async def parse_file_async(path: Path, kind: str, **kw) -> ParsedDocument:
    return await asyncio.to_thread(parse_file, path, kind, **kw)


# --------------------------------------------------------------------------- legacy formats (LibreOffice)

_LEGACY_TARGETS = ("docx", "xlsx", "pptx")
_OLE_EXT = {"docx": ".doc", "xlsx": ".xls", "pptx": ".ppt"}
_ODF_EXT = {"docx": ".odt", "xlsx": ".ods", "pptx": ".odp"}


# Hardened LibreOffice profile (security review H1). Written into the fresh per-call profile as
# user/registrymodifications.xcu. Keys and values come from the LibreOffice sources and docs:
#  * Macros: Common.xcs Security/Scripting MacroSecurityLevel 3 = Very High, DisableMacrosExecution,
#    BlockUntrustedRefererLinks; see https://www.kaspersky.com/blog/secure-libreoffice-configuration-for-organizations/52034/
#  * Link update: Calc.xcs Content/Update/Link 0 always, 1 NEVER, 2 on request;
#    Writer.xcs Content/Update/Link 0 always, 1 on request, 2 NEVER; Writer Field/Chart booleans
#    (https://github.com/LibreOffice/core/tree/master/officecfg/registry/schema/org/openoffice/Office)
#  * Recalc on load: Calc.xcs Formula/Load OOXMLRecalcMode and ODFRecalcMode, 1 = never. There is
#    no separate Excel 97 key; .xls is not forced to recalc by these settings.
#  * Update check off: Office.Jobs UpdateCheck AutoCheckEnabled.
# There is no config key for WEBSERVICE()/DDE: never-recalc plus the network block (an install
# step) are the defences. The numeric values were NOT tested against an installed LibreOffice
# here; run the canary test in the review (H1 step 5) before relying on this.
_HARDENED_XCU_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "3"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "true"),
    ("/org.openoffice.Office.Common/Security/Scripting", "BlockUntrustedRefererLinks", "true"),
    ("/org.openoffice.Office.Calc/Content/Update", "Link", "1"),
    ("/org.openoffice.Office.Writer/Content/Update", "Link", "2"),
    ("/org.openoffice.Office.Writer/Content/Update", "Field", "false"),
    ("/org.openoffice.Office.Writer/Content/Update", "Chart", "false"),
    ("/org.openoffice.Office.Calc/Formula/Load", "OOXMLRecalcMode", "1"),
    ("/org.openoffice.Office.Calc/Formula/Load", "ODFRecalcMode", "1"),
    ("/org.openoffice.Office.Common/Security", "LoadExoticFileFormats", "0"),
    (
        "/org.openoffice.Office.Jobs/Jobs/org.openoffice.Office.Jobs:Job['UpdateCheck']/Arguments",
        "AutoCheckEnabled",
        "false",
    ),
)


def hardened_registry_xcu() -> str:
    items = "".join(
        f'<item oor:path="{path}"><prop oor:name="{name}" oor:op="fuse">'
        f"<value>{value}</value></prop></item>\n"
        for path, name, value in _HARDENED_XCU_ITEMS
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n' + items + "</oor:items>\n"
    )


def write_hardened_profile(profile_dir: Path) -> None:
    user = profile_dir / "user"
    user.mkdir(parents=True, exist_ok=True)
    (user / "registrymodifications.xcu").write_text(hardened_registry_xcu(), encoding="utf-8")


def convert_legacy(
    path: Path,
    target: str,
    *,
    timeout_s: float | None = None,
    memory_mb: int | None = None,
    soffice: str | None = None,
) -> bytes:
    """Blocking. Convert a legacy .doc/.xls/.ppt (OLE) or OpenDocument file to ``target``
    (docx/xlsx/pptx) with headless LibreOffice, in its own sandbox: a fresh temp directory and
    profile per call, scrubbed environment, a Job object / RLIMIT_AS memory limit, a timeout with
    the whole process tree killed. Returns the converted bytes (they are not stored anywhere).

    Raises ParseFailed: ``needs_libreoffice`` (tool absent), ``conversion_timeout``,
    ``conversion_failed`` (non-zero exit, not exactly one output file, output too large, or the
    output is not the requested type)."""
    if target not in _LEGACY_TARGETS:
        raise ValueError(f"unsupported conversion target: {target}")
    if tools.container_mode():
        from app.ingest import doctools_client

        return doctools_client.convert(path, target)
    status = tools.libreoffice_status(soffice)
    if not status["available"]:
        raise ParseFailed("needs_libreoffice", status["reason"] or "")
    s = get_tool_settings()
    timeout_s = timeout_s or s.kb_convert_timeout_s
    memory_mb = memory_mb or s.kb_convert_memory_mb
    with open(path, "rb") as f:
        is_zip = f.read(2) == b"PK"
    ext = (_ODF_EXT if is_zip else _OLE_EXT)[target]
    with tempfile.TemporaryDirectory(prefix="kbconv-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        out_dir = root / "out"
        out_dir.mkdir()
        src = root / f"in{ext}"
        shutil.copyfile(path, src)
        write_hardened_profile(root / "profile")
        env = _scrubbed_env(memory_mb)
        env.update({"TEMP": tmp, "TMP": tmp, "TMPDIR": tmp, "HOME": tmp})
        cmd = [
            status["path"], "--headless", "--norestore", "--nolockcheck", "--nodefault",
            f"-env:UserInstallation={(root / 'profile').as_uri()}",
            "--convert-to", target, "--outdir", str(out_dir), str(src),
        ]
        try:
            code, _ = _run_sandboxed(
                cmd,
                cwd=tmp,
                env=env,
                timeout_s=timeout_s,
                memory_mb=memory_mb,
                active_processes=8,  # soffice.exe + soffice.bin (+ slack)
                capture_stdout=False,
                posix_rlimit_mb=memory_mb,
            )
        except ParseFailed as e:
            if e.code == "timeout":
                raise ParseFailed("conversion_timeout", f"LibreOffice exceeded {timeout_s:g}s") from e
            raise
        if code != 0:
            raise ParseFailed("conversion_failed", f"LibreOffice exited with status {code}")
        outputs = list(out_dir.iterdir())
        if len(outputs) != 1 or not outputs[0].is_file():
            raise ParseFailed("conversion_failed", f"expected 1 output file, got {len(outputs)}")
        if outputs[0].stat().st_size > s.crtc_max_document_bytes:
            raise ParseFailed("conversion_failed", "converted file is too large")
        data = outputs[0].read_bytes()
    if filetype.detect_type(data).type != target:
        raise ParseFailed("conversion_failed", f"output is not a {target} file")
    return data


def parse_legacy_file(path: Path, target: str, **kw) -> ParsedDocument:
    """Blocking: convert with LibreOffice, then parse the result with the normal worker.
    ``kw`` goes to :func:`convert_legacy` (timeout_s, memory_mb, soffice)."""
    data = convert_legacy(path, target, **kw)
    with tempfile.TemporaryDirectory(prefix="kbconv-parse-", ignore_cleanup_errors=True) as d:
        converted = Path(d) / f"converted.{target}"
        converted.write_bytes(data)
        return parse_file(converted, target)


async def parse_legacy_file_async(path: Path, target: str, **kw) -> ParsedDocument:
    return await asyncio.to_thread(parse_legacy_file, path, target, **kw)
