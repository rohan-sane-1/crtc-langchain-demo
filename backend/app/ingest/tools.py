"""Detect the optional external tools: Tesseract (OCR) and LibreOffice (legacy formats).

Each ``*_status()`` returns ``{available, path, version, langs, reason}``. A tool is "available"
only if its configured path exists and answers ``--version`` (Tesseract must also list at least
one of the configured OCR languages). The probe (a subprocess) is cached per process and per
path; a path that does not exist is not probed and not cached, so it costs nothing to ask again.

Nothing here raises: an absent or broken tool is a status with a ``reason``, never a crash.
"""

import logging
import re
import subprocess
import sys
from pathlib import Path

from app.config import get_tool_settings

log = logging.getLogger(__name__)

TESSERACT_MISSING = "Tesseract not installed (set KB_TESSERACT_PATH)"
LIBREOFFICE_MISSING = "LibreOffice not installed (set KB_SOFFICE_PATH)"
LIBREOFFICE_DISABLED = (
    "LibreOffice conversion is disabled (set KB_LIBREOFFICE_ENABLED=true after reading "
    "docs/engineering/security-review-ingestion.md)"
)
# 24.8.4 fixes CVE-2024-12425/12426 (file write / env exfiltration), per the security review.
MIN_SOFFICE_VERSION = (24, 8, 4)
PROBE_TIMEOUT_S = 15.0
PROBE_MAX_BYTES = 64 * 1024

_LANG_RE = re.compile(r"^[A-Za-z0-9_]+$")
_probe_cache: dict[tuple[str, str], dict] = {}


def container_mode() -> bool:
    """True when ``KB_DOCTOOLS_SOCKET`` is set: the tools run in the doctools container and this
    process never starts tesseract/soffice/the parse worker. The doctools service itself has no
    such setting (``ToolSettings``), so it is always in local mode."""
    return bool(str(getattr(get_tool_settings(), "kb_doctools_socket", "") or "").strip())


def reset_cache() -> None:
    _probe_cache.clear()


def _run_probe(args: list[str]) -> tuple[int, str]:
    """Run ``args`` with a timeout; returns (exit code, stdout + stderr). Raises OSError/Timeout."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=PROBE_TIMEOUT_S,
        creationflags=flags,
        check=False,
    )
    text = (proc.stdout or b"")[:PROBE_MAX_BYTES].decode("utf-8", "replace") + "\n" + (
        proc.stderr or b""
    )[:PROBE_MAX_BYTES].decode("utf-8", "replace")
    return proc.returncode, text


def _unavailable(path: str, reason: str) -> dict:
    return {"available": False, "path": path, "version": None, "langs": [], "reason": reason}


def _tesseract_probe(path: str) -> dict:
    try:
        code, text = _run_probe([path, "--version"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return _unavailable(path, f"Tesseract did not run ({type(e).__name__})")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    m = re.search(r"tesseract\s+v?([0-9][\w.\-]*)", first, re.IGNORECASE)
    if code != 0 or not m:
        return _unavailable(path, "Tesseract did not report a version")
    version = m.group(1)
    try:
        code, text = _run_probe([path, "--list-langs"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return _unavailable(path, f"Tesseract language probe failed ({type(e).__name__})")
    langs = [
        ln.strip() for ln in text.splitlines()
        if ln.strip() and not ln.lower().startswith("list of") and _LANG_RE.match(ln.strip())
    ]
    return {"available": True, "path": path, "version": version, "langs": langs, "reason": None}


def _soffice_probe(path: str) -> dict:
    try:
        code, text = _run_probe([path, "--version"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return _unavailable(path, f"LibreOffice did not run ({type(e).__name__})")
    m = re.search(r"LibreOffice\s+([0-9][\w.\-]*)", text)
    if code != 0 or not m:
        return _unavailable(path, "LibreOffice did not report a version")
    version = m.group(1)
    if _version_tuple(version) < MIN_SOFFICE_VERSION:
        need = ".".join(map(str, MIN_SOFFICE_VERSION))
        return {**_unavailable(path, f"LibreOffice {version} is too old (need {need} or newer)"),
                "version": version}
    return {"available": True, "path": path, "version": version, "langs": [], "reason": None}


def _version_tuple(version: str) -> tuple[int, ...]:
    """'24.8.4.2' -> (24, 8, 4, 2); non-numeric tails are ignored."""
    parts = []
    for piece in version.split("."):
        digits = re.match(r"\d+", piece)
        if not digits:
            break
        parts.append(int(digits.group()))
    return tuple(parts)


def _status(kind: str, path: str | None, missing: str, probe) -> dict:
    path = (path if path is not None else "").strip()
    if not path or not Path(path).is_file():
        return _unavailable(path, missing)
    key = (kind, path)
    if key not in _probe_cache:
        _probe_cache[key] = probe(path)
    return dict(_probe_cache[key])


def ocr_status(path: str | None = None) -> dict:
    """Tesseract status. ``langs`` = languages installed; ``usable_langs`` = configured ∩ installed.
    In container mode this is doctools' answer (``path`` is ignored)."""
    if container_mode():
        from app.ingest import doctools_client

        return doctools_client.status()["ocr"]
    s = get_tool_settings()
    st = _status("ocr", s.kb_tesseract_path if path is None else path, TESSERACT_MISSING,
                 _tesseract_probe)
    if st["available"]:
        wanted = [x for x in s.kb_ocr_langs.split("+") if _LANG_RE.match(x)]
        usable = [x for x in wanted if x in st["langs"]]
        st["usable_langs"] = usable
        st["missing_langs"] = [x for x in wanted if x not in st["langs"]]
        if not usable:
            st["available"] = False
            st["reason"] = f"Tesseract has none of the configured languages ({s.kb_ocr_langs})"
    else:
        st["usable_langs"] = []
        st["missing_langs"] = []
    return st


def libreoffice_status(path: str | None = None) -> dict:
    """Off unless KB_LIBREOFFICE_ENABLED=true (security review H1); then the usual probe, which
    also refuses LibreOffice older than MIN_SOFFICE_VERSION. In container mode this is doctools'
    answer (``KB_LIBREOFFICE_ENABLED`` lives there; ``path`` is ignored)."""
    if container_mode():
        from app.ingest import doctools_client

        return doctools_client.status()["libreoffice"]
    s = get_tool_settings()
    if not s.kb_libreoffice_enabled:
        return _unavailable(s.kb_soffice_path if path is None else path, LIBREOFFICE_DISABLED)
    return _status("soffice", s.kb_soffice_path if path is None else path, LIBREOFFICE_MISSING,
                   _soffice_probe)


def ocr_available() -> bool:
    return bool(ocr_status()["available"])


def libreoffice_available() -> bool:
    return bool(libreoffice_status()["available"])


def ocr_langs() -> str:
    """The ``-l`` value to give Tesseract: configured languages that are actually installed."""
    return "+".join(ocr_status()["usable_langs"])


def ocr_warnings() -> list[str]:
    st = ocr_status()
    if st["available"] and st["missing_langs"]:
        return [f"OCR language(s) not installed, running without: {', '.join(st['missing_langs'])}"]
    return []
