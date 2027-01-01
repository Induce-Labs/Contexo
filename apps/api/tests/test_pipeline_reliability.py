"""Synthetic extraction, chunking and embedding checks. No database, network or credentials."""
import io
import json
import shutil
import subprocess
import zipfile

import httpx
import pytest

from app.core.errors import AppError
from app.services import document_extraction, extraction_worker
from app.services.document_extraction import ExtractionError, extract_document, searchable_text
from app.services.embeddings import EmbeddingConfig, PartialEmbeddingBatch, request_embeddings
from app.services.hierarchical_chunking import build_chunks, tokens
from app.services.upload_formats import MAX_UPLOAD_BYTES

HAS_TESSERACT = document_extraction._tesseract_executable() is not None


def pdf(*pages: str) -> bytes:
    """A minimal native-text PDF; an empty string makes a page with no text layer."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for n, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 40 700 Td ({text}) Tj ET" if text else ""
        objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * n} 0 R >>")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    start = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode())
    return out.getvalue()


def archive(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zipped:
        for name, body in files.items():
            zipped.writestr(name, body)
    return out.getvalue()


def image(text: str = "") -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    canvas = Image.new("RGB", (900, 200), "white")
    if text:
        ImageDraw.Draw(canvas).text((30, 60), text, fill="black", font=ImageFont.load_default(size=56))
    out = io.BytesIO()
    canvas.save(out, "PNG")
    return out.getvalue()


def extract(raw: bytes, name: str) -> dict:
    return extract_document(raw, filename=name, mime_type="application/octet-stream")


# Extraction: text bearing formats

@pytest.mark.parametrize("name,raw", [
    ("note.txt", b"Heliotrope ledger entry about tyre pressure."),
    ("note.md", b"# Title\n\nHeliotrope ledger entry."),
    ("page.html", b"<html><body><h1>Title</h1><p>Heliotrope ledger entry.</p></body></html>"),
    ("table.csv", b"item,amount\nHeliotrope,42\n"),
    ("native.pdf", pdf("Heliotrope ledger entry on page one.")),
    ("report.docx", archive({
        "[Content_Types].xml": "<Types/>",
        "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             "<w:body><w:p><w:r><w:t>Heliotrope ledger entry.</w:t></w:r></w:p></w:body></w:document>"})),
])
def test_text_formats_extract_their_text(name, raw):
    result = extract(raw, name)
    assert "Heliotrope" in searchable_text(result)
    assert result["extraction"]["status"] == "completed"


def test_large_text_is_extracted_whole():
    raw = ("Heliotrope sentence number with several words in it.\n" * 200_000).encode()
    assert len(raw) > 10_000_000
    assert searchable_text(extract(raw, "big.txt")).count("Heliotrope") == 200_000


# Extraction: empty, unsupported, malformed, oversized

@pytest.mark.parametrize("name,raw,code", [
    ("empty.txt", b"", "invalid_file"),
    ("program.exe", b"MZ\x00\x00", "unsupported_file"),
    ("fake.pdf", b"this is not a pdf", "invalid_file"),
    ("binary.txt", b"\x00\x01\x02", "invalid_file"),
    ("huge.txt", b"a" * (MAX_UPLOAD_BYTES + 1), "file_too_large"),
    ("broken.docx", b"PK\x03\x04truncated", "invalid_file"),
], ids=["empty", "unsupported", "fake-pdf", "binary", "oversized", "broken-docx"])
def test_invalid_uploads_are_rejected(name, raw, code):
    with pytest.raises(AppError) as error:
        extract(raw, name)
    assert error.value.code == code


@pytest.mark.parametrize("name,raw", [
    ("blank.txt", b"   \n\n  "),
    ("damaged.pdf", b"%PDF-1.4\ngarbage with no objects"),
])
def test_unreadable_content_is_an_error_not_an_empty_success(name, raw):
    # ExtractionError is permanent, so the worker does not retry it.
    with pytest.raises(ExtractionError):
        extract(raw, name)


def test_password_protected_pdf_is_refused():
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(pdf("secret"))))
    writer.encrypt("pw", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(ExtractionError, match="Password-protected"):
        extract(out.getvalue(), "locked.pdf")


# OCR

@pytest.mark.skipif(not HAS_TESSERACT, reason="Tesseract is not installed")
def test_image_ocr_reads_text():
    result = extract(image("HELIOTROPE LEDGER"), "sign.png")
    assert "HELIOTROPE" in searchable_text(result).upper()


@pytest.mark.skipif(not HAS_TESSERACT, reason="Tesseract is not installed")
def test_image_without_text_is_nothing_to_extract():
    result = extract(image(), "blank.png")
    assert result["content"] == []
    assert result["extraction"]["message"].startswith("Nothing to extract")


@pytest.mark.skipif(not HAS_TESSERACT, reason="Tesseract is not installed")
def test_corrupt_image_fails():
    with pytest.raises(ExtractionError):
        extract(b"\x89PNG\r\n\x1a\nnot an image", "corrupt.png")


def test_ocr_timeout_is_reported(monkeypatch):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("tesseract", 180)
    monkeypatch.setattr(document_extraction, "_tesseract_executable", lambda: "tesseract")
    monkeypatch.setattr(document_extraction.subprocess, "run", slow)
    with pytest.raises(ExtractionError, match="time limit"):
        extract(image(), "slow.png")


def fake_ocr_tools(monkeypatch, words_by_call):
    calls = iter(words_by_call)

    def run(command, **kwargs):
        if command[0] == "pdftoppm":
            return subprocess.CompletedProcess(command, 0, b"", b"")
        word = next(calls)
        row = f"5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t96\t{word}\n" if word else ""
        header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        return subprocess.CompletedProcess(command, 0, header + row, "")

    monkeypatch.setattr(document_extraction, "_tesseract_executable", lambda: "tesseract")
    monkeypatch.setattr(document_extraction.shutil, "which", lambda name: "pdftoppm")
    monkeypatch.setattr(document_extraction.subprocess, "run", run)


def test_scanned_pdf_uses_ocr(monkeypatch):
    fake_ocr_tools(monkeypatch, ["Heliotrope"])
    result = extract(pdf(""), "scan.pdf")
    assert "Heliotrope" in searchable_text(result)
    assert result["extraction"]["status"] == "completed"


def test_scanned_pdf_with_an_unreadable_page_is_partial(monkeypatch):
    fake_ocr_tools(monkeypatch, ["Heliotrope", ""])
    result = extract(pdf("", ""), "scan.pdf")
    assert result["extraction"]["status"] == "partially_completed"
    assert result["extraction"]["error"]


def test_missing_pdf_renderer_keeps_the_native_pages(monkeypatch):
    """One page without a text layer must not discard the readable pages."""
    monkeypatch.setattr(document_extraction.shutil, "which", lambda name: None)
    result = extract(pdf("Heliotrope native page", ""), "mixed.pdf")
    assert "Heliotrope" in searchable_text(result)
    assert result["extraction"]["status"] == "partially_completed"
    assert "not installed" in result["extraction"]["error"]


def test_scanned_only_pdf_without_renderer_fails_clearly(monkeypatch):
    monkeypatch.setattr(document_extraction.shutil, "which", lambda name: None)
    with pytest.raises(ExtractionError, match="Poppler|unavailable"):
        extract(pdf(""), "scan.pdf")


# Webpages (provider responses are simulated)

def web(monkeypatch, handler):
    real = httpx.Client
    monkeypatch.setattr(extraction_worker.httpx, "Client",
                        lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs))
    return extraction_worker._extract("webpage", "https://example.test/a", "test-key")


def page(**data):
    return lambda request: httpx.Response(200, json={"output": {"data": data}})


def test_webpage_text_is_extracted(monkeypatch):
    result, calls = web(monkeypatch, page(statusCode=200, contentType="text/html", markdown="# T\n\nHeliotrope"))
    assert "Heliotrope" in extraction_worker._text(result)
    assert calls[0]["succeeded"]


@pytest.mark.parametrize("handler,code", [
    (page(statusCode=404, contentType="text/html", markdown="x"), "source_http_404"),
    (page(statusCode=200, contentType="application/zip", markdown="x"), "unsupported_source_content_type"),
    (page(statusCode=200, contentType="text/html", markdown="  "), "source_content_unavailable"),
    (lambda request: httpx.Response(429, json={}), "provider_http_429"),
    (lambda request: httpx.Response(200, text="not json"), "invalid_provider_response"),
])
def test_webpage_failures_are_named(monkeypatch, handler, code):
    with pytest.raises(extraction_worker.AnyAPIRequestError) as error:
        web(monkeypatch, handler)
    assert error.value.code == code


def test_webpage_timeout_is_named(monkeypatch):
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)
    with pytest.raises(extraction_worker.AnyAPIRequestError) as error:
        web(monkeypatch, timeout)
    assert error.value.code == "provider_timeout"


def test_saved_text_without_text_is_not_a_success():
    with pytest.raises(ValueError):
        extraction_worker.saved_text_result({"text": "  "})


# Chunking

def test_chunks_cover_all_text_within_limits():
    words = [f"word{n}" for n in range(6000)]
    text = "\n\n".join(" ".join(words[n:n + 50]) for n in range(0, len(words), 50))
    rows = build_chunks({}, text)
    children = [row for row in rows if row["kind"] == "child"]
    joined = " ".join(row["text"] for row in children)
    assert all(word in joined for word in words)
    assert all(tokens(row["text"]) <= 500 for row in children)
    assert all(tokens(row["text"]) <= 1500 for row in rows)
    assert [row["ordinal"] for row in rows] == list(range(len(rows)))


def test_no_text_makes_no_chunks():
    assert build_chunks({}, "") == []
    assert build_chunks({}, "  \n ") == []


# Embeddings (the provider is simulated; the configured model and dimensions are unchanged)

def test_embedding_configuration_is_the_approved_one():
    assert EmbeddingConfig().key == ("openrouter", "openai/text-embedding-3-small", 1536, "openrouter-v1")


def embed(rows, status=200, model="openai/text-embedding-3-small", texts=("a", "b")):
    handler = lambda request: httpx.Response(status, content=json.dumps({"model": model, "data": rows}))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return request_embeddings(client, "test-key", list(texts))


def vector(size=1536, value=0.5):
    return [value] * size


def test_embeddings_are_returned_in_input_order():
    rows = [{"index": 1, "embedding": vector(value=2.0)}, {"index": 0, "embedding": vector(value=1.0)}]
    assert [v[0] for v in embed(rows)] == [1.0, 2.0]


@pytest.mark.parametrize("bad", [vector(768), vector(value=0.0), [float("nan")] * 1536])
def test_invalid_vectors_are_not_stored(bad):
    with pytest.raises(PartialEmbeddingBatch) as error:
        embed([{"index": 0, "embedding": vector()}, {"index": 1, "embedding": bad}])
    assert list(error.value.vectors) == [0]


def test_a_different_model_is_rejected():
    with pytest.raises(PartialEmbeddingBatch) as error:
        embed([{"index": 0, "embedding": vector()}], model="other-model", texts=("a",))
    assert error.value.vectors == {}


def test_provider_errors_are_raised():
    with pytest.raises(httpx.HTTPStatusError):
        embed([], status=500)
