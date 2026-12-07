"""segments.py is pure: every test builds Block lists by hand."""

import pytest

from app.ingest.chunk import Block
from app.ingest.segments import build_segments


def paged(page, *texts, y=None):
    """Blocks on one page; y=(y0, y1) gives each the same vertical band."""
    return [Block(t, page, y0=y[0] if y else None, y1=y[1] if y else None) for t in texts]


def test_running_headers_and_footers_on_most_pages_are_removed():
    blocks = []
    for p in range(1, 6):
        blocks += [
            Block(f"Decision 2026-{100 + p} CRTC", p, y0=0.02, y1=0.05),
            Block(f"Body text of page {p} which is a real paragraph.", p, y0=0.4, y1=0.5),
            Block(f"Confidential - Rogers - page {p}", p, y0=0.93, y1=0.97),
        ]
    segs, _ = build_segments(blocks)
    texts = [s.text for s in segs]
    assert len(segs) == 5
    assert all(t.startswith("Body text of page") for t in texts)


def test_header_geometry_is_required_when_it_exists():
    # A repeated line in the middle of the page is body text, not a header
    blocks = [Block("Same line in the body.", p, y0=0.4, y1=0.45) for p in range(1, 5)]
    segs, _ = build_segments(blocks)
    assert len(segs) == 4


def test_headers_without_geometry_use_first_and_last_block_of_each_page():
    blocks = []
    for p in range(1, 5):
        blocks += [Block("ACME Corp report", p), Block(f"Real content {p} here.", p), Block(f"Draft {p}", p)]
    segs, _ = build_segments(blocks)
    assert [s.text for s in segs] == [f"Real content {p} here." for p in range(1, 5)]


def test_bare_page_numbers_are_removed():
    blocks = paged(1, "Alpha paragraph.", "7", "- 4 -", "Page 2 of 9", "Page 4", "Omega paragraph.")
    segs, _ = build_segments(blocks)
    assert [s.text for s in segs] == ["Alpha paragraph.", "Omega paragraph."]


def test_paragraph_across_page_break_is_merged_with_page_end():
    blocks = paged(4, "The Commission considers that the proposal would") + paged(
        5, "increase prices for consumers.", "A new unrelated paragraph."
    )
    segs, numbering = build_segments(blocks)
    assert numbering == "synthetic"
    assert segs[0].text == "The Commission considers that the proposal would increase prices for consumers."
    assert (segs[0].page, segs[0].page_end) == (4, 5)
    assert segs[1].page == 5 and segs[1].page_end is None


def test_finished_sentence_is_not_merged_across_pages():
    segs, _ = build_segments(paged(1, "A finished sentence.") + paged(2, "lowercase start."))
    assert len(segs) == 2


def test_numbered_paragraph_continuing_on_next_page_records_page_end():
    blocks = (
        paged(4, "1. One.", "2. Two.", "3. Three.", "4. Four.", "5. Five.", "6. Six.",
              "7. Paragraph seven starts here and")
        + paged(5, "carries on after the page break.", "8. Eight.", "9. Nine.")
    )
    segs, numbering = build_segments(blocks)
    assert numbering == "source"
    seven = next(s for s in segs if s.para_num == 7)
    assert seven.text == "Paragraph seven starts here and carries on after the page break."
    assert (seven.page, seven.page_end, seven.para_label) == (4, 5, "7")


@pytest.mark.parametrize(
    ("style", "make", "label"),
    [
        ("dot", lambda n: f"{n}. Paragraph text {n}.", "12"),
        ("paren", lambda n: f"({n}) Paragraph text {n}.", "12"),
        ("rparen", lambda n: f"{n}) Paragraph text {n}.", "12"),
        ("para", lambda n: f"para {n}. Paragraph text {n}.", "12"),
        ("paragraph", lambda n: f"Paragraph {n}: Paragraph text {n}.", "12"),
    ],
)
def test_label_styles_are_recognised(style, make, label):
    segs, numbering = build_segments([Block(make(n)) for n in range(1, 15)])
    assert numbering == "source", style
    twelve = next(s for s in segs if s.para_num == 12)
    assert twelve.para_label == label
    assert twelve.text == "Paragraph text 12."  # label stripped from the text


def test_sub_labels_inline_and_bare_get_composite_labels():
    texts = [f"{n}. Para {n}." for n in range(1, 12)]
    texts += ["12. The Commission finds that:", "12(a) the first reason;", "(b) the second reason;",
              "13. Thirteen.", "14. Fourteen."]
    segs, numbering = build_segments([Block(t) for t in texts])
    assert numbering == "source"
    labels = [(s.para_num, s.para_label) for s in segs if s.para_num == 12]
    assert labels == [(12, "12"), (12, "12(a)"), (12, "12(b)")]
    assert next(s for s in segs if s.para_label == "12(a)").text == "the first reason;"
    assert [s.para_label for s in segs if s.para_num == 13] == ["13"]


def test_dates_and_amounts_do_not_become_labels():
    blocks = [Block(t, 1) for t in [
        "June 12, 2026", "$4,500.00 per month", "2026. Fiscal year summary.",
        "15. Total charges apply.", "30) days after notice", "(b) a lone list item", "Plain text.",
    ]]
    segs, numbering = build_segments(blocks)
    assert numbering == "synthetic"
    assert all(s.para_label is None and s.para_num is None for s in segs)


def test_years_inside_a_numbered_document_do_not_break_the_sequence():
    texts = ["1. One.", "2. Two.", "2026. A year starts a line.", "3. Three.", "4. Four."]
    segs, numbering = build_segments([Block(t) for t in texts])
    assert numbering == "source"
    assert [s.para_num for s in segs] == [1, 2, 3, 4]
    assert "A year starts a line." in segs[1].text


def test_dominant_label_style_wins_over_list_items():
    texts = ["Intro line"]
    for n in range(1, 9):
        texts.append(f"{n}. Numbered paragraph {n}.")
        if n in (3, 4):
            texts += [f"({i}) list item {i}" for i in (1, 2, 3)]
    segs, numbering = build_segments([Block(t) for t in texts])
    assert numbering == "source"
    paras = [s.para_num for s in segs]
    assert paras[0] == 0 and segs[0].para_label is None  # front matter: no author label
    assert sorted(set(paras)) == [0, 1, 2, 3, 4, 5, 6, 7, 8]
    assert "(2) list item 2" in next(s for s in segs if s.para_num == 3).text  # stays inside para 3


def test_page_positions_restart_on_each_page():
    blocks = paged(1, "One a.", "One b.", "One c.") + paged(2, "Two a.", "Two b.") + paged(3, "Three a.")
    segs, numbering = build_segments(blocks)
    assert numbering == "synthetic"
    assert [(s.page, s.page_pos) for s in segs] == [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (3, 1)]
    assert [s.ordinal for s in segs] == [1, 2, 3, 4, 5, 6]


def test_unpaged_segments_have_ordinals_but_no_page_position():
    segs, _ = build_segments([Block("Alpha."), Block("Beta."), Block("Gamma.")])
    assert [(s.ordinal, s.page_pos) for s in segs] == [(1, None), (2, None), (3, None)]


def test_spreadsheet_rows_are_never_merged_or_stripped():
    blocks = [Block(f"Rates row {n}: a: {n}", sheet="Rates", row=n) for n in (2, 3, 4)]
    segs, _ = build_segments(blocks)
    assert [(s.sheet, s.row) for s in segs] == [("Rates", 2), ("Rates", 3), ("Rates", 4)]


def test_ocr_source_and_confidence_survive_and_mix():
    blocks = [Block("Scanned text here.", 1, source="ocr", ocr_confidence=80.0),
              Block("Typed text here.", 1)]
    segs, _ = build_segments(blocks)
    assert (segs[0].source, segs[0].ocr_confidence) == ("ocr", 80.0)
    assert segs[1].source == "text"
    merged, _ = build_segments(paged(1, "cut sentence that")[:1] + [Block("continues here", 2, source="ocr", ocr_confidence=60.0)])
    assert merged[0].source == "mixed" and merged[0].ocr_confidence == 60.0


def test_empty_input():
    assert build_segments([]) == ([], "synthetic")
    assert build_segments([Block("  "), Block("\u200b")]) == ([], "synthetic")
