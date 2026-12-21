"""Segments -> chunks (paragraph-aligned), plus the legacy Blocks -> Paragraphs adapters.

Citations depend on this module being right, so the rules are deliberately simple.

Numbering and cleaning live in ``segments.py``; this module only packs finished segments.

Chunking
  * One chunk per segment, except consecutive segments that are each shorter than
    ``MERGE_BELOW_CHARS`` on the same page (and sheet/slide), which merge until about
    ``TARGET_CHARS``. Labelled and unlabelled segments are never merged together.
  * A segment longer than ``SPLIT_ABOVE_CHARS`` is split at sentence boundaries (words, then
    characters, as a last resort); every piece keeps the segment's label, page and position.
  * Every chunk records the document's own paragraph numbers in ``para_start``/``para_end`` when the
    author numbered paragraphs, else the ordinal range. In source-numbered documents each paragraph
    inside ``chunk.text`` starts with its own ``N. `` (sub-labels render as ``(a) ...`` after their
    paragraph), so any paragraph can be recovered exactly; paragraphs are separated by a blank line.
  * Page, page_end, labels, ordinals, page positions, sheet/rows, source (text/ocr/mixed) and mean
    OCR confidence are carried so a citation can be rendered at read time (``cite.py``).

Token counts are an estimate (len/4), so no tokenizer has to be loaded to chunk.
"""

import re
from dataclasses import dataclass, field

from app.crtc.html import normalize_text

TARGET_CHARS = 1500
SPLIT_ABOVE_CHARS = 2000
MERGE_BELOW_CHARS = 200
TARGET_TOKENS = TARGET_CHARS // 4
OVERSIZE_TOKENS = SPLIT_ABOVE_CHARS // 4

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])")


@dataclass(frozen=True)
class Block:
    """A run of text as the parser found it (a PDF text block, an HTML <p>, a DOCX paragraph)."""

    text: str
    page: int | None = None
    page_end: int | None = None
    y0: float | None = None  # PDF only: block top/bottom as a fraction of page height
    y1: float | None = None
    sheet: str | None = None  # spreadsheets: sheet name, 1-based sheet row
    row: int | None = None
    slide: bool = False  # True when ``page`` is a PPTX slide number
    source: str = "text"  # "text" | "ocr"
    ocr_confidence: float | None = None  # mean word confidence for this block (OCR only)


@dataclass(frozen=True)
class Paragraph:
    """Legacy view of a segment: (number, text without label, page)."""

    number: int
    text: str  # no leading number
    page: int | None
    segment: object | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ChunkOut:
    para_start: int
    para_end: int
    page: int | None
    text: str
    page_end: int | None = None
    para_label_start: str | None = None
    para_label_end: str | None = None
    ordinal_start: int | None = None
    ordinal_end: int | None = None
    page_pos_start: int | None = None
    page_pos_end: int | None = None
    sheet: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    source: str = "text"  # text | ocr | mixed
    ocr_confidence: float | None = None


def estimate_tokens(text: str) -> int:
    return max(1, -(-len(text) // 4))


def clean_text(text: str) -> str:
    """NFC, drop control/zero-width/bidi characters, collapse all whitespace to single spaces."""
    return " ".join(normalize_text(text).split())


# ----------------------------------------------------------------------------- splitting


def _hard_split(sentence: str) -> list[str]:
    """Split text with no sentence boundary on words, then on characters, into <= TARGET_CHARS."""
    units: list[str] = []
    cur: list[str] = []
    size = 0

    def push() -> None:
        nonlocal cur, size
        if cur:
            units.append(" ".join(cur))
        cur, size = [], 0

    for word in sentence.split():
        while len(word) > TARGET_CHARS:  # one enormous token (no spaces at all)
            push()
            units.append(word[:TARGET_CHARS])
            word = word[TARGET_CHARS:]
        if cur and size + len(word) + 1 > TARGET_CHARS:
            push()
        cur.append(word)
        size += len(word) + 1
    push()
    return units


def _split_oversize(text: str) -> list[str]:
    """Split one very long paragraph at sentence boundaries (words as a last resort)."""
    pieces: list[str] = []
    cur: list[str] = []
    cur_tok = 0

    def push() -> None:
        nonlocal cur, cur_tok
        if cur:
            pieces.append(" ".join(cur))
        cur, cur_tok = [], 0

    for sentence in _SENTENCE_END.split(text):
        units = _hard_split(sentence) if estimate_tokens(sentence) > TARGET_TOKENS else [sentence]
        for unit in units:
            t = estimate_tokens(unit)
            if cur and cur_tok + t > TARGET_TOKENS:
                push()
            cur.append(unit)
            cur_tok += t
    push()
    return pieces


# ----------------------------------------------------------------------------- chunking


def _render(seg, body: str, prev, labelled: bool, force_prefix: bool) -> str:
    """Chunk text for one segment: ``N. body`` (labelled documents) or just the body."""
    if not labelled or seg.para_num is None:
        return body
    n = seg.para_num
    sub = seg.para_label[len(str(n)) :] if seg.para_label and "(" in seg.para_label else ""
    if sub:
        if not force_prefix and prev is not None and prev.para_num == n:
            return f"{sub} {body}"
        return f"{n}. {sub} {body}"
    return f"{n}. {body}"


def _chunk_from(group: list, texts: list[str]) -> ChunkOut:
    first, last = group[0], group[-1]
    if first.para_num is not None and last.para_num is not None:
        p_start, p_end = first.para_num, last.para_num
    else:
        p_start, p_end = first.ordinal, last.ordinal
    ends = [s.page_end or s.page for s in group if (s.page_end or s.page) is not None]
    rows = [s.row for s in group if s.row is not None]
    sources = {s.source for s in group}
    ocr = [s.ocr_confidence for s in group if s.source != "text" and s.ocr_confidence is not None]
    return ChunkOut(
        para_start=p_start,
        para_end=p_end,
        page=first.page,
        text="\n\n".join(texts),
        page_end=max(ends) if ends and max(ends) != first.page else None,
        para_label_start=first.para_label,
        para_label_end=last.para_label,
        ordinal_start=first.ordinal,
        ordinal_end=last.ordinal,
        page_pos_start=first.page_pos,
        page_pos_end=last.page_pos,
        sheet=first.sheet,
        row_start=min(rows) if rows else None,
        row_end=max(rows) if rows else None,
        source=sources.pop() if len(sources) == 1 else "mixed",
        ocr_confidence=sum(ocr) / len(ocr) if ocr else None,
    )


def _compatible(a, b) -> bool:
    return (
        a.page == b.page
        and a.page_end == b.page_end
        and a.sheet == b.sheet
        and a.slide == b.slide
        and (a.para_label is None) == (b.para_label is None)
    )


def chunk_segments(segments: list, numbering: str) -> list[ChunkOut]:
    labelled = numbering == "source"
    chunks: list[ChunkOut] = []
    group: list = []
    texts: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal group, texts, size
        if group:
            chunks.append(_chunk_from(group, texts))
        group, texts, size = [], [], 0

    for s in segments:
        if len(s.text) > SPLIT_ABOVE_CHARS:
            flush()
            for piece in _split_oversize(s.text):
                chunks.append(_chunk_from([s], [_render(s, piece, None, labelled, True)]))
            continue
        short = len(s.text) < MERGE_BELOW_CHARS
        mergeable = (
            group
            and short
            and all(len(g.text) < MERGE_BELOW_CHARS for g in group)
            and _compatible(group[-1], s)
            and size + len(s.text) + 4 <= TARGET_CHARS
        )
        if group and not mergeable:
            flush()
        texts.append(_render(s, s.text, group[-1] if group else None, labelled, False))
        group.append(s)
        size += len(s.text) + 4
    flush()
    return chunks


# ----------------------------------------------------------------------------- legacy adapters


def build_paragraphs(blocks: list[Block]) -> tuple[list[Paragraph], str]:
    """Return (paragraphs, numbering) where numbering is "source" or "synthetic".

    Thin adapter over ``segments.build_segments``; kept so existing callers work."""
    from app.ingest.segments import build_segments  # local: segments imports Block from here

    segs, numbering = build_segments(blocks)
    paras = [
        Paragraph(s.para_num if s.para_num is not None else s.ordinal, s.text, s.page, s)
        for s in segs
    ]
    return paras, numbering


def chunk_paragraphs(paragraphs: list[Paragraph], numbering: str) -> list[ChunkOut]:
    """Thin adapter over ``chunk_segments``."""
    from app.ingest.segments import Segment

    segs = []
    for i, p in enumerate(paragraphs, 1):
        if p.segment is not None:
            segs.append(p.segment)
        else:
            labelled = numbering == "source"
            segs.append(
                Segment(
                    text=p.text,
                    page=p.page,
                    ordinal=i,
                    para_num=p.number if labelled else None,
                    para_label=str(p.number) if labelled else None,
                )
            )
    return chunk_segments(segs, numbering)
