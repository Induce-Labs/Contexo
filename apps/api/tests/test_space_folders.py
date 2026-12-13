from contextlib import contextmanager
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.routes import spaces as routes
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import create_app


def test_space_folder_routes_are_owner_scoped(monkeypatch):
    class Conn:
        def commit(self): pass
    @contextmanager
    def db(): yield Conn()
    calls = []
    monkeypatch.setattr(routes, "get_connection", db)
    monkeypatch.setattr(routes.service, "add_folder", lambda conn, space, user, folder: calls.append(("add", user, str(folder))))
    monkeypatch.setattr(routes.service, "remove_folder", lambda conn, space, folder, user: calls.append(("remove", user, str(folder))))
    space, folder = uuid4(), uuid4()
    with TestClient(create_app()) as client:
        assert client.post(f"/api/v1/spaces/{space}/folders", json={"folder_id": str(folder)}).status_code == 401
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="owner", email=None, name=None, claims={})
    with TestClient(app) as client:
        assert client.post(f"/api/v1/spaces/{space}/folders", json={"folder_id": str(folder)}).status_code == 204
        assert client.delete(f"/api/v1/spaces/{space}/folders/{folder}").status_code == 204
    assert calls == [("add", "owner", str(folder)), ("remove", "owner", str(folder))]
