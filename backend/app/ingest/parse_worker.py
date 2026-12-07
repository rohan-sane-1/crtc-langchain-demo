"""Out-of-process text extractor. Run as ``python -I parse_worker.py <kind> <path>``.

SECURITY: this script is the only code that ever touches the bytes of an untrusted document,
so it is kept small, self-contained (stdlib + pymupdf + defusedxml; it imports nothing from
``app``) and it runs in its own interpreter in isolated mode (``-I``), with a wall-clock
timeout and a memory limit imposed by the parent (a Job object on Windows, RLIMIT_AS here on
POSIX). It prints ONE JSON document on stdout and nothing else. It never writes to disk.

It extracts TEXT ONLY:
  * PDF  - text blocks via MuPDF with their vertical position. No JavaScript is run, no embedded
           files are opened, no annotations/forms are processed. Pages with (almost) no text
           layer are rasterised and OCR'd: the PNG is piped to Tesseract's stdin and its TSV is
           read from stdout (no temp files), with a per-page timeout, a page cap and a time budget.
  * IMAGE - PNG/JPEG/TIFF opened through MuPDF (one page per frame) and OCR'd the same way.
  * DOCX - ``word/document.xml`` in document order (paragraphs, table rows), plus the numbering
           definitions (``numbering.xml`` / ``styles.xml``) so Word's automatic "12." labels are
           recovered as text. Parsed with defusedxml (DTDs/entities refused). Macros, embedded
           objects, headers/footers and external relationships are never opened.
  * HTML - the stdlib tokenizer; scripts, styles, iframes, objects, embeds, templates and
           their contents are dropped; tags are stripped; nothing is fetched or rendered.
  * XLSX / PPTX - cell values / slide text from the package's XML parts only (defusedxml);
           macros, embedded objects, external links and images are never opened.
  * RTF  - a small control-word stripper; embedded pictures/objects are skipped.
  * TEXT - decoded as UTF-8 (falling back to windows-1252) and split into paragraphs.

The parent re-validates and normalises everything this prints (the worker may be compromised).
Configuration arrives as ``KB_*`` environment variables (the parent scrubs everything else).
"""

import json
import os
import re
import subprocess
import sys
import time
import zipfile
from html.parser import HTMLParser

MAX_PAGES = 1500
MAX_CHARS = 8_000_000
MAX_XML_BYTES = 100 * 1024 * 1024
MAX_XML_RATIO = 200
MIN_TEXT_CHARS = 50  # a PDF/image with less text than this in total has no usable text
MAX_PIXELS = 60_000_000  # refuse to rasterise a page larger than this (60 MP)
MAX_TSV_BYTES = 32 * 1024 * 1024
MAX_NESTING = 40  # XML/HTML nesting we are willing to follow

_START = time.monotonic()


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=True))
    sys.stdout.flush()


def fail(code: str, **extra) -> None:
    emit({"ok": False, "error": code, **extra})
    sys.exit(0)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def limit_memory_posix() -> None:
    mb = int(os.environ.get("KB_PARSE_MEMORY_MB", "0") or 0)
    if not mb:
        return
    try:
        import resource  # POSIX only

        limit = mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ImportError, ValueError, OSError):
        pass  # Windows: the parent's Job object enforces the limit


class Budget:
    def __init__(self) -> None:
        self.chars = 0

    def add(self, text: str) -> None:
        self.chars += len(text)
        if self.chars > MAX_CHARS:
            fail("too_much_text")


def _frac(value: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return round(min(1.0, max(0.0, value / total)), 4)


# ----------------------------------------------------------------------------- OCR (Tesseract)

_LANGS_RE = re.compile(r"[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*")


class Ocr:
    """Per-page OCR through a Tesseract subprocess. Never raises: a page that cannot be read is
    reported with the reason so it is counted as "needs OCR" instead of silently dropped."""

    def __init__(self) -> None:
        path = os.environ.get("KB_TESSERACT_PATH", "")
        langs = os.environ.get("KB_OCR_LANGS", "eng") or "eng"
        self.path = path if path and _LANGS_RE.fullmatch(langs) else ""
        self.langs = langs
        self.min_page_chars = _env_int("KB_OCR_MIN_PAGE_CHARS", 25)
        self.page_timeout = _env_float("KB_OCR_PAGE_TIMEOUT_S", 60.0)
        self.max_pages = _env_int("KB_OCR_MAX_PAGES", 200)
        total = _env_float("KB_OCR_PARSE_TIMEOUT_S", 600.0)
        self.deadline = _START + max(10.0, total - 30.0)
        self.pages_ocred = 0  # pages with at least one OCR word
        self.pages_attempted = 0
        self.empty_pages = 0  # OCR ran and found no text
        self.skipped = 0  # candidates we did not (or could not) OCR
        self.reasons: list[str] = []
        self.conf_sum = 0.0
        self.conf_words = 0

    def _skip(self, reason: str) -> None:
        self.skipped += 1
        if reason not in self.reasons:
            self.reasons.append(reason)

    def mean_confidence(self) -> float | None:
        if not self.conf_words:
            return None
        return round(min(100.0, max(0.0, self.conf_sum / self.conf_words)), 1)

    def page(self, page, native_scale: bool = False) -> list[dict] | None:
        """OCR one MuPDF page. Returns blocks (maybe empty = no text found) or None = skipped."""
        if not self.path:
            self._skip("tesseract unavailable")
            return None
        if self.pages_attempted >= self.max_pages:
            self._skip("page cap")
            return None
        remaining = self.deadline - time.monotonic()
        if remaining < 5:
            self._skip("time budget")
            return None
        self.pages_attempted += 1
        png = self._render(page, native_scale)
        if png is None:
            self._skip("page too large or unreadable")
            return None
        height = png[1]
        try:
            blocks = self._tesseract(png[0], height, min(self.page_timeout, remaining))
        except _OcrError:
            self._skip("ocr error")
            return None
        for b in blocks:
            b["page"] = page.number + 1
        if blocks:
            self.pages_ocred += 1
        else:
            self.empty_pages += 1
        return blocks

    def _render(self, page, native_scale: bool):
        import pymupdf

        try:
            rect = page.rect
            zoom = 300 / 72
            if native_scale:
                # An image "page": render at the image's own pixel size (x2 if it is small).
                imgs = page.get_images(full=True)
                if imgs and imgs[0][2] and rect.width:
                    zoom = imgs[0][2] / rect.width
                    if max(imgs[0][2], imgs[0][3]) < 1000:
                        zoom *= 2
            if rect.width * zoom * rect.height * zoom > MAX_PIXELS:
                return None
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            if pix.colorspace is not None and pix.colorspace.n > 3:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            return pix.tobytes("png"), pix.height
        except Exception:  # noqa: BLE001 - hostile input
            return None

    def _tesseract(self, png: bytes, height: int, timeout: float) -> list[dict]:
        env = dict(os.environ)
        env["OMP_THREAD_LIMIT"] = "1"
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            proc = subprocess.run(
                [self.path, "stdin", "stdout", "-l", self.langs, "--dpi", "300", "tsv"],
                input=png,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                env=env,
                creationflags=flags,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as e:
            raise _OcrError from e
        if proc.returncode != 0 or len(proc.stdout) > MAX_TSV_BYTES:
            raise _OcrError
        return self._parse_tsv(proc.stdout.decode("utf-8", errors="replace"), height)

    def _parse_tsv(self, tsv: str, height: int) -> list[dict]:
        groups: dict[tuple[str, str], dict] = {}
        for line in tsv.splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 12 or parts[0] != "5":
                continue
            word = "\t".join(parts[11:]).strip()
            if not word:
                continue
            try:
                conf = float(parts[10])
                top, h = int(parts[7]), int(parts[9])
            except ValueError:
                continue
            g = groups.setdefault(
                (parts[2], parts[3]),
                {"words": [], "confs": [], "y0": top, "y1": top + h},
            )
            g["words"].append(word)
            if conf >= 0:
                g["confs"].append(conf)
                self.conf_sum += conf
                self.conf_words += 1
            g["y0"] = min(g["y0"], top)
            g["y1"] = max(g["y1"], top + h)
        blocks = []
        for g in groups.values():
            text = " ".join(g["words"])
            blk = {"page": None, "text": text, "y0": _frac(g["y0"], height),
                   "y1": _frac(g["y1"], height), "source": "ocr"}
            if g["confs"]:
                blk["ocr_confidence"] = round(min(100.0, max(0.0, sum(g["confs"]) / len(g["confs"]))), 1)
            blocks.append(blk)
        return blocks


class _OcrError(Exception):
    pass


def _skipped_code(ocr: Ocr) -> str:
    """Why a document with no usable text could not be OCR'd (parent maps these to reasons)."""
    if "tesseract unavailable" in ocr.reasons:
        return "needs_ocr"
    if "page cap" in ocr.reasons or "time budget" in ocr.reasons:
        return "ocr_limit"
    return "ocr_failed"


def _ocr_notes(ocr: Ocr) -> list[str]:
    if not ocr.skipped:
        return []
    return [f"needs_ocr: {ocr.skipped} page(s) not OCR'd ({', '.join(ocr.reasons)})"[:300]]


# ----------------------------------------------------------------------------- PDF


def parse_pdf(path: str) -> dict:
    import pymupdf

    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        doc = pymupdf.open(path, filetype="pdf")
    except Exception:  # noqa: BLE001 - hostile input: any failure means "malformed"
        fail("malformed")
    ocr = Ocr()
    try:
        if doc.needs_pass or doc.is_encrypted:
            fail("encrypted")
        n = doc.page_count
        if n > MAX_PAGES:
            fail("too_many_pages")
        if n == 0:
            fail("empty")
        budget = Budget()
        blocks: list[dict] = []
        empty_pages = 0
        blank_pages = 0
        total = 0
        for i in range(n):
            try:
                page = doc[i]
                page_blocks = page.get_text("blocks", sort=True)
                height = page.rect.height
            except Exception:  # noqa: BLE001 - hostile input: any failure means "malformed"
                fail("malformed")
            page_out: list[dict] = []
            page_chars = 0
            for b in page_blocks:
                if len(b) >= 7 and b[6] == 0:  # type 0 = text (1 = image)
                    text = str(b[4])
                    if text.strip():
                        page_chars += len(text.strip())
                        page_out.append({"page": i + 1, "text": text,
                                         "y0": _frac(b[1], height), "y1": _frac(b[3], height)})
            if page_chars < max(ocr.min_page_chars, 1):
                if page_chars == 0 and _page_is_blank(page):
                    blank_pages += 1
                else:
                    ocr_blocks = ocr.page(page)
                    if ocr_blocks:  # the OCR text replaces the (near-empty) text layer
                        page_out = ocr_blocks
                        page_chars = sum(len(b["text"].strip()) for b in ocr_blocks)
            if page_chars == 0:
                empty_pages += 1
            for b in page_out:
                budget.add(b["text"])
            total += page_chars
            blocks.extend(page_out)
        if total < MIN_TEXT_CHARS:
            if ocr.skipped:
                fail(_skipped_code(ocr), affected=ocr.skipped)
            if blank_pages and not ocr.path:
                fail("needs_ocr", affected=blank_pages)
            if ocr.empty_pages:
                fail("ocr_empty", affected=ocr.empty_pages)
            fail("empty")
        return {"ok": True, "kind": "pdf", "pages": n, "pages_without_text": empty_pages,
                "ocr_pages": ocr.pages_ocred, "pages_needing_ocr": ocr.skipped,
                "ocr_confidence": ocr.mean_confidence() if ocr.pages_ocred else None,
                "notes": _ocr_notes(ocr), "blocks": blocks}
    finally:
        doc.close()


def _page_is_blank(page) -> bool:
    """No text, no images, no vector drawing: nothing for OCR to read."""
    try:
        return not page.get_images() and not page.get_cdrawings()
    except Exception:  # noqa: BLE001 - hostile input
        return False


# ----------------------------------------------------------------------------- IMAGE

_IMAGE_TYPES = ((b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpg"), (b"II*\x00", "tiff"),
                (b"MM\x00*", "tiff"))


def parse_image(path: str) -> dict:
    import pymupdf

    pymupdf.TOOLS.mupdf_display_errors(False)
    ocr = Ocr()
    if not ocr.path:
        fail("needs_ocr", affected=1)
    with open(path, "rb") as f:
        head = f.read(8)
    filetype = next((t for magic, t in _IMAGE_TYPES if head.startswith(magic)), None)
    if filetype is None:
        fail("malformed")
    try:
        doc = pymupdf.open(path, filetype=filetype)
    except Exception:  # noqa: BLE001 - hostile input
        fail("malformed")
    try:
        n = doc.page_count
        if n == 0:
            fail("malformed")
        if n > MAX_PAGES:
            fail("too_many_pages")
        budget = Budget()
        blocks: list[dict] = []
        for i in range(n):
            try:
                page = doc[i]
            except Exception:  # noqa: BLE001 - hostile input
                fail("malformed")
            out = ocr.page(page, native_scale=True)
            for b in out or []:
                budget.add(b["text"])
                blocks.append(b)
        total = sum(len(b["text"].strip()) for b in blocks)
        if total == 0:
            if ocr.skipped:
                fail(_skipped_code(ocr), affected=ocr.skipped)
            fail("ocr_empty", affected=max(ocr.empty_pages, 1))
        return {"ok": True, "kind": "image", "pages": n, "pages_without_text": ocr.empty_pages,
                "ocr_pages": ocr.pages_ocred, "pages_needing_ocr": ocr.skipped,
                "ocr_confidence": ocr.mean_confidence(), "notes": _ocr_notes(ocr),
                "blocks": blocks}
    finally:
        doc.close()


# ----------------------------------------------------------------------------- shared zip/XML

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
MAIN_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DML_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _open_part(z: zipfile.ZipFile, name: str):
    """A bounded, ratio-checked stream for one package part, or None if it does not exist."""
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES or (
        info.file_size > 65536 and info.file_size / max(info.compress_size, 1) > MAX_XML_RATIO
    ):
        fail("too_large")
    return z.open(info)


def _numbered(z: zipfile.ZipFile, prefix: str) -> list[tuple[int, str]]:
    out = []
    for n in z.namelist():
        if n.startswith(prefix) and n.endswith(".xml"):
            mid = n[len(prefix) : -4]
            if mid.isdigit():
                out.append((int(mid), n))
    return sorted(out)


# ----------------------------------------------------------------------------- DOCX numbering


def _to_roman(n: int) -> str:
    if not 0 < n < 4000:
        return str(n)
    out = ""
    for value, sym in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
                       (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out += sym
            n -= value
    return out


def _to_letters(n: int) -> str:
    if n < 1:
        return str(n)
    # Word: a..z, aa, bb, ... ; repeat count capped so a hostile start value cannot make a huge label
    return chr(ord("a") + (n - 1) % 26) * min((n - 1) // 26 + 1, 10)


def _format_number(n: int, fmt: str) -> str:
    if fmt == "lowerLetter":
        return _to_letters(n)
    if fmt == "upperLetter":
        return _to_letters(n).upper()
    if fmt == "lowerRoman":
        return _to_roman(n)
    if fmt == "upperRoman":
        return _to_roman(n).upper()
    if fmt == "decimalZero":
        return f"{n:02d}"
    return str(n)


def _val(el, tag: str) -> str | None:
    child = el.find(W + tag) if el is not None else None
    return child.get(W + "val") if child is not None else None


def _small_int(text: str | None, default: int | None = None) -> int | None:
    if text is not None and text.lstrip("-").isdigit() and len(text) < 9:
        return max(-1, min(int(text), 10_000))  # clamp: list starts/levels are small in real files
    return default


class Numbering:
    """Recovers Word's automatic list labels ("12.", "(a)", "iv.") from numbering.xml/styles.xml."""

    def __init__(self, numbering_root, styles_root) -> None:
        self.abstract: dict[str, dict[int, dict]] = {}
        self.nums: dict[str, tuple[str, dict[int, int]]] = {}
        self.style_num: dict[str, tuple[str | None, int | None]] = {}
        self.style_based: dict[str, str] = {}
        self.counters: dict[str, dict[int, int]] = {}
        self.seen: set[str] = set()
        if numbering_root is not None:
            for an in numbering_root.iter(W + "abstractNum"):
                aid = an.get(W + "abstractNumId")
                if aid is None:
                    continue
                lvls: dict[int, dict] = {}
                for lvl in an.findall(W + "lvl"):
                    il = _small_int(lvl.get(W + "ilvl"))
                    if il is None or not 0 <= il <= 8:
                        continue
                    lvls[il] = {
                        "start": _small_int(_val(lvl, "start"), 1),
                        "fmt": _val(lvl, "numFmt") or "decimal",
                        "text": _val(lvl, "lvlText") or "",
                        "pstyle": _val(lvl, "pStyle"),
                    }
                self.abstract[aid] = lvls
            for num in numbering_root.iter(W + "num"):
                nid = num.get(W + "numId")
                aid = _val(num, "abstractNumId")
                if nid is None or aid is None:
                    continue
                overrides: dict[int, int] = {}
                for ov in num.findall(W + "lvlOverride"):
                    il = _small_int(ov.get(W + "ilvl"))
                    st = _small_int(_val(ov, "startOverride"))
                    if il is not None and st is not None:
                        overrides[il] = st
                self.nums[nid] = (aid, overrides)
        if styles_root is not None:
            for st in styles_root.iter(W + "style"):
                sid = st.get(W + "styleId")
                if sid is None:
                    continue
                based = _val(st, "basedOn")
                if based:
                    self.style_based[sid] = based
                ppr = st.find(W + "pPr")
                numpr = ppr.find(W + "numPr") if ppr is not None else None
                if numpr is not None:
                    self.style_num[sid] = (_val(numpr, "numId"), _small_int(_val(numpr, "ilvl")))

    def _from_style(self, style_id: str | None) -> tuple[str | None, int | None]:
        seen = 0
        while style_id and seen < 12:
            seen += 1
            if style_id in self.style_num and self.style_num[style_id][0] is not None:
                num_id, il = self.style_num[style_id]
                if il is None:  # the level may be tied to the style from the list definition
                    aid = self.nums.get(num_id or "", (None, {}))[0]
                    for lv, cfg in self.abstract.get(aid or "", {}).items():
                        if cfg["pstyle"] == style_id:
                            il = lv
                            break
                return num_id, il
            style_id = self.style_based.get(style_id)
        return None, None

    def label(self, p) -> str:
        ppr = p.find(W + "pPr")
        if ppr is None:
            return ""
        numpr = ppr.find(W + "numPr")
        num_id = _val(numpr, "numId") if numpr is not None else None
        ilvl = _small_int(_val(numpr, "ilvl")) if numpr is not None else None
        if num_id is None:
            num_id, style_il = self._from_style(_val(ppr, "pStyle"))
            if ilvl is None:
                ilvl = style_il
        if num_id is None or num_id == "0" or num_id not in self.nums:
            return ""
        ilvl = 0 if ilvl is None else ilvl
        aid, overrides = self.nums[num_id]
        lvls = self.abstract.get(aid)
        cfg = lvls.get(ilvl) if lvls else None
        if cfg is None or cfg["fmt"] in ("bullet", "none") or "%" not in cfg["text"]:
            return ""
        ctr = self.counters.setdefault(aid, {})
        if num_id not in self.seen:
            self.seen.add(num_id)
            for lv, st in overrides.items():
                ctr[lv] = st - 1
                for k in [k for k in ctr if k > lv]:
                    del ctr[k]
        cur = ctr.get(ilvl)
        ctr[ilvl] = cfg["start"] if cur is None else cur + 1
        for k in [k for k in ctr if k > ilvl]:
            del ctr[k]

        def sub(m: re.Match) -> str:
            lv = int(m.group(1)) - 1
            lcfg = lvls.get(lv, cfg)
            value = ctr.get(lv, lcfg["start"])
            fmt = "decimal" if lcfg["fmt"] in ("bullet", "none") else lcfg["fmt"]
            return _format_number(value, fmt)

        return re.sub(r"%([1-9])", sub, cfg["text"]).strip()


# ----------------------------------------------------------------------------- DOCX


def _para_text(p) -> str:
    """The text of one ``w:p`` (runs, tabs, breaks), skipping tracked deletions and the duplicate
    ``mc:Fallback`` copy of text boxes."""
    parts: list[str] = []
    stack = [iter(p)]
    while stack:
        try:
            el = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        tag = el.tag
        if tag == W + "t":
            if el.text:
                parts.append(el.text)
        elif tag in (W + "tab", W + "br", W + "cr"):
            parts.append(" ")
        elif tag == W + "noBreakHyphen":
            parts.append("-")
        elif tag in (MC + "Fallback", W + "pPr", W + "rPr", W + "del"):
            continue
        else:
            if tag == W + "p":
                parts.append(" ")  # a paragraph nested in a text box
            if len(stack) > MAX_NESTING:
                fail("malformed")
            stack.append(iter(el))
    return "".join(parts).strip()


def _numbered_text(p, numbering: Numbering) -> str:
    label = numbering.label(p)  # advances the counters even for an empty paragraph
    text = _para_text(p)
    if not text:
        return ""
    return f"{label} {text}" if label else text


def _cell_text(tc, numbering: Numbering, depth: int) -> str:
    if depth > 8:
        fail("malformed")
    parts: list[str] = []
    for child in tc:
        if child.tag == W + "p":
            t = _numbered_text(child, numbering)
            if t:
                parts.append(t)
        elif child.tag == W + "tbl":  # nested table: flattened into this cell
            parts.extend(_table_rows(child, numbering, depth + 1))
    return " ".join(parts)


def _table_rows(tbl, numbering: Numbering, depth: int = 0) -> list[str]:
    rows: list[str] = []
    for tr in tbl.findall(W + "tr"):
        cells = [_cell_text(tc, numbering, depth) for tc in tr.findall(W + "tc")]
        line = " | ".join(c for c in cells if c)
        if line:
            rows.append(line)
    return rows


def _walk_body(container, numbering: Numbering, out: list[str], depth: int = 0) -> None:
    if depth > 8:
        fail("malformed")
    for child in container:
        if child.tag == W + "p":
            t = _numbered_text(child, numbering)
            if t:
                out.append(t)
        elif child.tag == W + "tbl":
            out.extend(_table_rows(child, numbering))
        elif child.tag == W + "sdt":  # content control: its content is ordinary body content
            content = child.find(W + "sdtContent")
            if content is not None:
                _walk_body(content, numbering, out, depth + 1)


def _read_xml_part(z: zipfile.ZipFile, name: str, required: bool):
    """Parsed XML root of a package part. A missing optional part is None; a DTD is "malformed"."""
    from defusedxml import ElementTree as SafeET
    from defusedxml.common import DefusedXmlException

    part = _open_part(z, name)
    if part is None:
        if required:
            fail("malformed")
        return None
    with part:
        data = part.read(MAX_XML_BYTES + 1)
    if len(data) > MAX_XML_BYTES:
        fail("too_large")
    try:
        return SafeET.fromstring(data, forbid_dtd=True)
    except DefusedXmlException:
        fail("malformed")
    except (SafeET.ParseError, ValueError):
        if required:
            fail("malformed")
        return None  # a broken numbering/styles part must not lose the document's text


def parse_docx(path: str) -> dict:
    try:
        with zipfile.ZipFile(path) as z:
            root = _read_xml_part(z, "word/document.xml", True)
            numbering = Numbering(
                _read_xml_part(z, "word/numbering.xml", False),
                _read_xml_part(z, "word/styles.xml", False),
            )
    except (zipfile.BadZipFile, OSError, ValueError):
        fail("malformed")
    body = root.find(W + "body")
    if body is None:
        fail("malformed")
    texts: list[str] = []
    _walk_body(body, numbering, texts)
    budget = Budget()
    blocks: list[dict] = []
    for t in texts:
        budget.add(t)
        blocks.append({"page": None, "text": t})
    if not blocks:
        fail("empty")
    return {"ok": True, "kind": "docx", "pages": None, "pages_without_text": 0, "blocks": blocks}


# ----------------------------------------------------------------------------- HTML

_SKIP = {"script", "style", "template", "noscript", "iframe", "object", "svg",
         "head", "title", "canvas", "audio", "video", "applet"}
_VOID = {"embed", "source", "track", "param", "link", "meta", "img"}  # no end tag: never counted
_BLOCK = {"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
          "blockquote", "section", "article", "header", "footer", "pre", "br", "dd", "dt",
          "caption", "figcaption", "hr", "form", "fieldset"}
_CELL = {"td", "th"}


class _Extract(HTMLParser):
    """One block per paragraph/list item/heading and one per table row (cells joined " | ")."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.cur: list[str] = []
        self.skip = 0
        self.budget = Budget()
        self.tables: list[list[str] | None] = []  # per open <table>: cells of its open row, or None

    def _in_row(self) -> bool:
        return bool(self.tables) and self.tables[-1] is not None

    def _end_block(self) -> None:
        text = " ".join("".join(self.cur).split())
        self.cur = []
        if text:
            self.budget.add(text)
            self.blocks.append(text)

    def _break(self) -> None:
        if self._in_row():
            self.cur.append(" ")  # a <p>/<br> inside a table cell stays in the row's block
        else:
            self._end_block()

    def _end_cell(self) -> None:
        text = " ".join("".join(self.cur).split())
        self.cur = []
        if text and self._in_row():
            self.tables[-1].append(text)  # type: ignore[union-attr]

    def _end_row(self) -> None:
        if self._in_row():
            self._end_cell()
            cells = self.tables[-1]
            self.tables[-1] = None
            if cells:
                text = " | ".join(cells)
                self.budget.add(text)
                self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "body":
            self.skip = 0  # an unclosed <head>/<title> must not swallow the whole document
        if tag in _VOID:
            return
        if self.skip:
            if tag in _SKIP:
                self.skip += 1
            return
        if tag in _SKIP:
            self.skip += 1
        elif tag == "table":
            if self._in_row():
                self._end_cell()  # a nested table: the outer cell text so far stays in its row
            else:
                self._end_block()
            if len(self.tables) > MAX_NESTING:
                fail("malformed")
            self.tables.append(None)
        elif tag == "tr":
            if not self.tables:
                self.tables.append(None)
            self._end_row()  # an unclosed previous <tr>
            self._end_block()
            self.tables[-1] = []
        elif tag in _CELL:
            if self._in_row():
                self._end_cell()
            else:
                self.cur.append(" ")
        elif tag in _BLOCK:
            self._break()

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        if tag in _BLOCK and not self.skip:
            self._break()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
        elif self.skip:
            return
        elif tag == "tr":
            self._end_row()
        elif tag in _CELL:
            self._end_cell()
        elif tag == "table":
            self._end_row()
            if self.tables:
                self.tables.pop()
            self._end_block()
        elif tag in _BLOCK:
            self._break()

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.cur.append(data)

    def finish(self) -> None:
        while self.tables:
            self._end_row()
            self.tables.pop()
        self._end_block()


def decode_html(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # CRTC's older pages are windows-1252


def parse_html(path: str) -> dict:
    with open(path, "rb") as f:
        text = decode_html(f.read())
    parser = _Extract()
    parser.feed(text)
    parser.close()
    parser.finish()
    if not parser.blocks:
        fail("empty")
    return {"ok": True, "kind": "html", "pages": None, "pages_without_text": 0,
            "blocks": [{"page": None, "text": t} for t in parser.blocks]}


# ----------------------------------------------------------------------------- XLSX


def _column_letters(ref: str | None, fallback: int) -> str:
    m = re.match(r"([A-Za-z]{1,3})", ref or "")
    if m:
        return m.group(1).upper()
    n = fallback
    out = ""
    while n >= 0:
        out = chr(ord("A") + n % 26) + out
        n = n // 26 - 1
    return out


def parse_xlsx(path: str) -> dict:
    from defusedxml import ElementTree as SafeET
    from defusedxml.common import DefusedXmlException

    max_rows = _env_int("KB_XLSX_MAX_ROWS", 50_000)
    budget = Budget()
    blocks: list[dict] = []
    indexed = 0
    total_rows = 0
    try:
        with zipfile.ZipFile(path) as z:
            shared: list[str] = []
            part = _open_part(z, "xl/sharedStrings.xml")
            if part is not None:
                with part:
                    for _, el in SafeET.iterparse(part, events=("end",), forbid_dtd=True):
                        if el.tag == MAIN_NS + "si":
                            shared.append("".join(t.text or "" for t in el.iter(MAIN_NS + "t")))
                            el.clear()
            names: list[str] = []
            part = _open_part(z, "xl/workbook.xml")
            if part is not None:
                with part:
                    wb = SafeET.fromstring(part.read(MAX_XML_BYTES + 1), forbid_dtd=True)
                names = [sh.get("name") or "" for sh in wb.iter(MAIN_NS + "sheet")]
            sheets = _numbered(z, "xl/worksheets/sheet")
            if not sheets:
                fail("malformed")
            for idx, (_, name) in enumerate(sheets):
                label = names[idx] if len(names) == len(sheets) and names[idx] else f"Sheet {idx + 1}"
                label = label[:200]
                header: dict[str, str] | None = None
                header_block: dict | None = None
                sheet_rows = 0
                with _open_part(z, name) as f:  # type: ignore[union-attr]
                    for _, row in SafeET.iterparse(f, events=("end",), forbid_dtd=True):
                        if row.tag != MAIN_NS + "row":
                            continue
                        cells: list[tuple[str, str]] = []
                        for ci, c in enumerate(row.iter(MAIN_NS + "c")):
                            kind = c.get("t")
                            if kind == "inlineStr":
                                val = "".join(t.text or "" for t in c.iter(MAIN_NS + "t"))
                            else:
                                v = c.find(MAIN_NS + "v")
                                val = (v.text or "") if v is not None else ""
                                if kind == "s" and val.isdigit() and int(val) < len(shared):
                                    val = shared[int(val)]
                            val = " ".join(val.split())
                            if val:
                                cells.append((_column_letters(c.get("r"), ci), val))
                        r_attr = row.get("r")
                        row_no = int(r_attr) if r_attr and r_attr.isdigit() else sheet_rows + 1
                        row_no = min(max(row_no, 1), 10_000_000)
                        row.clear()
                        if not cells:
                            continue
                        sheet_rows += 1
                        if header is None:  # the first non-empty row names the columns
                            header = dict(cells)
                            header_block = {
                                "page": None, "sheet": label, "row": row_no,
                                "text": f"{label} row {row_no}: "
                                + " | ".join(v for _, v in cells)}
                            continue
                        total_rows += 1
                        if indexed >= max_rows:
                            continue
                        pairs = [f"{header.get(col) or col}: {val}" for col, val in cells]
                        text = f"{label} row {row_no}: " + " | ".join(pairs)
                        budget.add(text)
                        blocks.append({"page": None, "text": text, "sheet": label, "row": row_no})
                        indexed += 1
                if header_block is not None and sheet_rows == 1:
                    # A sheet with a single non-empty row: keep it rather than lose it.
                    budget.add(header_block["text"])
                    blocks.append(header_block)
    except (zipfile.BadZipFile, OSError, ValueError, DefusedXmlException, SafeET.ParseError):
        fail("malformed")
    if not blocks:
        fail("empty")
    result = {"ok": True, "kind": "xlsx", "pages": None, "pages_without_text": 0, "blocks": blocks}
    if total_rows > indexed:
        result["notes"] = [f"rows_capped: {indexed} of {total_rows} rows indexed"]
    return result


# ----------------------------------------------------------------------------- PPTX


def parse_pptx(path: str) -> dict:
    from defusedxml import ElementTree as SafeET
    from defusedxml.common import DefusedXmlException

    budget = Budget()
    blocks: list[dict] = []
    n_slides = 0
    try:
        with zipfile.ZipFile(path) as z:
            slides = _numbered(z, "ppt/slides/slide")
            n_slides = len(slides)
            if not slides:
                fail("malformed")
            for number, name in slides:
                with _open_part(z, name) as f:  # type: ignore[union-attr]
                    root = SafeET.fromstring(f.read(MAX_XML_BYTES + 1), forbid_dtd=True)
                for p in root.iter(DML_NS + "p"):
                    text = " ".join("".join(t.text or "" for t in p.iter(DML_NS + "t")).split())
                    if text:
                        budget.add(text)
                        blocks.append({"page": min(number, 100_000), "text": text, "slide": True})
    except (zipfile.BadZipFile, OSError, ValueError, DefusedXmlException, SafeET.ParseError):
        fail("malformed")
    if not blocks:
        fail("empty")
    return {"ok": True, "kind": "pptx", "pages": n_slides, "pages_without_text": 0, "blocks": blocks}


# ----------------------------------------------------------------------------- RTF

_RTF_DEST = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "headerl",
    "headerr", "footerl", "footerr", "themedata", "datastore", "latentstyles", "listtable",
    "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "fldinst", "bkmkstart", "bkmkend",
}
_RTF_BREAK = {"par", "line", "sect", "page", "row", "cell"}


def parse_rtf(path: str) -> dict:
    with open(path, "rb") as f:
        text = f.read().decode("cp1252", errors="replace")
    out: list[str] = []
    stack: list[bool] = []
    skip = False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            stack.append(skip)
            i += 1
            if text.startswith("\\*", i):  # an optional destination: ignore its content
                skip = True
        elif ch == "}":
            skip = stack.pop() if stack else False
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            c = text[i]
            if c in "\\{}":
                if not skip:
                    out.append(c)
                i += 1
            elif c == "'":
                try:
                    if not skip:
                        out.append(bytes([int(text[i + 1 : i + 3], 16)]).decode("cp1252", "replace"))
                except ValueError:
                    pass
                i += 3
            elif c.isalpha():
                j = i
                while j < n and text[j].isalpha():
                    j += 1
                word = text[i:j]
                k = j
                if k < n and text[k] == "-":
                    k += 1
                while k < n and text[k].isdigit():
                    k += 1
                param = text[j:k]
                i = k + 1 if k < n and text[k] == " " else k
                if word in _RTF_DEST:
                    skip = True
                elif skip:
                    pass
                elif word in _RTF_BREAK:
                    out.append("\n")
                elif word == "tab":
                    out.append("\t")
                elif word == "u" and param.lstrip("-").isdigit():
                    code = int(param)
                    code = code + 65536 if code < 0 else code
                    out.append(chr(code) if 0 < code <= 0x10FFFF else "")
                    i += 1  # the single fallback character that follows \uN
            else:
                i += 1  # \~ \- \_ and friends
        elif ch in "\r\n":
            i += 1
        else:
            if not skip:
                out.append(ch)
            i += 1
    return _text_result("rtf", "".join(out))


# ----------------------------------------------------------------------------- TEXT


def _text_result(kind: str, text: str) -> dict:
    budget = Budget()
    blocks: list[dict] = []
    for para in text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n").split("\n\n"):
        lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
        if not lines:
            continue
        group: list[str] = []
        size = 0
        # Keep paragraphs a sensible size (a CSV has no blank lines at all).
        for ln in lines:
            if size + len(ln) > 1500 and group:
                blocks.append({"page": None, "text": "\n".join(group)})
                group, size = [], 0
            group.append(ln[:20000])
            size += len(ln)
        if group:
            blocks.append({"page": None, "text": "\n".join(group)})
    for b in blocks:
        budget.add(b["text"])
    if not blocks:
        fail("empty")
    return {"ok": True, "kind": kind, "pages": None, "pages_without_text": 0, "blocks": blocks}


def parse_text(path: str) -> dict:
    with open(path, "rb") as f:
        return _text_result("text", decode_html(f.read()))


PARSERS = {
    "pdf": parse_pdf,
    "image": parse_image,
    "docx": parse_docx,
    "xlsx": parse_xlsx,
    "pptx": parse_pptx,
    "html": parse_html,
    "rtf": parse_rtf,
    "text": parse_text,
}


def main(apply_memory_limit: bool = False) -> None:
    """``apply_memory_limit`` is True only for the real subprocess entry point below: an
    in-process caller (tests) must never lower the host process's RLIMIT_AS."""
    if len(sys.argv) != 3 or sys.argv[1] not in PARSERS:
        fail("usage")
    if apply_memory_limit:
        limit_memory_posix()
    kind, path = sys.argv[1], sys.argv[2]
    try:
        result = PARSERS[kind](path)
    except SystemExit:
        raise
    except ImportError:
        # A missing library is OUR environment problem, not a bad document: never "malformed".
        fail("parser_unavailable")
    except MemoryError:
        fail("out_of_memory")
    except RecursionError:
        fail("malformed")
    except Exception:  # noqa: BLE001 - hostile input: any failure means "malformed"
        fail("malformed")
    emit(result)


if __name__ == "__main__":
    main(apply_memory_limit=True)
