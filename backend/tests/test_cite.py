"""cite.py is pure. The pilcrow must appear only for author-numbered paragraphs."""

from app.ingest.cite import render_citation

PILCROW = "¶"
DASH = "–"


def test_labelled_single_range_and_page_range():
    assert render_citation(page=4, label_start="12", label_end="12") == f"p. 4, {PILCROW}12"
    assert render_citation(page=4, label_start="12", label_end="13") == f"p. 4, {PILCROW}12{DASH}13"
    assert render_citation(page=4, page_end=5, label_start="7") == f"pp. 4{DASH}5, {PILCROW}7"
    assert render_citation(label_start="12") == f"{PILCROW}12"
    assert render_citation(page=4, label_start="12(a)") == f"p. 4, {PILCROW}12(a)"


def test_positional_form_is_visibly_different():
    pos = render_citation(page=4, page_pos_start=3, page_pos_end=3, ordinal_start=40, ordinal_end=40)
    assert pos == "p. 4, paragraph 3 (position on page)"
    many = render_citation(page=4, page_pos_start=3, page_pos_end=4)
    assert many == f"p. 4, paragraphs 3{DASH}4 (position on page)"
    labelled = render_citation(page=4, label_start="3")
    assert PILCROW not in pos and PILCROW not in many  # never the author's mark
    assert pos != labelled and "position" in pos
    # older rows: no position on the page, only the counted ordinal
    assert render_citation(page=4, ordinal_start=17) == "p. 4, paragraph 17 (position in document)"


def test_spreadsheet_row_and_rows():
    assert render_citation(sheet="Rates", row_start=12, row_end=12) == "Rates, row 12"
    assert render_citation(sheet="Rates", row_start=12, row_end=15) == f"Rates, rows 12{DASH}15"
    assert render_citation(sheet="Rates", row_start=7, page=None) == "Rates, row 7"


def test_slide_and_unpaged_forms():
    assert render_citation(page=4, label_start="2", slide=True) == f"slide 4, {PILCROW}2"
    assert (
        render_citation(page=4, page_pos_start=2, slide=True) == "slide 4, paragraph 2 (position on slide)"
    )
    assert render_citation(ordinal_start=17, ordinal_end=17) == "paragraph 17 (position in document)"
    assert render_citation(ordinal_start=17, ordinal_end=19) == f"paragraphs 17{DASH}19 (position in document)"
    assert render_citation(page=3) == "p. 3"
    assert render_citation() == ""


def test_ocr_suffix():
    assert render_citation(page=4, label_start="12", source="ocr") == f"p. 4, {PILCROW}12 (OCR)"
    assert render_citation(page=2, page_pos_start=1, source="mixed") == "p. 2, paragraph 1 (position on page) (OCR)"
    assert render_citation(sheet="S", row_start=1, source="ocr") == "S, row 1 (OCR)"
    assert render_citation(page=4, label_start="12", source="text") == f"p. 4, {PILCROW}12"
    assert render_citation(source="ocr") == ""  # nothing to cite, nothing to annotate
