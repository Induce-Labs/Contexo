from __future__ import annotations

from io import BytesIO
import shutil
import struct
import zlib
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from app.services.document_extraction import _ocr_content, _ocr_lines, extract_document, searchable_text


def archive(files: dict[str, str]) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as package:
        for name, content in files.items():
            package.writestr(name, content)
    return buffer.getvalue()


def test_markdown_keeps_headings_and_lists():
    result = extract_document(b"# Research\n\nA useful paragraph.\n- One item", filename="notes.md", mime_type="text/markdown")
    assert result["document"]["format"] == "md"
    assert [block["type"] for block in result["content"]] == ["heading", "paragraph", "list_item"]
    assert "A useful paragraph." in searchable_text(result)


def test_csv_is_structured_as_table():
    result = extract_document(b"Name,Count\nAda,3\n", filename="data.csv", mime_type="text/csv")
    assert result["content"] == [{"type": "table", "headers": ["Name", "Count"], "rows": [["Ada", "3"]]}]


def test_html_omits_script_content_and_preserves_headings():
    raw = b"<h1>Overview</h1><script>secret()</script><p>Visible text</p>"
    result = extract_document(raw, filename="page.html", mime_type="text/html")
    assert result["content"] == [{"type": "heading", "text": "Overview"}, {"type": "paragraph", "text": "Visible text"}]


def test_docx_extracts_heading_paragraph_and_table():
    raw = archive({"[Content_Types].xml": "<Types/>", "word/document.xml": '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
      <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Overview</w:t></w:r></w:p>
      <w:p><w:r><w:t>Body content</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Key</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Value</w:t></w:r></w:p></w:tc></w:tr>
      <w:tr><w:tc><w:p><w:r><w:t>Owner</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Ada</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      <w:sectPr/></w:body></w:document>'''})
    result = extract_document(raw, filename="report.docx", mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert [x["type"] for x in result["content"]] == ["heading", "paragraph", "table"]
    assert result["content"][2]["rows"] == [["Owner", "Ada"]]


def test_xlsx_extracts_sheet_and_rows():
    raw = archive({
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": '''<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Metrics" sheetId="1" r:id="rId1"/></sheets></workbook>''',
        "xl/_rels/workbook.xml.rels": '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>''',
        "xl/worksheets/sheet1.xml": '''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
          <row r="1"><c r="A1" t="inlineStr"><is><t>Name</t></is></c><c r="B1" t="inlineStr"><is><t>Count</t></is></c></row>
          <row r="2"><c r="A2" t="inlineStr"><is><t>Ada</t></is></c><c r="B2"><v>3</v></c></row>
          </sheetData></worksheet>''',
    })
    result = extract_document(raw, filename="metrics.xlsx", mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert result["content"] == [{"type": "table", "sheet": "Metrics", "headers": ["Name", "Count"], "rows": [["Ada", "3"]]}]


def test_pptx_keeps_slide_references():
    raw = archive({"[Content_Types].xml": "<Types/>", "ppt/slides/slide1.xml": '''<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>Quarterly Update</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'''})
    result = extract_document(raw, filename="deck.pptx", mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")
    assert result["content"] == [{"type": "heading", "text": "Quarterly Update", "slide": 1}]


@pytest.mark.parametrize("ext,mime", [
    ("odt", "application/vnd.oasis.opendocument.text"),
    ("ods", "application/vnd.oasis.opendocument.spreadsheet"),
    ("odp", "application/vnd.oasis.opendocument.presentation"),
])
def test_open_document_formats_keep_content(ext, mime):
    raw = archive({"mimetype": mime, "content.xml": '''<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text><text:h>Summary</text:h><text:p>Plain content</text:p></office:text></office:body></office:document-content>'''})
    result = extract_document(raw, filename=f"report.{ext}", mime_type=mime)
    assert [x["type"] for x in result["content"]] == ["heading", "paragraph"]


def test_epub_extracts_chapter_source_reference():
    raw = archive({"mimetype": "application/epub+zip", "OEBPS/chapter1.xhtml": "<h1>Chapter One</h1><p>Readable prose</p>"})
    result = extract_document(raw, filename="book.epub", mime_type="application/epub+zip")
    assert result["content"][0]["chapter"] == 1
    assert result["content"][0]["source"] == "OEBPS/chapter1.xhtml"


def test_rtf_control_words_are_removed():
    result = extract_document(b"{\\rtf1\\ansi Hello \\b world\\b0}", filename="note.rtf", mime_type="application/rtf")
    assert "Hello" in searchable_text(result)
    assert "world" in searchable_text(result)


def test_encrypted_or_invalid_documents_fail_cleanly():
    try:
        extract_document(b"", filename="empty.txt", mime_type="text/plain")
    except Exception as exc:
        assert "empty" in str(exc).lower()
    else:
        raise AssertionError("empty file should be rejected")


def _png_text_test() -> bytes:
    glyphs = {
        "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
        "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
        "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    }
    scale, width, height = 14, 4 * 6 * 14, 9 * 14
    pixels = [[255] * width for _ in range(height)]
    for letter_index, letter in enumerate("TEST"):
        for y, row in enumerate(glyphs[letter]):
            for x, pixel in enumerate(row):
                if pixel == "1":
                    for dy in range(scale):
                        for dx in range(scale):
                            pixels[(y + 1) * scale + dy][(letter_index * 6 + x) * scale + dx] = 0
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + bytes(row) for row in pixels)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract OCR is not installed")
def test_image_ocr_extracts_printed_text():
    result = extract_document(_png_text_test(), filename="label.png", mime_type="image/png")
    assert "TEST" in searchable_text(result).upper()
    assert result["document"]["metadata"]["ocr_engine"] == "tesseract"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract OCR is not installed")
@pytest.mark.parametrize(("ext","codec","mime"), [
    ("jpg","JPEG","image/jpeg"), ("jpeg","JPEG","image/jpeg"),
    ("gif","GIF","image/gif"), ("webp","WEBP","image/webp"),
])
def test_remaining_image_formats(ext,codec,mime):
    image=Image.open(BytesIO(_png_text_test())).convert("RGB")
    buffer=BytesIO()
    image.save(buffer,format=codec)
    result=extract_document(buffer.getvalue(),filename=f"label.{ext}",mime_type=mime)
    assert "TEST" in searchable_text(result).upper()


@pytest.mark.parametrize(("filename","mime","raw"), [
    ("notes.txt","text/plain",b"Phase nine plain text"),
    ("notes.htm","text/html",b"<main>Phase nine plain text</main>"),
])
def test_remaining_text_formats(filename,mime,raw):
    assert "Phase nine plain text" in searchable_text(extract_document(raw,filename=filename,mime_type=mime))


def compound_file(stream_name):
    """Minimal valid CFB container with an ordinary 4 KiB named stream."""
    free,end,fat=0xFFFFFFFF,0xFFFFFFFE,0xFFFFFFFD
    header=bytearray(512)
    header[:8]=bytes.fromhex("D0CF11E0A1B11AE1")
    struct.pack_into("<HHHHH",header,24,0x3E,3,0xFFFE,9,6)
    struct.pack_into("<IIIIIIIII",header,40,0,1,0,0,4096,end,0,end,0)
    struct.pack_into("<109I",header,76,9,*([free]*108))

    def entry(name,kind,start,size,child=free):
        result=bytearray(128)
        encoded=(name+"\0").encode("utf-16le")
        result[:len(encoded)]=encoded
        struct.pack_into("<HBBIII",result,64,len(encoded),kind,1,free,free,child)
        struct.pack_into("<IQ",result,116,start,size)
        return result

    directory=entry("Root Entry",5,end,0,1)+entry(stream_name,2,1,4096)+bytes(256)
    content=b"Phase nine legacy Office recovery marker".ljust(4096,b"\0")
    allocation=struct.pack("<128I",end,*range(2,9),end,fat,*([free]*118))
    return bytes(header)+directory+content+allocation


@pytest.mark.parametrize(("ext","stream","mime"), [
    ("doc","WordDocument","application/msword"),
    ("xls","Workbook","application/vnd.ms-excel"),
    ("ppt","PowerPoint Document","application/vnd.ms-powerpoint"),
])
def test_legacy_office_text_recovery(ext,stream,mime):
    result=extract_document(compound_file(stream),filename=f"legacy.{ext}",mime_type=mime)
    assert "Phase nine legacy Office recovery marker" in searchable_text(result)
    assert result["document"]["metadata"]["parser"]=="ole-text-recovery"


def test_ocr_cleanup_drops_symbols_and_low_confidence_tokens():
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
    rows = [
        "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t92\tClean",
        "5\t1\t1\t1\t1\t2\t11\t0\t10\t10\t88\tstructure",
        "5\t1\t2\t1\t1\t1\t0\t20\t5\t5\t95\t|",
        "5\t1\t3\t1\t1\t1\t0\t30\t10\t10\t18\tnoise",
        "5\t1\t4\t1\t1\t1\t0\t40\t5\t5\t90\t_",
    ]
    tsv = header + "\n" + "\n".join(rows)
    assert _ocr_lines(tsv) == ["Clean structure"]
    blocks = _ocr_content(tsv, page=2, source="scan.png")
    assert blocks == [{"type": "heading", "text": "Clean structure", "page": 2, "source": "scan.png",
                       "origin":"ocr","ocr_block":"1","ocr_paragraph":"1","ocr_line":"1"}]


def text_pdf() -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 24 Tf 72 720 Td (Native PDF text) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def scanned_pdf(text: str) -> bytes:
    image = Image.new("RGB", (1100, 360), "white")
    ImageDraw.Draw(image).text((80, 120), text, fill="black", font_size=96)
    output = BytesIO()
    image.save(output, format="PDF", resolution=200)
    return output.getvalue()


def combine_pdfs(*sources: bytes) -> bytes:
    writer = PdfWriter()
    for source in sources:
        for page in PdfReader(BytesIO(source)).pages:
            writer.add_page(page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_text_pdf_keeps_page_references_and_metadata():
    result = extract_document(text_pdf(), filename="report.pdf", mime_type="application/pdf")
    assert result["extraction"]["pages_processed"] == 1
    assert "Native PDF text" in searchable_text(result)
    assert result["content"][0]["page"] == 1


@pytest.mark.skipif(not shutil.which("tesseract") or not shutil.which("pdftoppm"), reason="Tesseract/Poppler OCR tools are not installed")
def test_mixed_pdf_uses_native_text_and_ocr_only_on_scanned_page():
    raw = combine_pdfs(text_pdf(), scanned_pdf("SCANNED PAGE"))
    result = extract_document(raw, filename="mixed.pdf", mime_type="application/pdf")
    assert "Native PDF text" in searchable_text(result)
    assert "SCANNED PAGE" in searchable_text(result).upper()
    assert {block.get("page") for block in result["content"]} >= {1, 2}
    assert result["document"]["metadata"]["ocr_pages"] == 1
