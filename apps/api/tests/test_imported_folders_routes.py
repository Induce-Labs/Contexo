from fastapi.testclient import TestClient

from app.main import create_app


def test_imported_folder_routes_remain_mounted_and_require_authentication():
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/connections/imported-folders").status_code == 401
        assert client.get("/api/v1/connections/imported-folders/invalid").status_code == 401
