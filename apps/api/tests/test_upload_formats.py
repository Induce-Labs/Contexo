import pytest

from app.core.errors import AppError
from app.services.upload_formats import MAX_UPLOAD_BYTES, detect_upload_format
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import create_app
from fastapi.testclient import TestClient


def test_detect_supported_images_and_pdf() -> None:
    assert detect_upload_format("photo.PNG", b"\x89PNG\r\n\x1a\nrest").group == "images"
    assert detect_upload_format("report.pdf", b"%PDF-1.7\n").group == "pdfs"


def test_reject_mismatched_unsupported_and_large_files() -> None:
    for name, data in [("photo.png", b"not a png"), ("program.exe", b"MZ"), ("file.txt", b"x" * (MAX_UPLOAD_BYTES + 1))]:
        with pytest.raises(AppError):
            detect_upload_format(name, data)


def test_reject_svg_and_binary_text() -> None:
    for name, data in [("image.svg", b"<svg/>"), ("file.txt", b"hello\x00world")]:
        with pytest.raises(AppError):
            detect_upload_format(name, data)


def test_upload_requires_auth_and_rejects_wrong_folder(monkeypatch) -> None:
    app = create_app()
    with TestClient(app) as client:
        assert client.post("/api/v1/uploads?filename=report.pdf", content=b"%PDF-1.7").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="upload-test", email=None, name=None, claims={})
        def forbidden_storage():
            raise AssertionError("Invalid file must not reach storage")
        monkeypatch.setattr("app.api.routes.uploads.get_storage_client", forbidden_storage)
        response = client.post("/api/v1/uploads?filename=report.pdf&group=documents", content=b"%PDF-1.7")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "wrong_format"
