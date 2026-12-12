from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from app.core.auth import AuthenticatedUser, get_current_user
from app.main import create_app


def test_connect_requires_authentication() -> None:
    with TestClient(create_app()) as client:
        assert client.post("/api/v1/connections/google-drive/connect-session").status_code == 401
        assert client.post("/api/v1/connections/onedrive/connect-session").status_code == 401


def test_onedrive_connect_session_scopes_user_and_integration(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_onedrive_integration_id="one-drive-personal"))
    def post(url, **kwargs):
        assert kwargs["json"] == {"allowed_integrations": ["one-drive-personal"], "tags": {"end_user_id": "test-user"}}
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": {"connect_link": "https://connect.nango.dev/?session_token=test"}})
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.post", post)
    with TestClient(app) as client:
        response = client.post("/api/v1/connections/onedrive/connect-session")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "private-test-key" not in response.text


def test_onedrive_status_looks_up_only_its_integration(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(nango_onedrive_integration_id="one-drive-personal"))
    def lookup(user_id, integration_id):
        assert (user_id, integration_id) == ("test-user", "one-drive-personal")
        return {"errors": []}
    monkeypatch.setattr("app.api.routes.nango_connections.get_user_drive_connection", lookup)
    with TestClient(app) as client:
        assert client.get("/api/v1/connections/onedrive/status").json() == {"connected": True, "needs_reauthorization": False}


def test_onedrive_folder_listing_is_scoped_and_does_not_follow_foreign_page_links(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_headers", lambda user_id: {"Connection-Id": "owned"} if user_id == "test-user" else {})
    def graph(path, headers, params):
        assert path == "items/folder%211/children"
        assert headers["Connection-Id"] == "owned"
        return {"value": [{"id": "file!1", "name": "notes.txt", "file": {}}, {"id": "folder!2", "name": "Subfolder", "folder": {}}]}
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_json", graph)
    with TestClient(app) as client:
        response = client.get("/api/v1/connections/onedrive/files", params={"folder_id": "folder!1"})
        assert response.status_code == 200
        assert [item["is_folder"] for item in response.json()["items"]] == [False, True]
        assert client.get("/api/v1/connections/onedrive/files", params={"folder_id": "../bad"}).status_code == 400
        monkeypatch.setattr("app.api.routes.nango_connections._onedrive_json", lambda *args: {"value": [], "@odata.nextLink": "https://example.com/?%24skipToken=x"})
        assert client.get("/api/v1/connections/onedrive/files").status_code == 502


def test_onedrive_import_expands_folder_and_saves_file(monkeypatch) -> None:
    from contextlib import contextmanager
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_headers", lambda user_id: {"Connection-Id": "owned"})
    def graph(path, headers, params):
        return {"id": "folder!1", "folder": {}} if "folder%211" in path else {"id": "file!1", "name": "notes.txt", "size": 5, "file": {}}
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_json", graph)
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_children", lambda headers, folder_id, token=None: ([{"id": "file!1"}], None))
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params): assert params == ("test-user", "file!1")
        def fetchone(self): return None
    class Conn:
        def cursor(self): return Cursor()
    @contextmanager
    def db(): yield Conn()
    @contextmanager
    def stream(method, url, **kwargs):
        assert kwargs["headers"]["Connection-Id"] == "owned"
        yield httpx.Response(200, content=b"hello", request=httpx.Request(method, url))
    saved = []
    monkeypatch.setattr("app.api.routes.nango_connections._imported_folder", lambda *args: "folder-local")
    attached = []
    monkeypatch.setattr("app.api.routes.nango_connections._attach_imported_item", lambda *args: attached.append(args))
    monkeypatch.setattr("app.api.routes.nango_connections.get_connection", db)
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.stream", stream)
    monkeypatch.setattr("app.api.routes.nango_connections.store_file", lambda user_id, name, data, **kwargs: (saved.append((user_id, name, data)) or {"item_id": "local-item"}))
    with TestClient(app) as client:
        response = client.post("/api/v1/connections/onedrive/import", json={"item_ids": ["folder!1"]})
        assert response.json()["imported"] == 1
        assert saved == [("test-user", "notes.txt", b"hello")]
        assert attached == [("test-user", "folder-local", "local-item")]


def test_onedrive_refuses_untrusted_download_redirect(monkeypatch) -> None:
    from contextlib import contextmanager
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_headers", lambda user_id: {"Connection-Id": "owned"})
    monkeypatch.setattr("app.api.routes.nango_connections._onedrive_json", lambda *args: {"id": "file1", "name": "notes.txt", "file": {}})
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, *args): pass
        def fetchone(self): return None
    class Conn:
        def cursor(self): return Cursor()
    @contextmanager
    def db(): yield Conn()
    @contextmanager
    def stream(method, url, **kwargs):
        assert "api.nango.dev" in url
        yield httpx.Response(302, headers={"location": "https://example.com/private"}, request=httpx.Request(method, url))
    monkeypatch.setattr("app.api.routes.nango_connections.get_connection", db)
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.stream", stream)
    with TestClient(app) as client:
        response = client.post("/api/v1/connections/onedrive/import", json={"item_ids": ["file1"]})
        assert response.json()["imported"] == 0
        assert len(response.json()["failed"]) == 1


def test_connect_session_is_scoped_and_never_returns_key(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_google_drive_integration_id="google-drive"))
    def post(url, **kwargs):
        assert url == "https://api.nango.dev/connect/sessions"
        assert kwargs["json"] == {"allowed_integrations": ["google-drive"], "tags": {"end_user_id": "test-user"}}
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": {"connect_link": "https://connect.nango.dev/?session_token=test"}})
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.post", post)
    with TestClient(app) as client:
        response = client.post("/api/v1/connections/google-drive/connect-session")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "private-test-key" not in response.text


def test_untrusted_connect_url_is_rejected(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_google_drive_integration_id="google-drive"))
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.post", lambda url, **kwargs: httpx.Response(200, request=httpx.Request("POST", url), json={"data": {"connect_link": "https://example.com/"}}))
    with TestClient(app) as client:
        assert client.post("/api/v1/connections/google-drive/connect-session").status_code == 502


def test_status_requires_matching_user_and_integration(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_google_drive_integration_id="google-drive"))
    def get(url, **kwargs):
        assert kwargs["params"].get("tags[end_user_id]", kwargs["params"].get("endUserId")) == "test-user"
        return httpx.Response(200, request=httpx.Request("GET", url), json={"connections": [{"connection_id":"other", "provider_config_key":"google-drive", "tags":{"end_user_id":"other-user"}, "errors":[]}]})
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.get", get)
    with TestClient(app) as client:
        assert client.get("/api/v1/connections/google-drive/status").json()["connected"] is False


def test_status_recognizes_legacy_end_user(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_google_drive_integration_id="google-drive"))
    def get(url, **kwargs):
        rows = [] if "tags[end_user_id]" in kwargs["params"] else [{"connection_id":"owned", "provider_config_key":"google-drive", "end_user":{"id":"test-user"}, "errors":[]}]
        return httpx.Response(200, request=httpx.Request("GET", url), json={"connections": rows})
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.get", get)
    with TestClient(app) as client:
        assert client.get("/api/v1/connections/google-drive/status").json()["connected"] is True


def test_status_checks_nangos_first_page(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_google_drive_integration_id="google-drive"))
    def get(url, **kwargs):
        params = kwargs["params"]
        assert params["page"] == 0
        assert params.get("tags[end_user_id]", params.get("endUserId")) == "test-user"
        return httpx.Response(200, request=httpx.Request("GET", url), json={"connections": [{"connection_id": "owned", "provider_config_key": "google-drive", "tags": {"end_user_id": "test-user"}}]})
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.get", get)
    with TestClient(app) as client:
        assert client.get("/api/v1/connections/google-drive/status").json()["connected"] is True


def test_status_rejects_conflicting_user_tag(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_settings", lambda: SimpleNamespace(environment="development", nango_secret_key_dev="private-test-key", nango_google_drive_integration_id="google-drive"))
    def get(url, **kwargs):
        return httpx.Response(200, request=httpx.Request("GET", url), json={"connections": [{"connection_id":"foreign", "provider_config_key":"google-drive", "tags":{"end_user_id":"other-user"}, "end_user":{"id":"test-user"}, "errors":[]}]})
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.get", get)
    with TestClient(app) as client:
        assert client.get("/api/v1/connections/google-drive/status").json()["connected"] is False


def test_drive_file_list_never_uses_foreign_connection(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections.get_user_drive_connection", lambda user_id: None)
    with TestClient(app) as client:
        assert client.get("/api/v1/connections/google-drive/files").status_code == 409


def test_folder_expansion_uses_owned_connection_and_recurses(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections._drive_headers", lambda user_id: {"Connection-Id": "owned"})
    def drive(path, headers, params):
        assert headers["Connection-Id"] == "owned"
        if path.startswith("files/"):
            return {"id": path.split("/")[1], "mimeType": "application/vnd.google-apps.folder"}
        if "'root'" in params["q"]:
            return {"files": [{"id": "nested", "mimeType": "application/vnd.google-apps.folder"}, {"id": "one", "name": "one.txt", "mimeType": "text/plain"}]}
        return {"files": [{"id": "two", "name": "two.txt", "mimeType": "text/plain"}]}
    monkeypatch.setattr("app.api.routes.nango_connections._drive_json", drive)
    with TestClient(app) as client:
        result = client.post("/api/v1/connections/google-drive/expand-folders", json={"folder_ids": ["root"]})
        assert result.status_code == 200
        assert {item["id"] for item in result.json()["items"]} == {"one", "two"}
        assert client.post("/api/v1/connections/google-drive/expand-folders", json={"folder_ids": ["bad' id"]}).status_code == 400


def test_picker_token_only_fetches_verified_users_connection(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    def headers(user_id):
        assert user_id == "test-user"
        return {"Connection-Id": "owned-id", "Authorization": "Bearer private-key", "Provider-Config-Key": "google-drive"}
    def get(url, **kwargs):
        if url == "https://oauth2.googleapis.com/tokeninfo":
            assert kwargs["headers"] == {"Authorization": "Bearer picker-access-token"}
            return httpx.Response(200, request=httpx.Request("GET", url), json={"aud": "12345-client.apps.googleusercontent.com"})
        assert url == "https://api.nango.dev/connections/owned-id"
        assert kwargs["params"] == {"provider_config_key": "google-drive"}
        return httpx.Response(200, request=httpx.Request("GET", url), json={"credentials": {"access_token": "picker-access-token", "refresh_token": "never-return"}})
    monkeypatch.setattr("app.api.routes.nango_connections._drive_headers", headers)
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.get", get)
    with TestClient(app) as client:
        response = client.post("/api/v1/connections/google-drive/picker-token")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"access_token": "picker-access-token", "project_number": "12345"}
        assert "never-return" not in response.text


def test_list_drive_files_uses_user_scoped_connection(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    def headers(user_id):
        assert user_id == "test-user"
        return {"Connection-Id": "verified-owned-connection"}
    def drive(path, sent_headers, params):
        assert path == "files"
        assert sent_headers["Connection-Id"] == "verified-owned-connection"
        return {"files": [{"id": "file-1", "name": "Notes", "mimeType": "text/plain"}]}
    monkeypatch.setattr("app.api.routes.nango_connections._drive_headers", headers)
    monkeypatch.setattr("app.api.routes.nango_connections._drive_json", drive)
    with TestClient(app) as client:
        response = client.get("/api/v1/connections/google-drive/files")
        assert response.status_code == 200
        assert response.json()["items"][0]["name"] == "Notes"


def test_import_rejects_invalid_ids_before_drive_or_database(monkeypatch) -> None:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections._drive_headers", lambda user_id: {})
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid IDs must not reach Drive or the database")
    monkeypatch.setattr("app.api.routes.nango_connections.get_connection", forbidden)
    monkeypatch.setattr("app.api.routes.nango_connections._drive_json", forbidden)
    with TestClient(app) as client:
        result = client.post("/api/v1/connections/google-drive/import", json={"file_ids": ["../../other"]})
        assert result.status_code == 200
        assert result.json()["imported"] == 0
        assert result.json()["failed"][0]["reason"] == "Invalid file ID."


def test_import_saves_authorized_file_contents(monkeypatch) -> None:
    from contextlib import contextmanager
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="test-user", email=None, name=None, claims={})
    monkeypatch.setattr("app.api.routes.nango_connections._drive_headers", lambda user_id: {"Connection-Id": "owned"})
    monkeypatch.setattr("app.api.routes.nango_connections._drive_json", lambda path, headers, params: {"id":"file_1", "name":"notes.txt", "mimeType":"text/plain"})
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params): assert params == ("test-user", "file_1")
        def fetchone(self): return None
    class Conn:
        def cursor(self): return Cursor()
    @contextmanager
    def db(): yield Conn()
    @contextmanager
    def stream(method, url, **kwargs):
        assert method == "GET" and kwargs["headers"]["Connection-Id"] == "owned"
        yield httpx.Response(200, content=b"hello", request=httpx.Request(method, url))
    saved = []
    monkeypatch.setattr("app.api.routes.nango_connections.get_connection", db)
    monkeypatch.setattr("app.api.routes.nango_connections.httpx.stream", stream)
    monkeypatch.setattr("app.api.routes.nango_connections.store_file", lambda user_id, name, data, **kwargs: saved.append((user_id, name, data, kwargs)))
    with TestClient(app) as client:
        result = client.post("/api/v1/connections/google-drive/import", json={"file_ids": ["file_1"]})
        assert result.status_code == 200 and result.json()["imported"] == 1
        assert saved[0][:3] == ("test-user", "notes.txt", b"hello")
