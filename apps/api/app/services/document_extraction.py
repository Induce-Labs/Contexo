"""Local, deterministic parsers for uploaded document and image assets."""
from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Callable
from xml.etree import ElementTree as ET

from app.services.upload_formats import detect_upload_format

Progress = Callable[..., None]


def _tesseract_executable() -> str | None:
    """Locate Tesseract even when the API process inherited a stale Windows PATH."""
    configured = os.environ.get("TESSERACT_CMD", "").strip().strip('"')
    if configured:
        if Path(configured).is_file():
            return configured
        resolved = shutil.which(configured)
        if resolved:
            return resolved

    resolved = shutil.which("tesseract")
    if resolved:
        return resolved

    if os.name == "nt":
        roots = {
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("ProgramW6432", r"C:\Program Files"),
        }
        for root in roots:
            candidate = Path(root) / "Tesseract-OCR" / "tesseract.exe"
            if candidate.is_file():
                return str(candidate)
    return None


class ExtractionError(ValueError):
    """An uploaded file is validly stored but cannot be parsed."""


def _text_block(text: str, kind: str = "paragraph", **source) -> dict:
    return {"type": kind, "text": text, **source}


def _split_text(text: str, *, page: int | None = None) -> list[dict]:
    blocks = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        if re.match(r"^#{1,6}\s+", line):
            blocks.append(_text_block(line.lstrip("# "), "heading", **({"page": page} if page else {})))
        elif len(line) <= 90 and (line.isupper() or (len(line.split()) <= 10 and not re.search(r"[.!?]$", line) and line[:1].isupper())):
            blocks.append(_text_block(line, "heading", **({"page": page} if page else {})))
        elif re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", line):
            blocks.append(_text_block(re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", line), "list_item", **({"page": page} if page else {})))
        else:
            blocks.append(_text_block(line, "paragraph", **({"page": page} if page else {})))
    return blocks


def _ocr_line_records(tsv: str, *, min_confidence: float = 35.0) -> list[tuple[tuple[str,str,str],str]]:
    """Read Tesseract TSV, dropping low-confidence words and symbol-only noise."""
    groups: dict[tuple[str, str, str], list[str]] = {}
    try:
        rows = csv.DictReader(io.StringIO(tsv), delimiter="\t")
        for row in rows:
            if row.get("level") != "5":
                continue
            token = unicodedata.normalize("NFKC", row.get("text") or "").strip()
            if not token:
                continue
            try:
                confidence = float(row.get("conf") or -1)
            except ValueError:
                continue
            if confidence < min_confidence:
                continue
            key = (row.get("block_num", ""), row.get("par_num", ""), row.get("line_num", ""))
            groups.setdefault(key, []).append(token)
    except csv.Error:
        return []

    lines = []
    for key,tokens in groups.items():
        line = " ".join(tokens)
        line = "".join(ch for ch in line if unicodedata.category(ch)[0] != "C")
        line = re.sub(r"[\t ]+", " ", line).strip()
        line = re.sub(r"([.!?,;:|_~])\1{2,}", r"\1\1", line)
        line = line.strip(" |¦")
        if not line:
            continue
        tokens = line.split()
        alphanumeric = sum(ch.isalnum() for ch in line)
        visible = sum(not ch.isspace() for ch in line)
        # Ignore stray marks and repeated one-character specks while keeping
        # valid short labels such as "A", "I", and numeric table values.
        if alphanumeric == 0 or (len(tokens) >= 3 and all(len(token) == 1 for token in tokens)):
            continue
        if visible >= 5 and alphanumeric / visible < 0.4:
            continue
        lines.append((key,line))
    return lines


def _ocr_lines(tsv: str, *, min_confidence: float = 35.0) -> list[str]:
    return [text for _,text in _ocr_line_records(tsv,min_confidence=min_confidence)]


def _ocr_content(tsv: str, *, page: int | None = None, source: str | None = None) -> list[dict]:
    # Tesseract supplies ordered blocks and paragraphs. Do not merge text
    # across those boundaries or discard repeated legitimate lines.
    grouped: list[dict] = []
    for (block_no,paragraph_no,line_no),text in _ocr_line_records(tsv):
        for block in _split_text(text,page=page):
            block.update({"origin":"ocr","ocr_block":block_no,"ocr_paragraph":paragraph_no,"ocr_line":line_no})
            if source:
                block["source"] = source
            grouped.append(block)
    return grouped


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[tuple[str, str]] = []
        self.stack: list[str] = []
        self.current = ""

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.stack.append(tag)
        if tag in {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}:
            self.current = tag

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and tag in self.stack:
            self.stack.remove(tag)
        if tag == self.current:
            self.current = ""

    def handle_data(self, data):
        if not self.stack and data.strip():
            self.parts.append((self.current or "p", " ".join(data.split())))


def _parse_html(raw: bytes) -> list[dict]:
    parser = _HTMLText()
    parser.feed(raw.decode("utf-8", errors="replace"))
    result = []
    for tag, text in parser.parts:
        kind = "heading" if tag.startswith("h") and len(tag) == 2 else "list_item" if tag == "li" else "paragraph"
        result.append(_text_block(text, kind))
    return result


def _zip(raw: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ExtractionError("The document archive is damaged.") from exc


def _xml(archive: zipfile.ZipFile, name: str):
    try:
        return ET.fromstring(archive.read(name))
    except (KeyError, ET.ParseError) as exc:
        raise ExtractionError(f"The document is missing valid {PurePosixPath(name).name} content.") from exc


def _core_properties(archive: zipfile.ZipFile, path: str = "docProps/core.xml") -> dict:
    try:
        root = _xml(archive, path)
    except ExtractionError:
        return {}
    aliases = {"creator": "author", "created": "created_at", "modified": "modified_at", "title": "title", "lastModifiedBy": "modified_by", "subject": "subject"}
    return {aliases.get(el.tag.rsplit("}", 1)[-1], el.tag.rsplit("}", 1)[-1]): el.text for el in root if el.text}


def _docx(raw: bytes) -> tuple[list[dict], dict]:
    with _zip(raw) as z:
        root = _xml(z, "word/document.xml")
        core = _core_properties(z)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        blocks = []
        body = root.find("w:body", ns)
        if body is not None:
            for el in body:
                if el.tag.endswith("}p"):
                    text = "".join(t.text or "" for t in el.findall(".//w:t", ns)).strip()
                    if text:
                        ppr = el.find("w:pPr/w:pStyle", ns)
                        style = ppr.get(f"{{{ns['w']}}}val", "") if ppr is not None else ""
                        num = el.find("w:pPr/w:numPr", ns)
                        kind = "heading" if style.lower().startswith("heading") or style.lower() == "title" else "list_item" if num is not None or "bullet" in style.lower() else "paragraph"
                        blocks.append(_text_block(text, kind, style=style or None))
                elif el.tag.endswith("}tbl"):
                    rows = []
                    for row in el.findall("w:tr", ns):
                        cells = ["".join(t.text or "" for t in cell.findall(".//w:t", ns)).strip() for cell in row.findall("w:tc", ns)]
                        rows.append(cells)
                    if rows:
                        blocks.append({"type": "table", "headers": rows[0], "rows": rows[1:]})
        return blocks, core


def _xlsx(raw: bytes) -> tuple[list[dict], dict]:
    with _zip(raw) as z:
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
        shared = []
        try:
            shared = ["".join(t.text or "" for t in si.findall(".//m:t", ns)) for si in _xml(z, "xl/sharedStrings.xml").findall("m:si", ns)]
        except ExtractionError:
            pass
        wb = _xml(z, "xl/workbook.xml")
        relroot = _xml(z, "xl/_rels/workbook.xml.rels")
        rel_ns = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
        rels = {el.get("Id"): el.get("Target") for el in relroot.findall("r:Relationship", rel_ns)}
        content, sheets = [], []
        for sheet in wb.findall("m:sheets/m:sheet", ns):
            name = sheet.get("name", "Sheet")
            target = rels.get(sheet.get(f"{{{ns['r']}}}id"), "")
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            rows = []
            root = _xml(z, path)
            for row in root.findall(".//m:sheetData/m:row", ns):
                values = []
                for cell in row.findall("m:c", ns):
                    value = cell.find("m:v", ns)
                    inline = cell.find("m:is", ns)
                    raw_value = "".join(t.text or "" for t in inline.findall(".//m:t", ns)) if inline is not None else value.text if value is not None else ""
                    if cell.get("t") == "s" and raw_value:
                        raw_value = shared[int(raw_value)]
                    values.append(raw_value)
                if any(values):
                    rows.append(values)
            if rows:
                content.append({"type": "table", "sheet": name, "headers": rows[0], "rows": rows[1:]})
            sheets.append(name)
        return content, {**_core_properties(z), "sheets": sheets, "sheets_total": len(sheets)}


def _pptx(raw: bytes) -> tuple[list[dict], dict]:
    with _zip(raw) as z:
        slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda p: int(re.search(r"slide(\d+)", p).group(1)))
        content = []
        for number, name in enumerate(slides, 1):
            root = _xml(z, name)
            ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main", "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
            for shape in root.findall(".//p:sp", ns):
                texts = [t.text or "" for t in shape.findall(".//a:t", ns)]
                text = " ".join(x.strip() for x in texts if x.strip())
                if text:
                    is_title = shape.find("p:nvSpPr/p:nvPr/p:ph[@type='title']", ns) is not None or shape.find("p:nvSpPr/p:nvPr/p:ph[@type='ctrTitle']", ns) is not None
                    content.append(_text_block(text, "heading" if is_title else "paragraph", slide=number))
            for table in root.findall(".//a:tbl", ns):
                rows = [["".join(t.text or "" for t in cell.findall(".//a:t", ns)).strip() for cell in row.findall("a:tc", ns)] for row in table.findall("a:tr", ns)]
                if rows:
                    content.append({"type": "table", "slide": number, "headers": rows[0], "rows": rows[1:]})
        return content, {**_core_properties(z), "slides_total": len(slides)}


def _odf(raw: bytes, mime: str) -> tuple[list[dict], dict]:
    with _zip(raw) as z:
        root = _xml(z, "content.xml")
        ns = {"text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0", "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0"}
        content = []
        table_text_ids = {id(child) for table in root.iter() if table.tag.rsplit("}", 1)[-1] == "table" for child in table.iter()}
        for el in root.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag in {"h", "p", "list-item"} and id(el) not in table_text_ids:
                text = " ".join("".join(el.itertext()).split())
                if text:
                    content.append(_text_block(text, "heading" if tag == "h" else "list_item" if tag == "list-item" else "paragraph"))
            elif tag == "table":
                rows = []
                for row in el.findall(".//table:table-row", ns):
                    cells = [" ".join("".join(c.itertext()).split()) for c in row.findall("table:table-cell", ns)]
                    if any(cells): rows.append(cells)
                if rows:
                    content.append({"type": "table", "headers": rows[0], "rows": rows[1:]})
        return content, _core_properties(z, "meta.xml")


def _epub(raw: bytes) -> tuple[list[dict], dict]:
    with _zip(raw) as z:
        files = sorted((n for n in z.namelist() if n.lower().endswith((".html", ".xhtml", ".htm"))))
        content = []
        for number, path in enumerate(files, 1):
            content.extend({**block, "chapter": number, "source": path} for block in _parse_html(z.read(path)))
        return content, {"chapters_total": len(files)}


def _legacy_ole(raw: bytes, filename: str, mime: str) -> tuple[list[dict], dict]:
    try:
        import olefile
        ole = olefile.OleFileIO(io.BytesIO(raw))
        streams = {"/".join(parts): ole.openstream(parts).read() for parts in ole.listdir()}
        ole.close()
    except Exception as exc:
        raise ExtractionError("The legacy Office document is damaged or unsupported.") from exc
    ext = PurePosixPath(filename).suffix.lower()
    payload = b"\n".join(streams.values())
    # Legacy Office binaries embed labels and prose in UTF-16LE or single-byte strings.
    candidates = re.findall(rb"(?:[\x20-\x7e\x09\x0a\x0d]\x00){4,}", payload)
    candidates.extend(re.findall(rb"[\x20-\x7e\x09\x0a\x0d]{8,}", payload))
    strings = []
    for match in candidates:
        text = match.decode("utf-16le" if b"\x00" in match else "latin-1", errors="ignore")
        text = " ".join(text.split())
        if text and text not in strings:
            strings.append(text)
    blocks = [_text_block(s) for s in strings]
    if not blocks:
        raise ExtractionError(f"No readable text was found in this {ext[1:].upper()} file.")
    return blocks, {"legacy_format": ext[1:], "parser": "ole-text-recovery"}


def _ocr(raw: bytes, mime: str, filename: str, progress: Progress) -> tuple[list[dict], dict]:
    tesseract = _tesseract_executable()
    if not tesseract:
        raise ExtractionError("OCR is unavailable: Tesseract was not found. Install it or set TESSERACT_CMD, then restart the API.")
    ext = PurePosixPath(filename).suffix.lower() or ".bin"
    with tempfile.TemporaryDirectory(prefix="contexo-ocr-") as tmp:
        source = f"{tmp}/source{ext}"
        with open(source, "wb") as stream:
            stream.write(raw)
        cmd = [tesseract, source, "stdout", "-l", "eng", "--psm", "6", "tsv"]
        if ext == ".pdf":
            cmd.extend(["--dpi", "300"])
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ExtractionError("OCR exceeded the three minute time limit.") from exc
        if result.returncode:
            raise ExtractionError("OCR could not read this image or scanned PDF.")
        pages = result.stdout.split("\f")
        content = []
        for page, text in enumerate(pages, 1):
            if not text.strip():
                continue
            content.extend(_ocr_content(text, page=page, source=filename))
            progress(stage="structuring_content", pages_completed=page, pages_total=len(pages))
        return content, {"ocr_engine": "tesseract", "ocr_pages": sum(bool(_ocr_lines(x)) for x in pages if x.strip())}


def _ocr_pdf_pages(raw: bytes, filename: str, page_numbers: list[int], total: int, native_pages: int, progress: Progress) -> tuple[list[dict], dict]:
    """Render only scanned pages so native PDF text is never OCRed twice."""
    tesseract, renderer = _tesseract_executable(), shutil.which("pdftoppm")
    if not tesseract or not renderer:
        missing = "Tesseract" if not tesseract else "Poppler (pdftoppm)"
        raise ExtractionError(f"Scanned PDF OCR is unavailable because {missing} is not installed.")
    content, failed_pages, processed = [], [], native_pages
    with tempfile.TemporaryDirectory(prefix="contexo-pdf-ocr-") as tmp:
        source, prefix = f"{tmp}/source.pdf", f"{tmp}/page"
        with open(source, "wb") as stream:
            stream.write(raw)
        for index, page_number in enumerate(page_numbers, 1):
            rendered = f"{prefix}.png"
            try:
                render = subprocess.run([renderer, "-f", str(page_number), "-l", str(page_number), "-singlefile", "-png", "-r", "250", source, prefix], capture_output=True, timeout=60, check=False)
                if render.returncode:
                    failed_pages.append(page_number)
                    progress(stage="running_ocr", pages_completed=processed, pages_total=total)
                    continue
                result = subprocess.run([tesseract, rendered, "stdout", "-l", "eng", "--psm", "6", "tsv"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, check=False)
            except subprocess.TimeoutExpired as exc:
                failed_pages.append(page_number)
                progress(stage="running_ocr", pages_completed=processed, pages_total=total)
                continue
            if result.returncode:
                failed_pages.append(page_number)
                progress(stage="running_ocr", pages_completed=processed, pages_total=total)
                continue
            blocks = _ocr_content(result.stdout, page=page_number, source=filename)
            if not blocks:
                failed_pages.append(page_number)
                progress(stage="running_ocr", pages_completed=processed, pages_total=total)
                continue
            content.extend({**block, "page": page_number, "source": filename} for block in blocks)
            processed += 1
            progress(stage="running_ocr", pages_completed=processed, pages_total=total)
    return content, {"ocr_engine": "tesseract", "ocr_pages": len(page_numbers) - len(failed_pages), "ocr_failed_pages": failed_pages}


def extract_document(raw: bytes, *, filename: str, mime_type: str, progress: Progress | None = None) -> dict:
    progress = progress or (lambda **_: None)
    detected = detect_upload_format(filename, raw)
    ext = PurePosixPath(filename).suffix.lower()
    progress(stage="detecting_format")
    metadata: dict = {}
    content: list[dict]
    page_count = 0
    if ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        progress(stage="running_ocr")
        content, metadata = _ocr(raw, detected.mime, filename, progress)
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as image:
            metadata.update({"width":image.width,"height":image.height,"image_format":image.format})
    elif ext == ".pdf":
        progress(stage="extracting_text")
        try:
            from pypdf import PdfReader
            from pypdf.errors import PyPdfError
        except ImportError as exc:
            raise ExtractionError("PDF extraction requires the pypdf package to be installed.") from exc
        try:
            reader = PdfReader(io.BytesIO(raw), strict=False)
            if reader.is_encrypted:
                raise ExtractionError("Password-protected PDFs are not supported yet.")
            page_count = len(reader.pages)
            content = []
            scanned_pages = []
            for number, page in enumerate(reader.pages, 1):
                text = (page.extract_text() or "").strip()
                if text:
                    content.extend({**block, "page": number} for block in _split_text(text))
                else:
                    scanned_pages.append(number)
                progress(stage="extracting_text", pages_completed=number, pages_total=page_count)
            metadata = {"title": reader.metadata.title if reader.metadata else None, "author": reader.metadata.author if reader.metadata else None, "created_at": reader.metadata.creation_date.isoformat() if reader.metadata and reader.metadata.creation_date else None}
            try:
                import pdfplumber
                with pdfplumber.open(io.BytesIO(raw)) as pdf:
                    for number, page in enumerate(pdf.pages, 1):
                        for table in page.extract_tables() or []:
                            rows = [[cell or "" for cell in row] for row in table if row and any(cell for cell in row)]
                            if rows:
                                content.append({"type": "table", "page": number, "headers": rows[0], "rows": rows[1:]})
            except ImportError:
                pass
            if scanned_pages:
                progress(stage="running_ocr", pages_completed=0, pages_total=page_count)
                native_pages = page_count - len(scanned_pages)
                try:
                    ocr_content, ocr_meta = _ocr_pdf_pages(raw, filename, scanned_pages, page_count, native_pages, progress)
                except ExtractionError:
                    # OCR tools are missing. Keep the pages that have a text layer and report the rest.
                    if not content:
                        raise
                    ocr_content, ocr_meta = [], {"ocr_failed_pages": scanned_pages, "ocr_unavailable": True}
                content.extend(ocr_content)
                metadata.update(ocr_meta)
            content.sort(key=lambda block: block.get("page",0))
        except PyPdfError as exc:
            # A damaged file stays damaged, so this must not be retried.
            raise ExtractionError("This PDF is damaged and could not be read.") from exc
    elif ext in {".txt", ".md"}:
        content = _split_text(raw.decode("utf-8-sig", errors="replace"))
    elif ext in {".html", ".htm"}:
        content = _parse_html(raw)
    elif ext == ".csv":
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
        content = [{"type": "table", "headers": rows[0], "rows": rows[1:]}] if rows else []
        metadata = {"rows_total": max(0, len(rows) - 1)}
    elif ext == ".rtf":
        plain = raw.decode("latin-1", errors="replace")
        plain = re.sub(r"\\'[0-9a-fA-F]{2}", " ", plain)
        plain = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", plain)
        content = _split_text(re.sub(r"[{}]", " ", plain))
    elif ext == ".docx": content, metadata = _docx(raw)
    elif ext == ".xlsx": content, metadata = _xlsx(raw)
    elif ext == ".pptx": content, metadata = _pptx(raw)
    elif ext in {".odt", ".ods", ".odp"}: content, metadata = _odf(raw, detected.mime)
    elif ext == ".epub": content, metadata = _epub(raw)
    elif ext in {".doc", ".xls", ".ppt"}: content, metadata = _legacy_ole(raw, filename, detected.mime)
    else:
        raise ExtractionError(f"No extraction parser is configured for {ext or 'this file type'}.")
    image_without_text = ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"} and not content
    if not content and not image_without_text:
        raise ExtractionError("No readable text or structured content was found in this file.")
    if image_without_text:
        metadata["text_detected"] = False
    now = datetime.now(timezone.utc).isoformat()
    total = page_count or metadata.get("slides_total") or metadata.get("chapters_total") or metadata.get("sheets_total") or metadata.get("ocr_pages") or 0
    if total and not page_count:
        progress(stage="extracting_text", pages_completed=total, pages_total=total)
    progress(stage="structuring_content", pages_completed=total, pages_total=total)
    failed_pages = metadata.get("ocr_failed_pages", [])
    return {
        "document": {"title": metadata.get("title") or PurePosixPath(filename).stem, "filename": filename, "format": ext.lstrip("."), "mime_type": detected.mime,
                     "metadata": metadata},
        "content": content,
        "extraction": {"status": "partially_completed" if failed_pages else "completed", "pages_processed": max(0, total - len(failed_pages)), "content_blocks": len(content),
                       "error": (f"OCR is not installed on the server, so {len(failed_pages)} page(s) without text were not read."
                                 if metadata.get("ocr_unavailable") else
                                 f"OCR failed on {len(failed_pages)} scanned page(s)." if failed_pages else None),
                       "message": "Nothing to extract: no readable text was detected in this image." if image_without_text else None,
                       "engine": "tesseract+local-parsers" if metadata.get("ocr_engine") else "local-parsers", "completed_at": now},
    }


def searchable_text(document: dict) -> str:
    chunks = []
    for block in document.get("content", []):
        if block.get("type") == "table":
            chunks.extend(str(cell) for row in [block.get("headers", []), *block.get("rows", [])] for cell in row)
        else:
            chunks.append(str(block.get("text", "")))
    return "\n".join(x for x in chunks if x.strip())
