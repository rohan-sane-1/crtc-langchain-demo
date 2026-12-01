"""Stand-in ``tesseract`` / ``soffice`` executables for testing OUR plumbing (piping, TSV
parsing, caps, timeouts, output checks) on machines without the real tools.

These are stubs, not the tools: tests that need real OCR or real conversion are marked [T]/[L]
and skip when the real binary is absent. A stub is a tiny launcher script (``.cmd`` on Windows,
``sh`` elsewhere) that runs a generated Python script.
"""

import stat
import sys
from pathlib import Path

_TESSERACT = '''
import sys
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("tesseract 5.9.9-stub")
    sys.exit(0)
if args[:1] == ["--list-langs"]:
    print('List of available languages in "stub" (%(nlangs)d):')
    for lang in %(langs)r:
        print(lang)
    sys.exit(0)
if %(sleep)r:
    import time
    time.sleep(%(sleep)r)
if %(exit_code)d:
    sys.exit(%(exit_code)d)
sys.stdin.buffer.read()
sys.stdout.write(%(tsv)r)
'''

_SOFFICE = '''
import os, sys, time
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("LibreOffice 99.9.9.9 stub")
    sys.exit(0)
if %(sleep)r:
    time.sleep(%(sleep)r)
outdir = args[args.index("--outdir") + 1]
target = args[args.index("--convert-to") + 1]
for name, data in %(outputs)r:
    with open(os.path.join(outdir, name), "wb") as f:
        f.write(data)
sys.exit(%(exit_code)d)
'''

TSV_HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def tsv_words(*blocks: tuple[int, list[tuple[str, float]], int]) -> str:
    """TSV for blocks given as (block_num, [(word, confidence)], top)."""
    rows = [TSV_HEADER]
    for block_num, words, top in blocks:
        for i, (word, conf) in enumerate(words, 1):
            rows.append(f"5\t1\t{block_num}\t1\t1\t{i}\t{10 + i * 60}\t{top}\t50\t20\t{conf}\t{word}\n")
    return "".join(rows)


def _launcher(directory: Path, name: str, script_body: str) -> Path:
    script = directory / f"{name}_impl.py"
    script.write_text(script_body, encoding="utf-8")
    if sys.platform == "win32":
        launcher = directory / f"{name}.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="ascii")
    else:
        launcher = directory / name
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="ascii")
        launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC)
    return launcher


def fake_tesseract(directory: Path, *, tsv: str = TSV_HEADER, langs: tuple[str, ...] = ("eng", "fra", "osd"),
                   exit_code: int = 0, sleep: float = 0) -> Path:
    body = _TESSERACT % {"tsv": tsv, "langs": list(langs), "nlangs": len(langs),
                         "exit_code": exit_code, "sleep": sleep}
    return _launcher(directory, "tesseract", body)


def fake_soffice(directory: Path, *, outputs: list[tuple[str, bytes]] | None = None,
                 exit_code: int = 0, sleep: float = 0) -> Path:
    body = _SOFFICE % {"outputs": outputs or [], "exit_code": exit_code, "sleep": sleep}
    return _launcher(directory, "soffice", body)


def set_tool_paths(monkeypatch, *, tesseract: str | Path | None = None,
                   soffice: str | Path | None = None) -> None:
    """Point the settings at a stub (or "" = tool absent) for one test; the probe cache is private
    to the test so nothing leaks into other tests."""
    from app.config import get_settings
    from app.ingest import tools

    s = get_settings()
    if tesseract is not None:
        monkeypatch.setattr(s, "kb_tesseract_path", str(tesseract))
    if soffice is not None:
        monkeypatch.setattr(s, "kb_soffice_path", str(soffice))
        monkeypatch.setattr(s, "kb_libreoffice_enabled", True)  # off by default (review H1)
    monkeypatch.setattr(tools, "_probe_cache", {})
