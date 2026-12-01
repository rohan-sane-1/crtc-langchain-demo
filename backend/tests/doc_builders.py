"""Fixture builders for the parser tests (M3): numbered DOCX, DOCX tables, multi-sheet XLSX,
scanned/mixed PDFs, PNG/TIFF images and OLE stubs. Everything is generated in memory."""

import io
import struct
import zipfile
from xml.sax.saxutils import escape

import pymupdf

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_CT = "application/vnd.openxmlformats-officedocument"
_REL = R_NS


def _content_types(overrides: dict[str, str]) -> str:
    """A valid [Content_Types].xml (LibreOffice refuses a package without one)."""
    items = "".join(f'<Override PartName="/{n}" ContentType="{t}"/>' for n, t in overrides.items())
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{CT_NS}"><Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{items}</Types>'
    )


def _rels(targets: list[tuple[str, str]]) -> str:
    items = "".join(
        f'<Relationship Id="rId{i}" Type="{t}" Target="{target}"/>'
        for i, (t, target) in enumerate(targets, 1)
    )
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL_NS}">{items}</Relationships>'


# --------------------------------------------------------------------------- DOCX


def _run(text: str) -> str:
    return f"<w:r><w:t>{escape(text)}</w:t></w:r>"


def docx_p(text: str, *, num_id: int | None = None, ilvl: int | None = None,
           style: str | None = None) -> str:
    """A ``w:p``; ``num_id``/``ilvl`` give direct numbering, ``style`` a paragraph style."""
    ppr = ""
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    if num_id is not None or ilvl is not None:
        ppr += "<w:numPr>"
        if ilvl is not None:
            ppr += f'<w:ilvl w:val="{ilvl}"/>'
        if num_id is not None:
            ppr += f'<w:numId w:val="{num_id}"/>'
        ppr += "</w:numPr>"
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{_run(text)}</w:p>"


def docx_table(rows: list[list[str]]) -> str:
    out = []
    for row in rows:
        cells = "".join(f"<w:tc>{c if c.startswith('<w:') else docx_p(c)}</w:tc>" for c in row)
        out.append(f"<w:tr>{cells}</w:tr>")
    return f"<w:tbl>{''.join(out)}</w:tbl>"


def make_docx_package(body: str, *, numbering: str | None = None, styles: str | None = None) -> bytes:
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        overrides = {"word/document.xml": f"{_CT}.wordprocessingml.document.main+xml"}
        doc_rels: list[tuple[str, str]] = []
        if numbering is not None:
            overrides["word/numbering.xml"] = f"{_CT}.wordprocessingml.numbering+xml"
            doc_rels.append((f"{_REL}/numbering", "numbering.xml"))
        if styles is not None:
            overrides["word/styles.xml"] = f"{_CT}.wordprocessingml.styles+xml"
            doc_rels.append((f"{_REL}/styles", "styles.xml"))
        z.writestr("[Content_Types].xml", _content_types(overrides))
        z.writestr("_rels/.rels", _rels([(f"{_REL}/officeDocument", "word/document.xml")]))
        z.writestr("word/_rels/document.xml.rels", _rels(doc_rels))
        z.writestr("word/document.xml", document)
        if numbering is not None:
            z.writestr("word/numbering.xml", f'<w:numbering xmlns:w="{W_NS}">{numbering}</w:numbering>')
        if styles is not None:
            z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W_NS}">{styles}</w:styles>')
    return buf.getvalue()


def _lvl(il: int, fmt: str, text: str, *, start: int = 1, pstyle: str | None = None) -> str:
    ps = f'<w:pStyle w:val="{pstyle}"/>' if pstyle else ""
    return (f'<w:lvl w:ilvl="{il}"><w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/>'
            f'{ps}<w:lvlText w:val="{text}"/></w:lvl>')


# abstractNum 0: "1." / "(a)" / "(i)", a bullet list (abstractNum 2) and an upper-roman list
# (abstractNum 1). numId 1 -> 0, numId 2 -> 1 (startOverride 3), numId 3 -> 2 (bullets).
NUMBERING_XML = (
    '<w:abstractNum w:abstractNumId="0">'
    + _lvl(0, "decimal", "%1.", pstyle="Para")
    + _lvl(1, "lowerLetter", "(%2)", pstyle="SubPara")
    + _lvl(2, "lowerRoman", "(%3)")
    + "</w:abstractNum>"
    '<w:abstractNum w:abstractNumId="1">' + _lvl(0, "upperRoman", "%1.") + "</w:abstractNum>"
    '<w:abstractNum w:abstractNumId="2">' + _lvl(0, "bullet", "•") + "</w:abstractNum>"
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    '<w:num w:numId="2"><w:abstractNumId w:val="1"/>'
    '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="3"/></w:lvlOverride></w:num>'
    '<w:num w:numId="3"><w:abstractNumId w:val="2"/></w:num>'
)

STYLES_XML = (
    '<w:style w:type="paragraph" w:styleId="Para"><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="SubPara"><w:basedOn w:val="Para"/>'
    '<w:pPr><w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading"><w:basedOn w:val="Para"/></w:style>'
)


def make_numbered_docx() -> bytes:
    """Word auto-numbering with direct numPr: 1., 2., (a), (b), 3., (a) again, a plain paragraph,
    a bullet (no label), an upper-roman list started at III, and an unnumbered paragraph."""
    body = "".join([
        docx_p("First paragraph.", num_id=1, ilvl=0),
        docx_p("Second paragraph.", num_id=1, ilvl=0),
        docx_p("Sub item alpha.", num_id=1, ilvl=1),
        docx_p("Sub item beta.", num_id=1, ilvl=1),
        docx_p("Third paragraph.", num_id=1, ilvl=0),
        docx_p("Restarted sub item.", num_id=1, ilvl=1),
        docx_p("Plain unnumbered paragraph."),
        docx_p("Bullet text.", num_id=3, ilvl=0),
        docx_p("Roman item.", num_id=2, ilvl=0),
        docx_p("Roman item two.", num_id=2, ilvl=0),
    ])
    return make_docx_package(body, numbering=NUMBERING_XML, styles=STYLES_XML)


def make_style_numbered_docx() -> bytes:
    """Numbering that exists only through paragraph styles (no numPr on the paragraphs)."""
    body = "".join([
        docx_p("Heading without a list."),
        docx_p("Styled first.", style="Para"),
        docx_p("Styled second.", style="Para"),
        docx_p("Styled sub.", style="SubPara"),
        docx_p("Styled third.", style="Heading"),  # inherits numbering through basedOn
    ])
    return make_docx_package(body, numbering=NUMBERING_XML, styles=STYLES_XML)


# --------------------------------------------------------------------------- XLSX


def make_xlsx_workbook(sheets: dict[str, list[list[str]]]) -> bytes:
    """``sheets``: name -> rows (a row is a list of cell strings; an empty list is an empty row that
    still consumes its row number). Numeric-looking cells are stored as numbers."""
    shared: list[str] = []
    sheet_xml = []
    for rows in sheets.values():
        xml_rows = []
        for r, row in enumerate(rows, 1):
            if not row:
                continue
            cells = []
            for c, val in enumerate(row):
                ref = f"{'ABCDEFGH'[c]}{r}"
                if val.lstrip("-").isdigit():
                    cells.append(f'<c r="{ref}"><v>{val}</v></c>')
                else:
                    shared.append(val)
                    cells.append(f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>')
            xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
        sheet_xml.append(f'<worksheet xmlns="{SS_NS}"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        overrides = {
            "xl/workbook.xml": f"{_CT}.spreadsheetml.sheet.main+xml",
            "xl/sharedStrings.xml": f"{_CT}.spreadsheetml.sharedStrings+xml",
        }
        wb_rels = [(f"{_REL}/sharedStrings", "sharedStrings.xml")]
        for i in range(1, len(sheet_xml) + 1):
            overrides[f"xl/worksheets/sheet{i}.xml"] = f"{_CT}.spreadsheetml.worksheet+xml"
            wb_rels.append((f"{_REL}/worksheet", f"worksheets/sheet{i}.xml"))
        z.writestr("[Content_Types].xml", _content_types(overrides))
        z.writestr("_rels/.rels", _rels([(f"{_REL}/officeDocument", "xl/workbook.xml")]))
        z.writestr("xl/_rels/workbook.xml.rels", _rels(wb_rels))
        # sheet rIds: sharedStrings is rId1, sheet i is rId{i+1}
        names = "".join(
            f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i + 1}"/>'
            for i, n in enumerate(sheets, 1)
        )
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{SS_NS}" xmlns:r="{R_NS}"><sheets>{names}</sheets></workbook>',
        )
        si = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{SS_NS}">{si}</sst>')
        for i, xml in enumerate(sheet_xml, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", xml)
    return buf.getvalue()


# --------------------------------------------------------------------------- scanned pages


SCAN_LINES = [
    "The Commission approves the tariff amendment.",
    "Wholesale roaming rates remain unchanged.",
    "Parties may file comments within thirty days.",
]


def _render_text_png(lines: list[str], *, dpi: int = 200) -> bytes:
    """A clean, large black-on-white image of text (what a good scan looks like)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=220)
    for i, line in enumerate(lines):
        page.insert_text((40, 50 + i * 50), line, fontsize=20)
    png = page.get_pixmap(dpi=dpi).tobytes("png")
    doc.close()
    return png


def make_png(lines: list[str] | None = None) -> bytes:
    return _render_text_png(SCAN_LINES if lines is None else lines)


def make_blank_png() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=100)
    png = page.get_pixmap(dpi=150).tobytes("png")
    doc.close()
    return png


def make_tiff(pages: list[list[str]]) -> bytes:
    """A multi-page TIFF, one frame per entry (Pillow builds the container)."""
    from PIL import Image

    frames = [Image.open(io.BytesIO(_render_text_png(lines))).convert("L") for lines in pages]
    buf = io.BytesIO()
    frames[0].save(buf, "TIFF", save_all=True, append_images=frames[1:])
    return buf.getvalue()


def make_scanned_pdf(pages: list[list[str]] | None = None) -> bytes:
    """A PDF whose pages are pictures of text: no text layer at all."""
    out = pymupdf.open()
    for lines in pages or [SCAN_LINES]:
        page = out.new_page(width=595, height=220)
        page.insert_image(page.rect, stream=_render_text_png(lines))
    data = out.tobytes()
    out.close()
    return data


def make_mixed_pdf(text_lines: list[str], scan_lines: list[str]) -> bytes:
    """Page 1 has a real text layer, page 2 is a picture of text."""
    out = pymupdf.open()
    p1 = out.new_page(width=595, height=220)
    for i, line in enumerate(text_lines):
        p1.insert_text((40, 50 + i * 50), line, fontsize=14)
    p2 = out.new_page(width=595, height=220)
    p2.insert_image(p2.rect, stream=_render_text_png(scan_lines))
    data = out.tobytes()
    out.close()
    return data


# --------------------------------------------------------------------------- legacy stubs


def make_ole_stub(stream: str | None) -> bytes:
    """Bytes that look like an OLE compound file whose directory contains the stream named
    ``stream`` (e.g. "WordDocument"). Not a readable document: only for type detection."""
    header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504  # 512-byte header
    entries = [("Root Entry", 5)]
    if stream:
        entries.append((stream, 2))
    directory = b""
    for name, kind in entries:
        raw = name.encode("utf-16-le") + b"\x00\x00"
        directory += raw.ljust(64, b"\x00") + struct.pack("<HBB", len(raw), kind, 1) + b"\x00" * 60
    return header + directory.ljust(512, b"\x00")


def make_odf_stub(subtype: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", f"application/vnd.oasis.opendocument.{subtype}")
        z.writestr("META-INF/manifest.xml", "<manifest/>")
    return buf.getvalue()
