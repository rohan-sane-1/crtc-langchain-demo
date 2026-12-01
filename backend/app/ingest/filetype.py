"""Detect a file's real type from its bytes (never from its extension or Content-Type).

Allowlist: PDF, DOCX, XLSX, PPTX, RTF, HTML and plain text (txt/csv/md). Everything else is
``skipped`` by the caller with a reason. A claimed type (from the URL extension or Content-Type)
that disagrees with the detected type is a ``type_mismatch``: typical real-world cause is a
challenge/error page served with a 200 in place of the document, so it must never be parsed as
if it were the document. Claims that are only a loose family ("a Word document") are satisfied by
any plausible member of that family.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from urllib.parse import urlsplit

PDF = "pdf"
DOCX = "docx"
XLSX = "xlsx"
PPTX = "pptx"
HTML = "html"
TEXT = "text"  # plain text, CSV, Markdown
ZIP = "zip"  # an archive: handled by ingest.archive, never parsed as text
ODF = "odf"  # OpenDocument (zip container): detected so it is reported honestly, not parsed
OLE = "ole"  # legacy .doc/.xls/.ppt
RTF = "rtf"
IMAGE = "image"  # PNG / JPEG / TIFF: only readable by OCR
UNKNOWN = "unknown"
WORD = "word"  # a claim only (".doc"/msword): satisfied by DOCX, legacy OLE, RTF or Word-made HTML

PARSEABLE = {PDF, DOCX, XLSX, PPTX, RTF, HTML, TEXT, IMAGE}

_HTML_STARTS = (
    b"<!doctype html",
    b"<html",
    b"<head",
    b"<body",
    b"<meta",
    b"<title",
    b"<div",
    b"<p>",
    b"<p ",
    b"<h1",
    b"<table",
    b"<?xml",  # XHTML
)
# A document that opens with one of these tags is HTML even without <html>.
_HTML_TAG = re.compile(
    rb"<(?:p|a|b|i|u|em|strong|span|font|center|style|script|link|ul|ol|li|img|br|hr|h[1-6]|"
    rb"section|article|header|footer|pre|blockquote|form|iframe|base)[\s/>]"
)
_EXTENSIONS = {
    ".pdf": PDF,
    ".docx": DOCX,
    ".xlsx": XLSX,
    ".pptx": PPTX,
    ".htm": HTML,
    ".html": HTML,
    ".txt": TEXT,
    ".csv": TEXT,
    ".md": TEXT,
    ".zip": ZIP,
    ".doc": WORD,  # "a Word document": 14 of 17 real CRTC ".doc" files are DOCX in disguise
    ".rtf": RTF,
    ".png": IMAGE,
    ".jpg": IMAGE,
    ".jpeg": IMAGE,
    ".tif": IMAGE,
    ".tiff": IMAGE,
}
_CONTENT_TYPES = {
    "application/pdf": PDF,
    "application/x-pdf": PDF,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": DOCX,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": XLSX,
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": PPTX,
    "text/html": HTML,
    "application/xhtml+xml": HTML,
    "text/plain": TEXT,
    "text/csv": TEXT,
    "text/markdown": TEXT,
    "application/zip": ZIP,
    "application/x-zip-compressed": ZIP,
    "application/msword": WORD,
    "application/rtf": RTF,
    "text/rtf": RTF,
    "image/png": IMAGE,
    "image/jpeg": IMAGE,
    "image/tiff": IMAGE,
}
MAX_PROBE = 8192


@dataclass(frozen=True)
class Detected:
    type: str
    mime: str


_MIME = {
    PDF: "application/pdf",
    DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    PPTX: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    HTML: "text/html",
    TEXT: "text/plain",
    ZIP: "application/zip",
    ODF: "application/vnd.oasis.opendocument",
    OLE: "application/x-ole-storage",
    RTF: "application/rtf",
    UNKNOWN: "application/octet-stream",
}


_IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
)


def detect_type(data: bytes) -> Detected:
    """Sniff `data`. For ZIP containers, Office formats are recognised by their mandatory parts."""
    head = data[:MAX_PROBE]
    # ZIP magic first: a ZIP whose first member is a stored (uncompressed) PDF contains "%PDF-"
    # within its first 1 KB and must not be mistaken for a PDF.
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        kind = _zip_kind(data)
        return Detected(kind, _MIME[kind])
    if b"%PDF-" in head[:1024]:  # the spec allows a little junk before the header
        return Detected(PDF, _MIME[PDF])
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return Detected(OLE, _MIME[OLE])
    if head.startswith(b"{\\rtf"):
        return Detected(RTF, _MIME[RTF])
    for magic, mime in _IMAGE_MAGIC:
        if head.startswith(magic):
            return Detected(IMAGE, mime)
    if _looks_like_html(head):
        return Detected(HTML, _MIME[HTML])
    if _looks_like_text(head):
        return Detected(TEXT, _MIME[TEXT])
    return Detected(UNKNOWN, _MIME[UNKNOWN])


def _zip_kind(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = {i.filename for i in z.infolist()[:2000]}
            first = z.infolist()[0].filename if z.infolist() else ""
    except (zipfile.BadZipFile, ValueError, OSError):
        return ZIP
    if "[Content_Types].xml" in names:
        if "word/document.xml" in names:
            return DOCX
        if "xl/workbook.xml" in names:
            return XLSX
        if "ppt/presentation.xml" in names:
            return PPTX
    if first == "mimetype" and "META-INF/manifest.xml" in names:
        return ODF
    return ZIP


def _utf16(name: str) -> bytes:
    return name.encode("utf-16-le") + b"\x00\x00"


# Directory-entry names of the OLE compound file that identify the application.
_OLE_STREAMS = (
    (_utf16("WordDocument"), DOCX),
    (_utf16("Workbook"), XLSX),
    (_utf16("Book"), XLSX),  # Excel 5/95
    (_utf16("PowerPoint Document"), PPTX),
)


def ole_kind(data: bytes) -> str | None:
    """Which Office family a legacy OLE file is (DOCX/XLSX/PPTX = what LibreOffice should convert
    it to), or None for anything else (.msg, installers, ...). Looks for the stream names in the
    directory; entries are 128-byte aligned, which keeps stray text from matching."""
    if not data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return None
    for needle, kind in _OLE_STREAMS:
        pos = data.find(needle)
        while pos != -1:
            if pos % 128 == 0:
                return kind
            pos = data.find(needle, pos + 1)
    return None


_ODF_KINDS = (("text", DOCX), ("spreadsheet", XLSX), ("presentation", PPTX))


def odf_kind(data: bytes) -> str | None:
    """DOCX/XLSX/PPTX for an OpenDocument text/spreadsheet/presentation, else None."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z, z.open("mimetype") as f:
            mime = f.read(256).decode("ascii", errors="replace").strip()
    except (zipfile.BadZipFile, KeyError, ValueError, OSError):
        return None
    prefix = "application/vnd.oasis.opendocument."
    if not mime.startswith(prefix):
        return None
    sub = mime[len(prefix):]
    for name, kind in _ODF_KINDS:
        # exact match only: text-master / text-template / spreadsheet-template etc. stay
        # unsupported (master documents exist to link external sub-documents; review H1)
        if sub == name:
            return kind
    return None


def _is_docx(data: bytes) -> bool:  # kept for callers/tests
    return _zip_kind(data) == DOCX


def _looks_like_html(head: bytes) -> bool:
    if b"\x00" in head:  # binary, or UTF-16 (not supported: skipped as unknown)
        return False
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n\x0c").lower()
    if text.startswith(_HTML_STARTS):
        return True
    if text.startswith(b"<!--"):
        # Plain-text preambles (comments, conditional comments) before the real markup.
        return any(t in text for t in (b"<html", b"<body", b"<head")) or bool(_HTML_TAG.search(text))
    return bool(_HTML_TAG.match(text))


def _looks_like_text(head: bytes) -> bool:
    """Readable text: no NULs, valid UTF-8 or cp1252-ish, almost no control characters."""
    if not head.strip() or b"\x00" in head:
        return False
    sample = head[:4096]
    if sample.startswith(b"\xef\xbb\xbf"):
        sample = sample[3:]
    try:
        s = sample.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start < len(sample) - 4:  # a cut multi-byte char at the end is fine; otherwise cp1252
            s = sample.decode("cp1252", errors="replace")
        else:
            s = sample[: e.start].decode("utf-8", errors="replace")
    bad = sum(1 for ch in s if ord(ch) < 32 and ch not in "\r\n\t\f")
    return bad <= max(2, len(s) // 100)


def claimed_type(url: str, content_type: str | None, name: str | None = None) -> str | None:
    """What the server/URL SAYS this is (family name), or None if it makes no useful claim."""
    claims: set[str] = set()
    if content_type:
        ct = content_type.split(";", 1)[0].strip().lower()
        if ct in _CONTENT_TYPES:
            claims.add(_CONTENT_TYPES[ct])
    for candidate in (name, urlsplit(url).path):
        if candidate:
            ext = "." + candidate.rsplit(".", 1)[-1].lower() if "." in candidate else ""
            if ext in _EXTENSIONS:
                claims.add(_EXTENSIONS[ext])
    if len(claims) == 1:
        return next(iter(claims))
    if len(claims) > 1:
        # text/plain is how many servers label anything; a more specific claim wins over it.
        if TEXT in claims and len(claims) == 2:
            return next(iter(claims - {TEXT}))
        return "conflict"  # e.g. header says PDF but the URL says .htm: never trust either
    return None


_CONTAINERS = {ZIP, DOCX, XLSX, PPTX, ODF}
_TEXTLIKE = {TEXT, HTML, RTF}


def check_type(detected: Detected, claimed: str | None) -> str | None:
    """Return a mismatch description, or None if the claim is absent/consistent.

    Office files are ZIP containers, so a "zip" claim for them (and vice versa) is fine, and
    loose claims ("a Word document", ".htm", ".txt") accept any plausible readable format.
    """
    if claimed is None:
        return None
    if claimed == "conflict":
        return "type_mismatch: conflicting type claims"
    if claimed == detected.type:
        return None
    if claimed == ZIP and detected.type in _CONTAINERS:
        return None
    if detected.type == ZIP and claimed in (DOCX, XLSX, PPTX):
        return None  # container we could not classify: caller skips it with an honest reason
    if claimed == WORD and detected.type in (DOCX, OLE, RTF, HTML, TEXT):
        return None  # Word-made HTML/RTF is routinely saved as .doc
    if claimed in _TEXTLIKE and detected.type in _TEXTLIKE:
        return None  # .htm that is plain text, .txt that is HTML...
    return f"type_mismatch: claimed {claimed}, detected {detected.type}"
