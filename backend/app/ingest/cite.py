"""Render a citation position for a chunk. Pure; used at read time so formats can change freely.

The rule that matters: a paragraph mark (the pilcrow) appears ONLY when the author numbered the
paragraphs. Positions we counted ourselves are spelled out in words and say what they count
("position on page", "position in document"), so nobody quotes them as the author's number.

  author label     p. 4, ¶12 | p. 4, ¶12–13 | pp. 4–5, ¶7 | ¶12 (no page)
  no label, paged  p. 4, paragraph 3 (position on page)
  no label, paged, position on page unknown (older rows)
                   p. 4, paragraph 17 (position in document)
  no label, unpaged paragraph 17 (position in document)
  spreadsheet      Rates, row 12 | Rates, rows 12–15
  slide            slide 4, ¶2 | slide 4, paragraph 2 (position on slide)
  OCR text         anything above + " (OCR)"
"""

_DASH = "–"
_PILCROW = "¶"


def _span(a: int | None, b: int | None) -> str:
    return f"{a}" if b is None or b == a else f"{a}{_DASH}{b}"


def _where(page: int | None, page_end: int | None, slide: bool) -> str:
    if page is None:
        return ""
    if slide:
        return f"slide {page}"
    if page_end is not None and page_end > page:
        return f"pp. {page}{_DASH}{page_end}"
    return f"p. {page}"


def render_citation(
    *,
    page: int | None = None,
    page_end: int | None = None,
    label_start: str | None = None,
    label_end: str | None = None,
    page_pos_start: int | None = None,
    page_pos_end: int | None = None,
    ordinal_start: int | None = None,
    ordinal_end: int | None = None,
    sheet: str | None = None,
    row_start: int | None = None,
    row_end: int | None = None,
    source: str | None = None,
    slide: bool = False,
) -> str:
    if sheet and row_start is not None:
        rows = "row" if row_end is None or row_end == row_start else "rows"
        out = f"{sheet}, {rows} {_span(row_start, row_end)}"
    else:
        where = _where(page, page_end, slide)
        parts = [where] if where else []
        if label_start:
            ends = label_end if label_end and label_end != label_start else None
            parts.append(f"{_PILCROW}{label_start}" + (f"{_DASH}{ends}" if ends else ""))
        elif page_pos_start is not None and page is not None:
            n = "paragraph" if page_pos_end in (None, page_pos_start) else "paragraphs"
            unit = "slide" if slide else "page"
            parts.append(f"{n} {_span(page_pos_start, page_pos_end)} (position on {unit})")
        elif ordinal_start is not None:
            n = "paragraph" if ordinal_end in (None, ordinal_start) else "paragraphs"
            parts.append(f"{n} {_span(ordinal_start, ordinal_end)} (position in document)")
        out = ", ".join(parts)
    if out and source in ("ocr", "mixed"):
        out += " (OCR)"
    return out
