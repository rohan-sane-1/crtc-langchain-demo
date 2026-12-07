"""Magic-byte type detection, claimed-vs-detected rejection, and ZIP safety."""

import io
import struct
import warnings
import zipfile

import pytest

from app.ingest import filetype
from app.ingest.archive import ArchiveLimits, MemberError, SafeZip, UnsafeArchive
from tests.fakes import make_docx, make_html, make_pdf, make_zip

# ----------------------------------------------------------------------------- file types


def test_detects_by_content_not_by_name():
    assert filetype.detect_type(make_pdf(["1. hello"])).type == filetype.PDF
    assert filetype.detect_type(make_docx(["hello"])).type == filetype.DOCX
    assert filetype.detect_type(make_html(["hello"])).type == filetype.HTML
    assert filetype.detect_type(make_zip({"a.txt": b"x"})).type == filetype.ZIP
    assert filetype.detect_type(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest").type == filetype.OLE
    assert filetype.detect_type(b"{\\rtf1 hello}").type == filetype.RTF
    assert filetype.detect_type(b"MZ\x90\x00 an executable").type == filetype.UNKNOWN
    assert filetype.detect_type(b"").type == filetype.UNKNOWN
    assert filetype.detect_type(b"plain text, no markup").type == filetype.TEXT
    assert filetype.detect_type(b"a,b,c\n1,2,3\n").type == filetype.TEXT
    assert filetype.detect_type(b"\x00\x01\x02\x03 binary").type == filetype.UNKNOWN
    assert filetype.detect_type(make_zip({"mimetype": b"application/vnd.oasis.opendocument.text",
                                          "META-INF/manifest.xml": b"x"})).type == filetype.ODF
    # HTML fragments that do not open with <html> are still HTML
    assert filetype.detect_type(b'<a href="x">link</a> and text').type == filetype.HTML
    assert filetype.detect_type(b"<span>x</span>").type == filetype.HTML


def test_pdf_with_leading_junk_and_html_with_bom_are_recognised():
    assert filetype.detect_type(b"\n\n" + make_pdf(["x"])).type == filetype.PDF
    assert filetype.detect_type(b"\xef\xbb\xbf  <html><body>x</body></html>").type == filetype.HTML


def test_magic_byte_mismatch_is_rejected():
    html_pretending_to_be_pdf = make_html(["Security check"])
    detected = filetype.detect_type(html_pretending_to_be_pdf)
    claimed = filetype.claimed_type("https://crtc.gc.ca/x/report.pdf", "application/pdf")
    assert claimed == filetype.PDF
    assert filetype.check_type(detected, claimed).startswith("type_mismatch: claimed pdf, detected html")


def test_pdf_pretending_to_be_html_and_exe_pretending_to_be_pdf_are_rejected():
    pdf = filetype.detect_type(make_pdf(["x"]))
    assert filetype.check_type(pdf, filetype.claimed_type("https://crtc.gc.ca/x.htm", None))
    exe = filetype.detect_type(b"MZ\x90\x00\x03")
    assert filetype.check_type(exe, filetype.PDF) == "type_mismatch: claimed pdf, detected unknown"


def test_conflicting_claims_are_a_mismatch_and_absent_claims_are_not():
    claimed = filetype.claimed_type("https://crtc.gc.ca/x.htm", "application/pdf")
    assert claimed == "conflict"
    assert filetype.check_type(filetype.detect_type(make_pdf(["x"])), claimed)
    assert filetype.check_type(filetype.detect_type(make_pdf(["x"])), None) is None
    # octet-stream / .aspx make no claim
    assert filetype.claimed_type("https://x.crtc.gc.ca/Doc.aspx?DMID=1", "application/octet-stream") is None


def test_docx_is_a_zip_container_but_a_plain_zip_is_not_a_docx():
    docx = filetype.detect_type(make_docx(["x"]))
    assert filetype.check_type(docx, filetype.ZIP) is None
    assert filetype.check_type(filetype.detect_type(make_zip({"a": b"x"})), filetype.DOCX) is None
    assert filetype.detect_type(make_zip({"word/document.xml": b"x"})).type == filetype.ZIP


def test_dot_doc_claims_a_word_document_which_may_be_docx_or_ole():
    # 14 of 17 real ".doc" files on the CRTC site are DOCX: a strict equality rule would reject them.
    claimed = filetype.claimed_type("", None, "Reply.doc")
    assert claimed == filetype.WORD
    assert filetype.check_type(filetype.detect_type(make_docx(["x"])), claimed) is None
    assert filetype.check_type(filetype.detect_type(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1x"), claimed) is None
    # Word-exported HTML / RTF are routinely saved as ".doc": accepted...
    assert filetype.check_type(filetype.detect_type(make_html(["x"])), claimed) is None
    assert filetype.check_type(filetype.detect_type(b"{\\rtf1 hi}"), claimed) is None
    # ...but a ".doc" that is really a PDF is still refused.
    assert filetype.check_type(filetype.detect_type(make_pdf(["x"])), claimed)


def test_office_formats_are_detected_and_loose_text_claims_are_accepted():
    from tests.fakes import make_zip as mz

    xlsx = filetype.detect_type(mz({"[Content_Types].xml": b"x", "xl/workbook.xml": b"x"}))
    pptx = filetype.detect_type(mz({"[Content_Types].xml": b"x", "ppt/presentation.xml": b"x"}))
    assert (xlsx.type, pptx.type) == (filetype.XLSX, filetype.PPTX)
    assert filetype.claimed_type("https://x/a.xlsx", None) == filetype.XLSX
    assert filetype.claimed_type("https://x/a.txt", "text/plain") == filetype.TEXT
    # text/plain is a generic label: the more specific extension wins instead of "conflict"
    assert filetype.claimed_type("https://x/a.pdf", "text/plain") == filetype.PDF
    plain = filetype.detect_type(b"just some text")
    assert filetype.check_type(plain, filetype.HTML) is None  # .htm that is plain text
    assert filetype.check_type(plain, filetype.PDF)  # a text error page is not a PDF


# ----------------------------------------------------------------------------- zip safety


def test_normal_zip_lists_and_reads_members():
    data = make_zip({"DM#1 - a.pdf": make_pdf(["1. one"]), "b.html": make_html(["two"])})
    with SafeZip(data) as z:
        assert [e.name for e in z.entries] == ["DM#1 - a.pdf", "b.html"]
        assert filetype.detect_type(z.read(z.entries[0])).type == filetype.PDF


def raw_zip(entries: list[tuple[str, bytes, int]]) -> bytes:
    """entries: (name, data, unix_mode). Lets us forge symlinks and odd names."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = mode << 16
            z.writestr(info, data)
    return buf.getvalue()


@pytest.mark.parametrize(
    "name",
    ["../evil.pdf", "a/../../evil.pdf", "/etc/passwd", "C:/Windows/evil.pdf", "..\\evil.pdf",
     "a\\..\\..\\evil.pdf", "/abs/path.pdf"],  # (zipfile itself truncates names at a NUL byte)
)
def test_zip_slip_is_rejected(name):
    with pytest.raises(UnsafeArchive) as e:
        SafeZip(raw_zip([("fine.pdf", b"x", 0o100644), (name, b"x", 0o100644)]))
    assert e.value.reason == "path_traversal"


def test_symlink_entries_are_rejected():
    with pytest.raises(UnsafeArchive) as e:
        SafeZip(raw_zip([("fine.pdf", b"x", 0o100644), ("link", b"/etc/passwd", 0o120777)]))
    assert e.value.reason == "symlink"


def test_too_many_entries_is_rejected():
    data = make_zip({f"f{i}.txt": b"x" for i in range(30)})
    with pytest.raises(UnsafeArchive) as e:
        SafeZip(data, ArchiveLimits(max_entries=10))
    assert e.value.reason == "too_many_entries"


def test_zip_bomb_by_declared_ratio_is_rejected():
    bomb = make_zip({"zeros.bin": b"\x00" * (50 * 1024 * 1024)})  # ~50 KB compressed
    assert len(bomb) < 200_000
    with pytest.raises(UnsafeArchive) as e:
        SafeZip(bomb)
    assert e.value.reason == "zip_bomb"


def test_total_uncompressed_size_cap():
    data = make_zip({f"{i}.bin": bytes(range(256)) * 1024 for i in range(4)})  # 4 x 256 KB
    with pytest.raises(UnsafeArchive) as e:
        SafeZip(data, ArchiveLimits(max_total_bytes=600 * 1024, max_ratio=10_000))
    assert e.value.reason == "too_large_uncompressed"


def test_lying_headers_are_caught_while_reading():
    """A member whose central directory claims a tiny size but inflates hugely."""
    data = bytearray(make_zip({"zeros.bin": b"\x00" * (20 * 1024 * 1024)}))
    # Patch the central-directory uncompressed size (offset 24 in the CD header) to 1000.
    cd = data.rfind(b"PK\x01\x02")
    struct.pack_into("<I", data, cd + 24, 1000)
    limits = ArchiveLimits(max_member_bytes=5 * 1024 * 1024, max_ratio=10_000)
    with SafeZip(bytes(data), limits) as z:  # passes the header checks...
        with pytest.raises(MemberError) as e:
            z.read(z.entries[0])  # ...but not the real-size check
        assert e.value.code in ("unsafe_member", "corrupt_member")


def test_member_over_cap_is_skipped_not_fatal():
    data = make_zip({"big.bin": bytes(range(256)) * 4096, "small.txt": b"hi"})
    with SafeZip(data, ArchiveLimits(max_member_bytes=100_000, max_ratio=10_000)) as z:
        by = {e.name: e for e in z.entries}
        assert by["big.bin"].skip_reason == "member_too_large"
        assert by["small.txt"].skip_reason is None


def test_encrypted_member_is_password_protected():
    data = bytearray(make_zip({"s.pdf": b"x" * 100}))
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):  # set the "encrypted" flag bit
        i = data.find(sig)
        data[i + off] |= 0x1
    with SafeZip(bytes(data)) as z:
        assert z.entries[0].skip_reason == "password_protected"


def _with_raw_name(placeholder: bytes, raw: bytes) -> bytes:
    """A ZIP whose (local and central) member name bytes are `raw`, with the UTF-8 flag unset."""
    assert len(placeholder) == len(raw)
    data = make_zip({placeholder.decode(): b"x" * 10})
    assert data.count(placeholder) == 2
    return data.replace(placeholder, raw)


def test_member_names_fall_back_from_cp437_to_utf8_then_cp1252():
    utf8 = _with_raw_name(b"cafe_.pdf", "café.pdf".encode())  # UTF-8 bytes, flag unset
    with SafeZip(utf8) as z:
        assert z.entries[0].name == "café.pdf"
    cp1252 = _with_raw_name(b"cafe.pdf", b"caf\xe9.pdf")  # not valid UTF-8: Windows code page
    with SafeZip(cp1252) as z:
        assert z.entries[0].name == "café.pdf"
    flagged = SafeZip(make_zip({"naïve.pdf": b"x"}))  # zipfile sets the UTF-8 flag itself
    assert flagged.entries[0].name == "naïve.pdf"
    flagged.close()


def test_os_junk_members_are_listed_as_junk():
    names = ["__MACOSX/a.pdf", "dir/._a.pdf", ".DS_Store", "x/Thumbs.db", "desktop.ini", "a.pdf"]
    with SafeZip(make_zip({n: b"x" for n in names})) as z:
        by = {e.name: e.skip_reason for e in z.entries}
        assert z.expected_members == 6  # junk is counted: it still gets a row
        assert by["a.pdf"] is None
        assert all(v == "os_junk" for k, v in by.items() if k != "a.pdf")


def test_duplicate_member_names_get_distinct_dup_indexes():
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns about the duplicate name
        with zipfile.ZipFile(buf, "w") as zf:
            for name, body in (("a.pdf", b"one"), ("b.pdf", b"x"), ("a.pdf", b"two"), ("a.pdf", b"three")):
                zf.writestr(name, body)
    with SafeZip(buf.getvalue()) as z:
        assert [(e.name, e.dup_index) for e in z.entries] == [
            ("a.pdf", 1), ("b.pdf", 1), ("a.pdf", 2), ("a.pdf", 3),
        ]
        assert [z.read(e) for e in z.entries] == [b"one", b"x", b"two", b"three"]


def test_crc_error_is_a_member_error_not_an_archive_error():
    stored = bytearray(make_zip({"a.txt": b"A" * 100, "b.txt": b"B" * 100}, compress=zipfile.ZIP_STORED))
    stored[bytes(stored).find(b"A" * 100) + 50] ^= 0xFF
    with SafeZip(bytes(stored)) as z:  # the archive itself opens
        with pytest.raises(MemberError) as e:
            z.read(z.entries[0])
        assert e.value.code == "corrupt_member"
        assert z.read(z.entries[1]) == b"B" * 100  # and the other member is still readable


def test_corrupt_and_non_zip_data_is_refused():
    for junk in (b"not a zip", make_zip({"a": b"x"})[:-30], b""):
        with pytest.raises(UnsafeArchive) as e:
            SafeZip(junk)
        assert e.value.reason == "bad_zip"


# ----------------------------------------------------------------------------- M3: images, OLE/ODF subtypes


def test_images_are_detected_by_magic_bytes():
    from tests import doc_builders as db

    png = db.make_png()
    assert filetype.detect_type(png) == filetype.Detected(filetype.IMAGE, "image/png")
    assert filetype.detect_type(b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 20) == filetype.Detected(
        filetype.IMAGE, "image/jpeg")
    tiff = db.make_tiff([["one"], ["two"]])
    assert tiff[:4] == b"II*\x00"
    assert filetype.detect_type(tiff) == filetype.Detected(filetype.IMAGE, "image/tiff")
    assert filetype.detect_type(b"MM\x00*" + b"\x00" * 20).type == filetype.IMAGE  # big-endian TIFF
    # claims: extension / Content-Type agree with the sniffed type; a PDF called .png does not
    assert filetype.claimed_type("https://x/scan.TIF", None) == filetype.IMAGE
    assert filetype.claimed_type("https://x/a", "image/jpeg") == filetype.IMAGE
    assert filetype.claimed_type("https://x/a.jpeg", "image/jpeg") == filetype.IMAGE
    assert filetype.check_type(filetype.detect_type(png), filetype.claimed_type("https://x/a.png", None)) is None
    pdf = filetype.detect_type(make_pdf(["x"]))
    assert filetype.check_type(pdf, filetype.claimed_type("https://x/a.png", "image/png")).startswith(
        "type_mismatch: claimed image, detected pdf")
    # an HTML error page served as .jpg is a mismatch
    assert filetype.check_type(filetype.detect_type(make_html(["x"])), filetype.IMAGE)


def test_ole_and_odf_subtypes_are_identified():
    from tests import doc_builders as db

    for stream, expected in (("WordDocument", filetype.DOCX), ("Workbook", filetype.XLSX),
                             ("Book", filetype.XLSX), ("PowerPoint Document", filetype.PPTX)):
        data = db.make_ole_stub(stream)
        assert filetype.detect_type(data).type == filetype.OLE
        assert filetype.ole_kind(data) == expected, stream
    assert filetype.ole_kind(db.make_ole_stub(None)) is None  # e.g. a .msg: stays unsupported_type: ole
    assert filetype.ole_kind(db.make_ole_stub("__properties_version1.0")) is None
    # the name must be a directory entry (128-byte aligned), not text that merely contains it
    stray = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"x" * 505 + "WordDocument".encode("utf-16-le") + b"\x00\x00"
    assert filetype.ole_kind(stray) is None
    assert filetype.ole_kind(b"not ole") is None and filetype.ole_kind(b"") is None

    for sub, expected in (("text", filetype.DOCX),
                          ("spreadsheet", filetype.XLSX), ("presentation", filetype.PPTX)):
        data = db.make_odf_stub(sub)
        assert filetype.detect_type(data).type == filetype.ODF
        assert filetype.odf_kind(data) == expected, sub
    assert filetype.odf_kind(db.make_odf_stub("graphics")) is None
    # master/template subtypes (master documents link external sub-documents) are not converted
    for sub in ("text-master", "text-template", "text-web", "spreadsheet-template"):
        assert filetype.odf_kind(db.make_odf_stub(sub)) is None, sub
    assert filetype.odf_kind(make_docx(["x"])) is None  # an OOXML file has no ODF mimetype
    assert filetype.odf_kind(b"junk") is None


# ----------------------------------------------------------------------------- total entry budget (H2)


def _nested_bomb(fanout: int = 40) -> bytes:
    """top -> `fanout` zips -> `fanout` empty files each (the review's probe, scaled down):
    1 + fanout + fanout**2 entries if nothing bounds the total."""
    leaf = make_zip({f"f{i}.txt": b"" for i in range(fanout)})
    mid = make_zip({f"z{i}.zip": leaf for i in range(fanout)})
    return make_zip({f"m{i}.zip": mid for i in range(3)})


def test_total_entries_across_nesting_levels_are_capped():
    from app.ingest.archive import ReadBudget

    limits = ArchiveLimits(max_total_entries=200)
    budget = ReadBudget()
    rows = refused = 0
    reasons: list[str] = []

    def walk(data: bytes, depth: int) -> None:
        nonlocal rows, refused
        try:
            z = SafeZip(data, limits, budget)
        except UnsafeArchive as e:
            refused += 1
            reasons.append(str(e))
            return
        for e in z.entries:
            rows += 1
            m = z.read(e)
            if filetype.detect_type(m).type == filetype.ZIP and depth < 3:
                walk(m, depth + 1)

    walk(_nested_bomb(), 1)
    assert rows <= 200  # unbounded this would be 3 * (1 + 40 + 1600) rows
    assert refused >= 1 and reasons[0].startswith("too_many_entries_total")
    assert budget.entries <= 200


def test_total_entry_cap_is_shared_by_siblings_and_has_a_default():
    from app.ingest.archive import ReadBudget

    data = make_zip({f"f{i}.txt": b"x" for i in range(30)})
    budget = ReadBudget()
    limits = ArchiveLimits(max_total_entries=50)
    SafeZip(data, limits, budget)
    with pytest.raises(UnsafeArchive) as e:
        SafeZip(data, limits, budget)
    assert e.value.reason == "too_many_entries_total"
    assert ArchiveLimits().max_total_entries == 2000


def test_member_names_lose_control_and_bidi_characters():
    data = make_zip({"evil\u202etxt.exe\nforged line": b"x"})
    with SafeZip(data) as z:
        assert z.entries[0].name == "eviltxt.exeforged line"
