"""Blocks -> Segments: the cleaned, ordered, position-stamped units citations are built from.

Pure: no database, no parser. Input is the parser's ``Block`` list, output is ``Segment`` objects
plus the numbering verdict ("source" when the author numbered paragraphs, else "synthetic").
Steps, in order:

1. clean text, drop empties and bare page numbers; a lone ``12.`` joins the next block;
2. strip running headers/footers (paged documents of >= 3 pages);
3. merge a sentence that was cut by a page break (page p -> p+1);
4. detect the author's paragraph labels and validate the sequence;
5. stamp ``ordinal`` (1..N) and ``page_pos`` (1..k on the segment's first page).

A document is "source"-numbered only when the author's label sequence is convincing
(``MIN_NUMBERED`` sequence-valid labels that are at least ``MIN_NUMBERED_SHARE`` of all blocks).
Otherwise no label is invented: segments have ``para_label=None`` and only positions, so a
position is never quoted as the author's number.
"""

import re
from dataclasses import dataclass, replace

from app.ingest.chunk import Block, clean_text

MIN_NUMBERED = 3
MIN_NUMBERED_SHARE = 0.3
MAX_NUMBER_GAP = 2
MIN_BAND_PAGES = 3
BAND_TOP = 0.12
BAND_BOTTOM = 0.88
BAND_MAX_CHARS = 200
BAND_PAGE_SHARE = 0.5

_NUM_ALONE = re.compile(r"^\s*(\d{1,4})\.\s*$")
_PAGE_NOISE = re.compile(
    r"^\s*(?:(?:page|p\.)\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\s*$"
    r"|^\s*[-–—]\s*\d{1,4}\s*[-–—]\s*$",
    re.IGNORECASE,
)
_TERMINAL = (".", "!", "?", ":", ";", '"', "”", ")")

# Top-level label styles. Each captures (number, rest-of-text).
_STYLES: dict[str, re.Pattern[str]] = {
    "dot": re.compile(r"^(\d{1,4})\.\s+(\S.*)$", re.DOTALL),
    "paren": re.compile(r"^\((\d{1,4})\)\s+(\S.*)$", re.DOTALL),
    "rparen": re.compile(r"^(\d{1,4})\)\s+(\S.*)$", re.DOTALL),
    "para": re.compile(r"^para(?:graph)?\.?\s+(\d{1,4})[.:)]\s*(\S.*)$", re.DOTALL | re.IGNORECASE),
}
_SUB_INLINE = re.compile(r"^(\d{1,4})\(([a-z]{1,3})\)\s+(\S.*)$", re.DOTALL)  # 12(a) text
_SUB_BARE = re.compile(r"^\(([a-z]{1,3})\)\s+(\S.*)$", re.DOTALL)  # (a) text, inside paragraph 12


@dataclass(frozen=True)
class Segment:
    text: str  # no leading label
    page: int | None = None
    page_end: int | None = None  # only set when the segment runs onto a later page
    ordinal: int = 0  # 1..N in document order
    page_pos: int | None = None  # 1..k among the segments starting on ``page``
    para_num: int | None = None  # author's integer label; 0 = text before the first label
    para_label: str | None = None  # "12" or "12(a)"; None when the author gave no label
    sheet: str | None = None
    row: int | None = None
    slide: bool = False
    source: str = "text"  # "text" | "ocr" | "mixed"
    ocr_confidence: float | None = None


# ----------------------------------------------------------------------------- step 1


def _clean(blocks: list[Block]) -> list[Block]:
    out: list[Block] = []
    pending: str | None = None
    for b in blocks:
        t = clean_text(b.text)
        if not t:
            continue
        if b.sheet is None and _NUM_ALONE.match(t):  # "12." alone: the label of the next block
            pending = t
            continue
        if b.sheet is None and _PAGE_NOISE.match(t):
            continue
        if pending:
            t, pending = f"{pending} {t}", None
        out.append(replace(b, text=t))
    return out


# ----------------------------------------------------------------------------- step 2


def _norm_band(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower())


def _strip_bands(blocks: list[Block]) -> list[Block]:
    """Remove text repeated in the top/bottom band of most pages (running headers and footers)."""
    by_page: dict[int, list[int]] = {}
    for i, b in enumerate(blocks):
        if b.page is not None and not b.slide and b.sheet is None:
            by_page.setdefault(b.page, []).append(i)
    if len(by_page) < MIN_BAND_PAGES:
        return blocks

    candidates: dict[int, str] = {}
    pages_of: dict[str, set[int]] = {}
    for page, idxs in by_page.items():
        for pos, i in enumerate(idxs):
            b = blocks[i]
            if len(b.text) > BAND_MAX_CHARS:
                continue
            if b.y0 is not None and b.y1 is not None:
                in_band = b.y1 < BAND_TOP or b.y0 > BAND_BOTTOM
            elif b.y0 is None and b.y1 is None:  # no geometry (OCR text): first/last block of the page
                in_band = pos == 0 or pos == len(idxs) - 1
            else:
                in_band = False
            if in_band:
                norm = _norm_band(b.text)
                candidates[i] = norm
                pages_of.setdefault(norm, set()).add(page)
    repeated = {n for n, pages in pages_of.items() if len(pages) > BAND_PAGE_SHARE * len(by_page)}
    if not repeated:
        return blocks
    return [b for i, b in enumerate(blocks) if candidates.get(i) not in repeated]


# ----------------------------------------------------------------------------- step 3


def _merge_source(a: str, b: str) -> str:
    return a if a == b else "mixed"


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _merge_page_breaks(blocks: list[Block]) -> list[Block]:
    out: list[Block] = []
    for b in blocks:
        prev = out[-1] if out else None
        if (
            prev is not None
            and prev.page is not None
            and b.page is not None
            and prev.sheet is None
            and b.sheet is None
            and not prev.slide
            and not b.slide
            and b.page == (prev.page_end or prev.page) + 1
            and not prev.text.endswith(_TERMINAL)
            and b.text[:1].islower()
        ):
            conf = [c for c in (prev.ocr_confidence, b.ocr_confidence) if c is not None]
            out[-1] = replace(
                prev,
                text=f"{prev.text} {b.text}",
                page_end=b.page_end or b.page,
                y0=None,
                y1=None,
                source=_merge_source(prev.source, b.source),
                ocr_confidence=_mean(conf),
            )
        else:
            out.append(b)
    return out


# ----------------------------------------------------------------------------- step 4


def _accept(n: int, last: int | None) -> bool:
    if last is None:
        return n <= 2
    return last < n <= last + 1 + MAX_NUMBER_GAP


def _hits(blocks: list[Block], style: re.Pattern[str]) -> int:
    last: int | None = None
    accepted = 0
    for b in blocks:
        m = style.match(b.text)
        if m and _accept(int(m.group(1)), last):
            last, accepted = int(m.group(1)), accepted + 1
    return accepted


def _dominant_style(blocks: list[Block]) -> re.Pattern[str] | None:
    best: tuple[int, re.Pattern[str]] | None = None
    for style in _STYLES.values():  # dict order is the tie-break preference
        n = _hits(blocks, style)
        if best is None or n > best[0]:
            best = (n, style)
    if best is None:
        return None
    n, style = best
    if n >= MIN_NUMBERED and n / len(blocks) >= MIN_NUMBERED_SHARE:
        return style
    return None


class _Builder:
    """Accumulates the blocks of one segment (a numbered paragraph plus its continuations)."""

    def __init__(self, b: Block, text: str, num: int | None, label: str | None) -> None:
        self.parts = [text]
        self.page, self.page_end = b.page, b.page_end
        self.sheet, self.row, self.slide = b.sheet, b.row, b.slide
        self.sources = [b.source]
        self.conf = [b.ocr_confidence] if b.ocr_confidence is not None else []
        self.num, self.label = num, label

    def add(self, b: Block) -> None:
        self.parts.append(b.text)
        end = b.page_end or b.page
        if end is not None and (self.page_end or self.page or 0) < end:
            self.page_end = end
        self.sources.append(b.source)
        if b.ocr_confidence is not None:
            self.conf.append(b.ocr_confidence)

    def build(self) -> Segment:
        distinct = set(self.sources)
        page_end = self.page_end if self.page_end is not None and self.page_end != self.page else None
        return Segment(
            text=" ".join(self.parts),
            page=self.page,
            page_end=page_end,
            para_num=self.num,
            para_label=self.label,
            sheet=self.sheet,
            row=self.row,
            slide=self.slide,
            source=distinct.pop() if len(distinct) == 1 else "mixed",
            ocr_confidence=_mean(self.conf),
        )


def _label_segments(blocks: list[Block], style: re.Pattern[str]) -> list[Segment]:
    segs: list[Segment] = []
    cur: _Builder | None = None
    last: int | None = None
    cur_n: int | None = None

    def flush() -> None:
        if cur is not None:
            segs.append(cur.build())

    for b in blocks:
        m = style.match(b.text)
        if m and _accept(int(m.group(1)), last):
            flush()
            last = cur_n = int(m.group(1))
            cur = _Builder(b, m.group(2).strip(), cur_n, str(cur_n))
            continue
        if cur_n:  # inside a numbered paragraph: sub-labels 12(a) / bare (a)
            sub = _SUB_INLINE.match(b.text)
            if sub and int(sub.group(1)) == cur_n:
                flush()
                cur = _Builder(b, sub.group(3).strip(), cur_n, f"{cur_n}({sub.group(2)})")
                continue
            bare = _SUB_BARE.match(b.text)
            if bare:
                flush()
                cur = _Builder(b, bare.group(2).strip(), cur_n, f"{cur_n}({bare.group(1)})")
                continue
        if cur is None:  # front matter before the first label is paragraph 0 (no author label)
            cur, cur_n = _Builder(b, b.text, 0, None), 0
        else:
            cur.add(b)
    flush()
    return segs


def _positional_segments(blocks: list[Block]) -> list[Segment]:
    return [_Builder(b, b.text, None, None).build() for b in blocks]


# ----------------------------------------------------------------------------- step 5


def _stamp(segs: list[Segment]) -> list[Segment]:
    out: list[Segment] = []
    per_page: dict[int, int] = {}
    for i, s in enumerate(segs, 1):
        pos = None
        if s.page is not None:
            pos = per_page[s.page] = per_page.get(s.page, 0) + 1
        out.append(replace(s, ordinal=i, page_pos=pos))
    return out


def build_segments(blocks: list[Block]) -> tuple[list[Segment], str]:
    """Return (segments, numbering); numbering is "source" or "synthetic"."""
    cleaned = _merge_page_breaks(_strip_bands(_clean(blocks)))
    if not cleaned:
        return [], "synthetic"
    style = _dominant_style(cleaned)
    if style is None:
        return _stamp(_positional_segments(cleaned)), "synthetic"
    return _stamp(_label_segments(cleaned, style)), "source"
