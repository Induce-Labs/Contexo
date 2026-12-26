"""Routing, flags and ownership for the non-AI pilot. No database, provider or worker is used."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI

from app.api.router import api_router, staging_router
from app.api.routes import brain as brain_routes
from app.api.routes import items as item_routes
from app.core.auth import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import ForbiddenError, NotFoundError
from app.services import brain_worker, item_content


def paths(router):
    app = FastAPI()
    app.include_router(router)
    return set(app.openapi()["paths"])


@pytest.mark.parametrize("router", [api_router, staging_router], ids=["full", "staging"])
def test_pilot_routes_are_served_by_both_routers(router):
    assert {"/brain/overview", "/brain/search", "/brain/consent", "/search",
            "/items/{item_id}/detail"} <= paths(router)


def test_brain_and_ai_switches_are_off_unless_set():
    for name in ("brain_unified_graph", "brain_provider_calls_enabled"):
        assert Settings.model_fields[name].default is False


def test_graph_routes_are_hidden_while_the_flag_is_off(monkeypatch):
    monkeypatch.setattr(brain_routes, "get_settings", lambda: type("S", (), {"brain_unified_graph": False})())
    with pytest.raises(NotFoundError):
        brain_routes._enabled()


def test_the_worker_refuses_to_start_and_claims_nothing_while_calls_are_off(monkeypatch):
    claimed = []
    monkeypatch.setattr(brain_worker, "get_settings",
                        lambda: type("S", (), {"brain_provider_calls_enabled": False})())
    monkeypatch.setattr(brain_worker, "claim", lambda *a: claimed.append(a))
    monkeypatch.setattr(brain_worker, "send", lambda *a: claimed.append(a))
    monkeypatch.setattr(sys, "argv", ["brain_worker", "--once"])
    with pytest.raises(SystemExit):
        brain_worker.main()
    assert claimed == []


def test_item_detail_reads_nothing_for_someone_elses_item(monkeypatch):
    read = []

    @contextmanager
    def connection():
        yield object()

    def refuse(*args, **kwargs):
        raise ForbiddenError("You do not have access to this item")

    monkeypatch.setattr(item_routes, "get_connection", connection)
    monkeypatch.setattr(item_routes.items_service, "get_item_for_user", refuse)
    monkeypatch.setattr(item_content, "item_detail", lambda *a, **k: read.append(a))
    with pytest.raises(ForbiddenError):
        item_routes.get_item_detail(uuid4(), AuthenticatedUser(user_id="someone-else", email=None, name=None, claims={}))
    assert read == []


API = Path(__file__).resolve().parents[1]


def run_python(tmp_path, *args, **settings):
    """A fresh process with no .env, no real address and no real key."""
    env = {k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "PATH", "TEMP", "TMP")}
    env.update(PYTHONPATH=str(API), DERIVATION_DATABASE_URL="postgresql://nobody@127.0.0.1:9/none",
               OPENROUTER_API_KEY="not-a-key", **settings)
    return subprocess.run([sys.executable, *args], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("settings", [{}, {"BRAIN_PROVIDER_CALLS_ENABLED": "false"}], ids=["unset", "false"])
def test_the_real_worker_command_exits_without_connecting(tmp_path, settings):
    done = run_python(tmp_path, "-m", "app.services.brain_worker", "--once", **settings)
    assert done.returncode == 2
    assert "the Brain worker does not claim jobs" in done.stderr
    assert "OperationalError" not in done.stderr


def test_the_api_never_loads_code_that_processes_brain_jobs(tmp_path):
    done = run_python(tmp_path, "-c", "import json, sys, app.main; print(json.dumps([m for m in sys.modules "
                                      "if m.startswith('app.services.brain')]))")
    assert done.returncode == 0, done.stderr[-500:]
    # brain_concepts is there for reading passages; only the worker sends its requests.
    assert set(json.loads(done.stdout)) <= {
        "app.services.brain", "app.services.brain_concepts", "app.services.brain_graph",
        "app.services.brain_graph_read"}


def test_indexing_and_search_never_load_brain_code(tmp_path):
    done = run_python(tmp_path, "-c", "import json, sys, app.services.derivation_worker, app.services.extraction_worker, "
                                      "app.services.scoped_extraction, app.services.retrieval, app.mcp_server; "
                                      "print(json.dumps([m for m in sys.modules if m.startswith('app.services.brain')]))")
    assert done.returncode == 0, done.stderr[-500:]
    assert json.loads(done.stdout) == []


def test_brain_routes_only_read_apart_from_the_users_own_consent():
    app = FastAPI()
    app.include_router(api_router)
    changes = {(method.upper(), path) for path, methods in app.openapi()["paths"].items() if "brain" in path
               for method in methods if method != "get"}
    assert changes == {("PUT", "/brain/consent")}
