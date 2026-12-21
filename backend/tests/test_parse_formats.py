"""The basic formats beyond PDF/DOCX/HTML: txt/csv, RTF, XLSX, PPTX (real sandboxed worker)."""

import io
import zipfile
from pathlib import Path

import pytest

from app.config import get_settings
from app.ingest.parse import ParseFailed, parse_file
from tests import doc_builders as db
from tests.fakes import make_html, make_pdf

CT = '<?xml version="1.0"?><Types/>'
SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DML = "http://schemas.openxmlformats.org/drawingml/2006/main"


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


def make_xlsx(rows: list[list[str]], *, shared: bool = True, name: str = "Rates") -> bytes:
    strings: list[str] = []
    xml_rows = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, val in enumerate(row):
            ref = f"{'ABCDEF'[c]}{r}"
            if val.lstrip("-").isdigit():
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            elif shared:
                strings.append(val)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{val}</t></is></c>')
        xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{SS}"><sheets><sheet name="{name}"/></sheets></workbook>')
        if shared:
            si = "".join(f"<si><t>{s}</t></si>" for s in strings)
            z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{SS}">{si}</sst>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{SS}"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    return buf.getvalue()


def make_pptx(slides: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("ppt/presentation.xml", "<p/>")
        for n, paras in enumerate(slides, 1):
            body = "".join(f"<a:p><a:r><a:t>{p}</a:t></a:r></a:p>" for p in paras)
            z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld xmlns:a="{DML}" xmlns:p="x"><p:t>{body}</p:t></p:sld>')
    return buf.getvalue()


def test_plain_text_is_split_into_paragraphs(tmp_path):
    out = parse_file(write(tmp_path, "a.txt", b"First para\nstill first\n\nSecond para\n"), "text")
    assert [b.text for b in out.blocks] == ["First para\nstill first", "Second para"]


def test_csv_without_blank_lines_is_chunked_not_one_giant_block(tmp_path):
    csv = "\n".join(f"{i},name {i},{'x' * 40}" for i in range(400)).encode()
    out = parse_file(write(tmp_path, "a.csv", csv), "text")
    assert len(out.blocks) > 5 and all(len(b.text) < 3000 for b in out.blocks)


def test_windows_1252_text_is_decoded(tmp_path):
    out = parse_file(write(tmp_path, "a.txt", b"Qu\xe9bec \x93quoted\x94"), "text")
    assert out.blocks[0].text == "Québec “quoted”"


def test_empty_text_is_a_clean_failure(tmp_path):
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "a.txt", b"  \n\n  "), "text")
    assert e.value.code == "empty"


def test_rtf_text_is_extracted_without_control_words(tmp_path):
    rtf = (
        rb"{\rtf1\ansi{\fonttbl{\f0 Times;}}{\*\generator Word;}\pard 1. Hello \b world\b0.\par "
        rb"2. Caf\'e9 " + bytes([92]) + b"u8364? done." + bytes([92]) + b"par}"  # \'e9 = é, 荤 = €
    )
    out = parse_file(write(tmp_path, "a.rtf", rtf), "rtf")
    joined = "\n".join(b.text for b in out.blocks)
    assert "1. Hello world." in joined and "2. Café € done." in joined
    assert "Times" not in joined and "generator" not in joined and "\\" not in joined


@pytest.mark.parametrize("shared", [True, False])
def test_xlsx_rows_become_text_with_sheet_name(tmp_path, shared):
    data = make_xlsx([["Carrier", "Rate"], ["Rogers", "12"], ["Bell", "15"]], shared=shared)
    out = parse_file(write(tmp_path, "a.xlsx", data), "xlsx")
    assert [(b.sheet, b.row, b.text) for b in out.blocks] == [
        ("Rates", 2, "Rates row 2: Carrier: Rogers | Rate: 12"),
        ("Rates", 3, "Rates row 3: Carrier: Bell | Rate: 15"),
    ]


def test_xlsx_with_only_empty_cells_is_empty(tmp_path):
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "a.xlsx", make_xlsx([[]])), "xlsx")
    assert e.value.code == "empty"


def test_pptx_text_by_slide(tmp_path):
    out = parse_file(write(tmp_path, "a.pptx", make_pptx([["Intro", "Point one"], ["Second slide"]])), "pptx")
    assert [(b.page, b.text) for b in out.blocks] == [(1, "Intro"), (1, "Point one"), (2, "Second slide")]
    assert all(b.slide for b in out.blocks)
    assert out.pages == 2


def test_xml_bombs_in_office_files_are_refused(tmp_path):
    evil = (
        '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        f'<sst xmlns="{SS}"><si><t>&b;</t></si></sst>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("xl/sharedStrings.xml", evil)
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{SS}"/>')
    with pytest.raises(ParseFailed) as e:
        parse_file(write(tmp_path, "a.xlsx", buf.getvalue()), "xlsx")
    assert e.value.code == "malformed"


def test_text_after_an_embed_tag_or_unclosed_head_is_kept(tmp_path):
    html = b"<html><head><title>t</title><body><p>1. Before.</p><embed src='x'><p>2. After the embed.</p></body></html>"
    out = parse_file(write(tmp_path, "a.html", html), "html")
    joined = "\n".join(b.text for b in out.blocks)
    assert "1. Before." in joined and "2. After the embed." in joined
    assert "t\n" not in joined  # the <title> text is still dropped
    assert make_html  # (helper imported for symmetry with test_parse.py)


# ----------------------------------------------------------------------------- M3: positions, numbering, rows


def test_pdf_blocks_carry_vertical_position(tmp_path):
    out = parse_file(write(tmp_path, "a.pdf", make_pdf([f"{i}. Paragraph number {i} of the filing." for i in range(1, 6)])), "pdf")
    assert len(out.blocks) == 5
    for b in out.blocks:
        assert b.y0 is not None and b.y1 is not None and 0 <= b.y0 < b.y1 <= 1
    assert [b.y0 for b in out.blocks] == sorted(b.y0 for b in out.blocks)  # top to bottom
    assert out.blocks[-1].y0 > out.blocks[0].y0 + 0.1  # 4 paragraphs lower on the page
    assert all(b.source == "text" and b.ocr_confidence is None for b in out.blocks)
    assert (out.ocr_pages, out.pages_needing_ocr) == (0, 0)


def test_docx_auto_numbering_is_recovered(tmp_path):
    out = parse_file(write(tmp_path, "n.docx", db.make_numbered_docx()), "docx")
    assert [b.text for b in out.blocks] == [
        "1. First paragraph.",
        "2. Second paragraph.",
        "(a) Sub item alpha.",
        "(b) Sub item beta.",
        "3. Third paragraph.",
        "(a) Restarted sub item.",  # a deeper level restarts when a shallower one increments
        "Plain unnumbered paragraph.",
        "Bullet text.",  # bullets carry no label
        "III. Roman item.",  # startOverride 3 on the second list
        "IV. Roman item two.",
    ]
    assert all(b.page is None for b in out.blocks)


def test_docx_style_linked_numbering_is_recovered(tmp_path):
    out = parse_file(write(tmp_path, "s.docx", db.make_style_numbered_docx()), "docx")
    assert [b.text for b in out.blocks] == [
        "Heading without a list.",
        "1. Styled first.",
        "2. Styled second.",
        "(a) Styled sub.",
        "3. Styled third.",  # numbering inherited through basedOn
    ]


def test_docx_table_gives_one_block_per_row(tmp_path):
    nested = db.docx_table([["inner a", "inner b"]])
    body = "".join([
        db.docx_p("Before the table."),
        db.docx_table([["Carrier", "Rate", ""], ["Rogers", "12", "kept"], ["", "", ""], ["Bell", nested, "x"]]),
        db.docx_p("After the table."),
    ])
    out = parse_file(write(tmp_path, "t.docx", db.make_docx_package(body)), "docx")
    assert [b.text for b in out.blocks] == [
        "Before the table.",
        "Carrier | Rate",  # empty cells are dropped, an all-empty row is dropped
        "Rogers | 12 | kept",
        "Bell | inner a | inner b | x",  # nested table flattened into its cell
        "After the table.",
    ]


def test_xlsx_two_sheets_rows_have_sheet_row_and_header_pairs(tmp_path):
    data = db.make_xlsx_workbook({
        "Rates": [["Carrier", "Rate"], ["Rogers", "12"], ["Bell", "15"]],
        "Fees": [[], ["Item", "Fee"], ["Setup", "5", "waived"]],  # header on row 2; a cell with no header
    })
    out = parse_file(write(tmp_path, "w.xlsx", data), "xlsx")
    assert [(b.sheet, b.row, b.text) for b in out.blocks] == [
        ("Rates", 2, "Rates row 2: Carrier: Rogers | Rate: 12"),
        ("Rates", 3, "Rates row 3: Carrier: Bell | Rate: 15"),
        ("Fees", 3, "Fees row 3: Item: Setup | Fee: 5 | C: waived"),
    ]
    assert out.notes == []
    assert not any("Sheet:" in b.text for b in out.blocks)  # the old heading blocks are gone


def test_xlsx_single_row_sheet_is_not_lost(tmp_path):
    out = parse_file(write(tmp_path, "one.xlsx", db.make_xlsx_workbook({"Only": [["Carrier", "Rate"]]})), "xlsx")
    assert [(b.sheet, b.row) for b in out.blocks] == [("Only", 1)]


def test_xlsx_row_cap_adds_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_xlsx_max_rows", 3)
    rows = [["Id", "Name"]] + [[str(i), f"name{i}"] for i in range(1, 11)]
    out = parse_file(write(tmp_path, "big.xlsx", db.make_xlsx_workbook({"Data": rows})), "xlsx")
    assert len(out.blocks) == 3 and out.blocks[-1].row == 4
    assert out.notes == ["rows_capped: 3 of 10 rows indexed"]


def test_html_table_rows_are_blocks(tmp_path):
    html = (
        b"<html><body><p>Intro paragraph.</p>"
        b"<table><tr><th>Name</th><th>Rate</th></tr>"
        b"<tr><td>Rogers</td><td><p>12</p></td></tr>"
        b"<tr><td>Bell<td>15</table>"  # unclosed cells and rows are common in old pages
        b"<ul><li>List item one</li><li>List item two</li></ul><p>After.</p></body></html>"
    )
    out = parse_file(write(tmp_path, "t.html", html), "html")
    assert [b.text for b in out.blocks] == [
        "Intro paragraph.", "Name | Rate", "Rogers | 12", "Bell | 15",
        "List item one", "List item two", "After.",
    ]
