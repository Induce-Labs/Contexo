"""Validate the initial upload allowlist from file contents and extension."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile
import olefile

from app.core.errors import AppError

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class UploadFormat:
    group: str
    mime: str


FORMATS = {
    ".pdf": UploadFormat("pdfs", "application/pdf"),
    ".doc": UploadFormat("documents", "application/msword"),
    ".docx": UploadFormat("documents", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".odt": UploadFormat("documents", "application/vnd.oasis.opendocument.text"),
    ".txt": UploadFormat("text-files", "text/plain"),
    ".md": UploadFormat("text-files", "text/markdown"),
    ".rtf": UploadFormat("text-files", "application/rtf"),
    ".xls": UploadFormat("spreadsheets", "application/vnd.ms-excel"),
    ".xlsx": UploadFormat("spreadsheets", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".csv": UploadFormat("spreadsheets", "text/csv"),
    ".ods": UploadFormat("spreadsheets", "application/vnd.oasis.opendocument.spreadsheet"),
    ".ppt": UploadFormat("presentations", "application/vnd.ms-powerpoint"),
    ".pptx": UploadFormat("presentations", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ".odp": UploadFormat("presentations", "application/vnd.oasis.opendocument.presentation"),
    ".epub": UploadFormat("other", "application/epub+zip"),
    ".html": UploadFormat("other", "text/html"),
    ".htm": UploadFormat("other", "text/html"),
    ".jpg": UploadFormat("images", "image/jpeg"),
    ".jpeg": UploadFormat("images", "image/jpeg"),
    ".png": UploadFormat("images", "image/png"),
    ".webp": UploadFormat("images", "image/webp"),
    ".gif": UploadFormat("images", "image/gif"),
}


def detect_upload_format(filename: str, data: bytes) -> UploadFormat:
    ext = PurePath(filename.replace("\\", "/")).suffix.lower()
    result = FORMATS.get(ext)
    if result is None:
        raise AppError("Unsupported file type.", code="unsupported_file", status_code=415)
    if len(data) > MAX_UPLOAD_BYTES:
        raise AppError("Files must be 25 MB or smaller.", code="file_too_large", status_code=413)
    if not data:
        raise AppError("The file is empty.", code="invalid_file", status_code=422)
    valid = False
    if ext == ".pdf":
        valid = data.startswith(b"%PDF-")
    elif ext in {".jpg", ".jpeg"}:
        valid = data.startswith(b"\xff\xd8\xff")
    elif ext == ".png":
        valid = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext == ".gif":
        valid = data.startswith((b"GIF87a", b"GIF89a"))
    elif ext == ".webp":
        valid = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    elif ext in {".doc", ".xls", ".ppt"}:
        try:
            with olefile.OleFileIO(BytesIO(data)) as ole:
                expected = {".doc": ("WordDocument",), ".xls": ("Workbook", "Book"), ".ppt": ("PowerPoint Document",)}[ext]
                valid = any(ole.exists(name) for name in expected)
        except (OSError, ValueError, TypeError):
            valid = False
    elif ext == ".rtf":
        valid = data.lstrip().startswith(b"{\\rtf")
    elif ext in {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub"}:
        try:
            with ZipFile(BytesIO(data)) as archive:
                names = set(archive.namelist())
                if ext in {".docx", ".xlsx", ".pptx"}:
                    prefix = {".docx": "word/", ".xlsx": "xl/", ".pptx": "ppt/"}[ext]
                    valid = "[Content_Types].xml" in names and any(name.startswith(prefix) for name in names)
                else:
                    info = archive.getinfo("mimetype")
                    valid = info.file_size < 128 and archive.read(info).decode("ascii") == result.mime
        except (BadZipFile, KeyError, UnicodeError, OSError, ValueError):
            valid = False
    else:
        try:
            data.decode("utf-8-sig")
            valid = b"\x00" not in data
        except UnicodeDecodeError:
            valid = False
    if not valid:
        raise AppError("The file contents do not match the selected format.", code="invalid_file", status_code=415)
    return result
