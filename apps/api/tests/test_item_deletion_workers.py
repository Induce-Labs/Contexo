"""Item deletion against every writer of extraction data, with real transactions, roles and worker code.

Unlike test_item_deletion.py this COMMITS synthetic rows and creates temporary login roles, so it needs a
database that exists only for this: CONTEXO_VERIFY_DATABASE and CONTEXO_VERIFY_ENDPOINT as usual, plus
CONTEXO_VERIFY_COMMITS=1. Provider, model and embedding calls are replaced by fakes, outbound HTTP is
blocked, and every database setting points at the same throwaway database.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core import config, db
from app.services import (brain_shadow, brain_worker, content_derivation, derivation_worker, extraction_worker,
                          items, retrieval, scoped_extraction, spaces)
import brain_controls
from app.services.brain_concepts import source_passages
from app.services.extraction_identity import FINGERPRINT_ALGORITHM, input_fingerprint

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

pytestmark = pytest.mark.skipif(
    not (os.environ.get("CONTEXO_VERIFY_DATABASE") and os.environ.get("CONTEXO_VERIFY_COMMITS") == "1"),
    reason="needs a throwaway database: CONTEXO_VERIFY_DATABASE and CONTEXO_VERIFY_COMMITS=1")

TEXT = ("Synthetic railway timetable describing morning departures, evening arrivals, platform changes "
        "and seasonal maintenance closures across the northern mountain corridor.")


# ---- environment ------------------------------------------------------------

@pytest.fixture(scope="module")
def env():
    from verify_brain_persistence import target
    owner = target()
    admin = psycopg.connect(owner, autocommit=True, row_factory=dict_row)
    logins: dict[str, str] = {}
    names: list[str] = []
    groups = {"api": "contexo_api", "worker": "contexo_worker", "dispatch": "contexo_dispatch_scope",
              "processor": "contexo_processor_scope", "derive": "contexo_derivation_scope"}
    base = conninfo_to_dict(owner)
    try:
        for key, group in groups.items():
            name, password = f"del_{key}_{uuid4().hex[:10]}", secrets.token_urlsafe(36)
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name), sql.Literal(password)))
            names.append(name)
            admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(name)))
            logins[key] = make_conninfo(**(base | {"user": name, "password": password}))
            logins[key + "_name"] = name
        admin.execute("INSERT INTO extraction_lease.processors VALUES(%s)", (logins["processor_name"],))
        yield {"owner": owner, "admin": admin, **logins}
    finally:
        admin.execute("DELETE FROM extraction_lease.processors WHERE login=ANY(%s)", (names,))
        for name in names:
            admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename=%s", (name,))
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))
        admin.close()


def attest_finished_input(env, monkeypatch):
    """The real processor reports which stored object it read; 083 requires it before sharing a result."""
    real = scoped_extraction.query

    def query(dsn, statement, params=None, *args, **kwargs):
        if "finish_job" in statement:
            stored = env["admin"].execute(
                "SELECT j.content_version_id,o.content_hash,o.byte_size FROM extraction_jobs j "
                "JOIN content_versions v ON v.id=j.content_version_id "
                "JOIN input_objects o ON o.manifest_id=v.input_manifest_id AND o.ordinal=0 WHERE j.id=%s",
                (params[0],)).fetchone()
            if stored:
                params = [with_input_reference(value, stored) for value in params]
        return real(dsn, statement, params, *args, **kwargs)

    monkeypatch.setattr(scoped_extraction, "query", query)


def with_input_reference(value, stored):
    if not (isinstance(value, Jsonb) and isinstance(value.obj, dict)):
        return value
    document = dict(value.obj.get("document", {}))
    document["metadata"] = {**document.get("metadata", {}), "input_reference": {
        "content_version_id": str(stored["content_version_id"]), "sha256": stored["content_hash"],
        "byte_size": stored["byte_size"]}}
    return Jsonb({**value.obj, "document": document})


def drop_pooled_connections():
    """Pooled connections belong to this module's throwaway logins, which are terminated when it ends."""
    with db._idle_lock:
        while db._idle:
            db._idle.pop()[0].close()


@pytest.fixture(autouse=True)
def isolated(env, monkeypatch):
    drop_pooled_connections()
    for name, value in {"DATABASE_URL": env["owner"], "DATABASE_API_URL": env["api"],
                        "DATABASE_WORKER_URL": env["worker"], "RLS_ENABLED": "true", "OPENROUTER_API_KEY": "",
                        "OPENAI_API_KEY": "", "ANYAPI_API_KEY": "fake-key-never-sent"}.items():
        monkeypatch.setenv(name, value)
    attest_finished_input(env, monkeypatch)
    config.get_settings.cache_clear()

    def no_network(*_args, **_kwargs):
        raise AssertionError("A test tried to reach the network")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    for table, extra in (("extraction_jobs", ",lease_token=NULL,lease_expires_at=NULL,scoped_capability_digest=NULL,scoped_processor_login=NULL"),
                         ("content_derivation_jobs", ",processor_login=NULL,capability_digest=NULL,lease_expires_at=NULL"),
                         ("brain_concept_jobs", ",processor_login=NULL,capability_digest=NULL,lease_expires_at=NULL")):
        env["admin"].execute(f"UPDATE {table} SET status='dead'{extra} WHERE status IN ('pending','running')")
    yield
    drop_pooled_connections()
    check_integrity(env["admin"])
    config.get_settings.cache_clear()


# Anything this returns is a dangling or orphaned record.
INTEGRITY = {
    "orphaned anchor": """SELECT a.item_id FROM item_anchors a WHERE NOT EXISTS(SELECT 1 FROM saved_items i WHERE i.id=a.item_id)
        AND NOT EXISTS(SELECT 1 FROM content_versions v WHERE v.item_id=a.item_id)
        AND NOT EXISTS(SELECT 1 FROM extraction_input_bindings b WHERE b.item_id=a.item_id)
        AND NOT EXISTS(SELECT 1 FROM extraction_identities e WHERE e.source_item_id=a.item_id)""",
    "item without anchor": "SELECT id FROM saved_items i WHERE NOT EXISTS(SELECT 1 FROM item_anchors a WHERE a.item_id=i.id)",
    "identity with no surviving item": """SELECT e.id FROM extraction_identities e WHERE NOT EXISTS(
        SELECT 1 FROM extraction_input_bindings b JOIN saved_items i ON i.id=b.item_id WHERE b.extraction_id=e.id)""",
    "binding of a deleted item with no result": """SELECT b.id FROM extraction_input_bindings b
        WHERE NOT EXISTS(SELECT 1 FROM saved_items i WHERE i.id=b.item_id)
        AND NOT EXISTS(SELECT 1 FROM extraction_results r WHERE r.input_binding_id=b.id)""",
    "active job for a deleted item": """SELECT j.id FROM extraction_jobs j WHERE j.status IN ('pending','running')
        AND NOT EXISTS(SELECT 1 FROM saved_items i WHERE i.id=j.item_id)""",
    "active indexing for a deleted item": """SELECT j.id FROM content_derivation_jobs j WHERE j.status IN ('pending','running')
        AND NOT EXISTS(SELECT 1 FROM saved_items i WHERE i.id=j.item_id)""",
    "unreachable result of a deleted item": """SELECT r.id FROM extraction_results r
        WHERE NOT EXISTS(SELECT 1 FROM saved_items i WHERE i.id=r.item_id)
        AND NOT EXISTS(SELECT 1 FROM extraction_identities e WHERE e.current_result_id=r.id)
        AND NOT EXISTS(SELECT 1 FROM item_extraction_heads h WHERE h.successful_result_id=r.id)
        AND NOT EXISTS(SELECT 1 FROM space_item_extraction_states s WHERE s.pinned_result_id=r.id)""",
    "Brain output of a deleted item": """SELECT c.result_id FROM brain_result_concepts c JOIN extraction_results r ON r.id=c.result_id
        WHERE NOT EXISTS(SELECT 1 FROM saved_items i WHERE i.id=r.item_id)""",
    "concept without associations": """SELECT b.id FROM brain_concepts b
        WHERE NOT EXISTS(SELECT 1 FROM brain_result_concepts c WHERE c.concept_id=b.id)""",
    "manifest without a version": """SELECT m.id FROM input_manifests m
        WHERE NOT EXISTS(SELECT 1 FROM content_versions v WHERE v.input_manifest_id=m.id)""",
}


def check_integrity(admin):
    broken = {name: len(rows) for name, query in INTEGRITY.items() if (rows := admin.execute(query).fetchall())}
    assert not broken, broken


# ---- building ---------------------------------------------------------------

class User:
    def __init__(self, env):
        self.env, self.admin = env, env["admin"]
        self.subject = f"delete-worker-{uuid4()}"
        with self.api() as conn:
            conn.execute("SELECT register_current_app_user()")
        self.id = self.admin.execute("SELECT id FROM app_users WHERE auth_subject=%s", (self.subject,)).fetchone()["id"]

    @contextmanager
    def api(self):
        """One API transaction: the restricted login with this user's subject."""
        with psycopg.connect(self.env["api"], row_factory=dict_row, prepare_threshold=None) as conn:
            conn.execute("SELECT set_config('app.auth_subject',%s,true)", (self.subject,))
            yield conn

    def text(self, body=TEXT):
        with self.api() as conn:
            return conn.execute("INSERT INTO saved_items(user_id,category_id,content_type,title,extracted_text) "
                                "VALUES(%s,'pdfs',"
                                "'text','synthetic note',%s) RETURNING id", (self.subject, body)).fetchone()["id"]

    def link(self, url=None):
        with self.api() as conn:
            return conn.execute("INSERT INTO saved_items(user_id,category_id,content_type,title,source_url) "
                                "VALUES(%s,'links','link','synthetic page',%s) RETURNING id",
                                (self.subject, url or f"https://example.invalid/{uuid4().hex}")).fetchone()["id"]

    def upload(self, filename, payload=b"synthetic shared document"):
        """An upload as routes/uploads.py records it. Identical bytes share one stored object and extraction."""
        digest = hashlib.sha256(payload).hexdigest()
        key = f"fixture/{self.subject}/sha256/{digest}"
        with self.api() as conn:
            conn.execute("SELECT set_config('app.skip_initial_content_version','true',true)")
            item = conn.execute("INSERT INTO saved_items(user_id,category_id,content_type,title,metadata) "
                                "VALUES(%s,'pdfs','pdf',%s,'{}') RETURNING id", (self.subject, filename)).fetchone()["id"]
            stored = {"ordinal": 0, "storage_provider": "neon_object_storage", "bucket": "fixture", "object_key": key,
                      "mime_type": "application/pdf", "byte_size": len(payload), "hash_algorithm": "sha256",
                      "content_hash": digest, "content_addressed": True}
            fingerprint = input_fingerprint(provenance_status="verified", source_url=None, provider=None,
                                            provider_version=None, content_type="pdf", objects=[stored])
            manifest = {"source_url": None, "provider": None, "provider_version": None, "content_type": "pdf",
                        "objects": [stored], "fingerprint_algorithm": FINGERPRINT_ALGORITHM,
                        "input_fingerprint": fingerprint}
            version = conn.execute(
                "SELECT record_verified_uploaded_input(%s,'neon_object_storage','fixture',%s,'application/pdf',%s,"
                "'sha256',%s,%s,%s,%s) AS id",
                (item, key, len(payload), digest, FINGERPRINT_ALGORITHM, fingerprint, Jsonb(manifest))).fetchone()["id"]
            conn.execute("INSERT INTO uploaded_assets(user_id,item_id,content_version_id,storage_key,mime_type,byte_size,metadata) "
                         "VALUES(%s,%s,%s,%s,'application/pdf',%s,%s)",
                         (self.subject, item, version, key, len(payload), Jsonb({"original_filename": filename, "storage_bucket": "fixture"})))
        return item

    def file(self, item, name="Space"):
        with self.api() as conn:
            space = spaces.create_space(conn, self.subject, f"{name} {uuid4().hex[:6]}", None)["id"]
            spaces.add_items(conn, space, self.subject, [item])
        return space

    def delete(self, *ids):
        with self.api() as conn:
            return items.delete_items_for_user(conn, item_ids=list(ids), user_id=self.subject)

    def rows(self, table, column, value):
        return self.admin.execute(f"SELECT * FROM {table} WHERE {column}=%s", (value,)).fetchall()

    def costs(self):
        return self.admin.execute("SELECT sku,cost_usd::float AS cost,extraction_id FROM anyapi_requests "
                                  "WHERE owner_id=%s ORDER BY cost_usd", (self.id,)).fetchall()

    def nothing_left(self):
        """Every owner-scoped extraction and Brain table is empty for this user."""
        tables = ["saved_items", "item_anchors", "content_versions", "input_manifests", "input_objects",
                  "extraction_identities", "extraction_input_bindings", "extraction_jobs", "extraction_job_attempts",
                  "provider_execution_evidence", "extraction_results", "content_derivation_jobs", "content_chunk_sets",
                  "content_chunks", "chunk_embeddings", "brain_concept_jobs", "brain_result_concepts", "brain_concepts",
                  "space_saved_items", "space_item_extraction_states", "item_extraction_heads"]
        left = {t: len(self.rows(t, "owner_id", self.id)) for t in tables}
        assert not {t: n for t, n in left.items() if n}, left


class Deleting(threading.Thread):
    """A delete on its own connection. With hold=True it stays uncommitted until release()."""

    def __init__(self, user, *ids, hold=False):
        super().__init__(daemon=True)
        self.user, self.ids, self.hold = user, ids, hold
        self.done_statement, self.go = threading.Event(), threading.Event()
        self.removed = self.error = None

    def run(self):
        try:
            with self.user.api() as conn:
                conn.execute("SET LOCAL lock_timeout='40s'")
                self.removed = items.delete_items_for_user(conn, item_ids=list(self.ids), user_id=self.user.subject)
                self.done_statement.set()
                if self.hold:
                    assert self.go.wait(60)
        except Exception as exc:  # reported by finish()
            self.error = exc
            self.done_statement.set()

    def blocked(self):
        self.join(2.5)
        return self.is_alive()

    def release(self):
        self.go.set()
        return self.finish()

    def finish(self):
        self.join(60)
        assert not self.is_alive() and self.error is None, self.error
        return self.removed


class InBackground(threading.Thread):
    def __init__(self, fn):
        super().__init__(daemon=True)
        self.fn, self.result, self.error = fn, None, None
        self.start()

    def run(self):
        try:
            self.result = self.fn()
        except Exception as exc:
            self.error = exc

    def blocked(self):
        self.join(2.5)
        return self.is_alive()

    def finish(self):
        self.join(60)
        assert not self.is_alive(), "still blocked"
        return self


@pytest.fixture
def user(env):
    return User(env)


# ---- fake provider and models -----------------------------------------------

def fake_provider(monkeypatch, module, during=None, cost="0.25"):
    """Stands in for AnyAPI. `during` runs while the call is 'in flight'."""
    made = []

    def extract(kind, url, key, calls=None, progress=None):
        calls = [] if calls is None else calls
        if during:
            during()
        made.append(url)
        calls.append({"sku": "web.scrape", "provider": "AnyAPI", "cost": cost, "succeeded": True,
                      "request_record": {}, "response_record": {}})
        return {"markdown": TEXT, "extraction": {"status": "completed"}}, calls
    monkeypatch.setattr(module, "_extract", extract)
    return made


def fake_embeddings(monkeypatch, during=None):
    made = []

    def embed(client, key, texts, config=None):
        if during and not made:
            during()
        made.append(len(texts))
        return [[0.001] * 1536 for _ in texts]
    monkeypatch.setattr(derivation_worker, "request_embeddings", embed)
    return made


def concepts_from(passages):
    passage = passages[0]
    quote = passage.text[:9]
    span = {"locator": passage.locator, "offset": 0, "length": len(quote),
            "sha256": hashlib.sha256(quote.encode()).hexdigest()}
    return [{"name": f"Railway {uuid4().hex[:6]}", "normalized_name": f"railway {uuid4().hex}",
             "description": "synthetic", "confidence": 0.9, "evidence": span}]


# ---- driving each worker ----------------------------------------------------

def run_in_process(monkeypatch, around=None):
    """The real in-process worker. `around(n, conn)` wraps its n-th transaction just before commit."""
    real, count = extraction_worker._worker_connect, []

    @contextmanager
    def connect(settings, **kwargs):
        with real(settings, **kwargs) as conn:
            count.append(1)
            number, commit, seen = len(count), conn.commit, []

            def before_commit():
                # Runs while the transaction still holds its locks, whether it commits itself or on exit.
                if around and not seen:
                    seen.append(1)
                    around(number, conn)

            def committing():
                before_commit()
                commit()
            conn.commit = committing
            try:
                yield conn
                before_commit()
            finally:
                conn.commit = commit
    monkeypatch.setattr(extraction_worker, "_worker_connect", connect)
    try:
        return extraction_worker.run_once()
    finally:
        monkeypatch.setattr(extraction_worker, "_worker_connect", real)


def make_scoped(env, item):
    env["admin"].execute("UPDATE extraction_jobs SET processing_mode='scoped' WHERE item_id=%s AND status='pending'", (item,))


def scoped_claim(env):
    return scoped_extraction.claim(env["dispatch"], env["processor_name"])


def scoped_run(env, assignment):
    scoped_extraction.process(env["processor"], assignment, anyapi_key="fake-key-never-sent")


def extracted(env, user, item):
    """Run the real scoped worker for a filed text item, or finish an uploaded document's job through it."""
    make_scoped(env, item)
    assignment = scoped_claim(env)
    assert assignment is not None
    kind = scoped_extraction.query(env["processor"], "select * from extraction_lease.get_extraction_inputs(%s,%s,%s)",
                                   assignment.params)[0]
    if kind == "text":
        scoped_run(env, assignment)
    else:  # a document needs the storage broker; the finish call is the same one the worker makes
        payload = {"markdown": TEXT, "content": [{"type": "paragraph", "text": TEXT}],
                   "document": {"filename": "original-name.pdf", "title": "original-name.pdf"},
                   "extraction": {"status": "completed"}}
        scoped_extraction.query(env["processor"], "select extraction_lease.finish_job(%s,%s,%s,%s,%s)",
                                (*assignment.params, Jsonb(payload), TEXT))
    return env["admin"].execute("SELECT id,extraction_id FROM extraction_results WHERE item_id=%s", (item,)).fetchone()


def derived(env, monkeypatch, during=None):
    fake_embeddings(monkeypatch, during)
    assignment = derivation_worker.claim(env["derive"])
    assert assignment is not None
    derivation_worker.process(env["derive"], assignment, api_key="fake")
    return assignment


def shared(env, monkeypatch, user, *, index=True):
    """Two uploads of the same bytes sharing one extraction, produced by the first."""
    first = user.upload("first-private-name.pdf")
    user.file(first, "First")
    result = extracted(env, user, first)
    second = user.upload("second-name.pdf")
    space = user.file(second, "Second")
    assert len(user.rows("extraction_input_bindings", "extraction_id", result["extraction_id"])) == 2
    if index:
        derived(env, monkeypatch)
    return first, second, result, space


def search(user, space, query="railway timetable"):
    with user.api() as conn:
        return retrieval.search(conn, user.subject, retrieval.SearchRequest(query=query, space_ids=[space]),
                                config.get_settings(), retrieval.RetrievalConfig.from_settings(config.get_settings()))


# ---- in-process extraction worker -------------------------------------------

def test_in_process_worker_then_delete(env, user, monkeypatch):
    item = user.text()
    user.file(item)
    assert run_in_process(monkeypatch) is True
    assert user.rows("extraction_results", "item_id", item)
    assert user.delete(item) == 1
    user.nothing_left()


def test_in_process_delete_while_provider_call_is_in_flight_keeps_the_cost(env, user, monkeypatch):
    item = user.link()
    user.file(item)
    fake_provider(monkeypatch, extraction_worker, during=lambda: user.delete(item))
    assert run_in_process(monkeypatch) is True
    user.nothing_left()
    assert user.costs() == [{"sku": "web.scrape", "cost": 0.25, "extraction_id": None}]


def test_in_process_cost_survives_deleting_a_finished_extraction(env, user, monkeypatch):
    item = user.link()
    user.file(item)
    fake_provider(monkeypatch, extraction_worker)
    assert run_in_process(monkeypatch) is True
    user.delete(item)
    user.nothing_left()
    assert user.costs() == [{"sku": "web.scrape", "cost": 0.25, "extraction_id": None}]


def test_in_process_delete_waits_for_a_claim_in_progress(env, user, monkeypatch):
    item = user.link()
    user.file(item)
    fake_provider(monkeypatch, extraction_worker)
    held = []

    def around(n, conn):
        if n == 1:
            held.append(Deleting(user, item))
            held[0].start()
            assert held[0].blocked(), "delete did not wait for the claiming worker"
    assert run_in_process(monkeypatch, around) is True
    assert held[0].finish() == 1
    user.nothing_left()


def test_in_process_delete_waits_for_a_finish_in_progress(env, user, monkeypatch):
    item = user.link()
    user.file(item)
    fake_provider(monkeypatch, extraction_worker)
    held = []

    def around(n, conn):
        if not held and conn.execute("SELECT count(*) FROM extraction_results WHERE item_id=%s", (item,)).fetchone()[0]:
            held.append(Deleting(user, item))
            held[0].start()
            assert held[0].blocked(), "delete did not wait for the finishing worker"
    assert run_in_process(monkeypatch, around) is True
    assert held and held[0].finish() == 1
    user.nothing_left()
    assert [c["cost"] for c in user.costs()] == [0.25]


def test_in_process_finish_waits_for_an_uncommitted_delete(env, user, monkeypatch):
    item = user.link()
    user.file(item)
    deleting = Deleting(user, item, hold=True)

    def start_delete():
        deleting.start()
        assert deleting.done_statement.wait(30)
    fake_provider(monkeypatch, extraction_worker, during=start_delete)
    worker = InBackground(lambda: run_in_process(monkeypatch))
    assert worker.blocked(), "finish did not wait for the delete"
    deleting.release()
    assert worker.finish().error is None and worker.result is True
    user.nothing_left()
    assert [c["cost"] for c in user.costs()] == [0.25]


# ---- scoped extraction worker -----------------------------------------------

def test_scoped_worker_then_delete(env, user):
    item = user.text()
    user.file(item)
    assert extracted(env, user, item)
    user.delete(item)
    user.nothing_left()


@pytest.mark.parametrize("heartbeat_notices", [False, True])
def test_scoped_delete_while_provider_call_is_in_flight_keeps_the_cost(env, user, monkeypatch, heartbeat_notices):
    item = user.link()
    user.file(item)
    make_scoped(env, item)

    class Fast(threading.Event):
        def wait(self, timeout=None):
            return super().wait(0.2)

    if heartbeat_notices:  # the 30 second lease renewal runs, finds no job and marks the lease lost
        monkeypatch.setattr(scoped_extraction, "Event", Fast)

    def during():
        user.delete(item)
        if heartbeat_notices:
            time.sleep(3)
    fake_provider(monkeypatch, scoped_extraction, during=during)
    scoped_run(env, scoped_claim(env))
    user.nothing_left()
    assert user.costs() == [{"sku": "web.scrape", "cost": 0.25, "extraction_id": None}]
    assert env["admin"].execute("SELECT count(*) AS n FROM extraction_lease.purged_assignments WHERE owner_id=%s",
                                (user.id,)).fetchone()["n"] == 0


def profile_job(env, user, monkeypatch, between):
    """A scoped profile extraction through the real _extract: two provider calls with a progress update between.
    Only the call itself is faked. `between` runs after the first call and before the second."""
    made = []

    def call(client, key, sku, data, *, timeout=None):
        made.append(sku)
        if len(made) == 2:
            raise extraction_worker.AnyAPIRequestError(sku, "provider_timeout")
        between(item, space)
        return {"sku": sku, "provider": "AnyAPI", "cost": "0.25", "succeeded": True, "output": {"found": True}}
    item = user.link(f"https://www.linkedin.com/in/synthetic-{uuid4().hex}")
    space = user.file(item)
    make_scoped(env, item)
    monkeypatch.setattr(extraction_worker, "_call", call)
    scoped_run(env, scoped_claim(env))
    return item, made


def remove_from_space(user, item, space):
    with user.api() as conn:
        spaces.remove_item(conn, space, item, user.subject)


def lost_assignments(env, user):
    return env["admin"].execute("SELECT count(*) AS n FROM extraction_lease.purged_assignments WHERE owner_id=%s",
                                (user.id,)).fetchone()["n"]


@pytest.mark.parametrize("loss", ["deleted", "removed-then-deleted", "removed"])
def test_scoped_job_lost_between_provider_calls_keeps_the_cost(env, user, monkeypatch, loss):
    def between(item, space):
        if loss != "deleted":
            remove_from_space(user, item, space)
        if loss != "removed":
            user.delete(item)
    item, made = profile_job(env, user, monkeypatch, between)
    assert made == ["linkedin.profile"]  # the progress update failed, so no second call was made
    assert user.costs() == [{"sku": "linkedin.profile", "cost": 0.25, "extraction_id": None}]
    assert lost_assignments(env, user) == 0 and not user.rows("extraction_results", "owner_id", user.id)
    if loss == "removed":
        user.delete(item)
    user.nothing_left()
    assert [c["cost"] for c in user.costs()] == [0.25]


def test_scoped_failure_of_a_live_job_is_still_retried(env, user, monkeypatch):
    item, made = profile_job(env, user, monkeypatch, lambda item, space: None)
    assert made == ["linkedin.profile", "linkedin.profile_posts_full"]
    job = env["admin"].execute("SELECT status,last_error FROM extraction_jobs WHERE item_id=%s", (item,)).fetchone()
    assert job == {"status": "pending", "last_error": "provider_timeout"} and lost_assignments(env, user) == 0
    user.delete(item)
    user.nothing_left()


def test_scoped_cost_survives_deleting_a_finished_extraction(env, user, monkeypatch):
    item = user.link()
    user.file(item)
    make_scoped(env, item)
    fake_provider(monkeypatch, scoped_extraction)
    scoped_run(env, scoped_claim(env))
    assert user.rows("provider_execution_evidence", "owner_id", user.id) and user.costs() == []
    user.delete(item)
    user.nothing_left()
    assert user.costs() == [{"sku": "web.scrape", "cost": 0.25, "extraction_id": None}]


def test_a_purged_assignment_records_cost_only_once_and_only_for_its_holder(env, user):
    item = user.link()
    user.file(item)
    make_scoped(env, item)
    assignment = scoped_claim(env)
    user.delete(item)
    evidence = Jsonb({"calls": [{"sku": "web.scrape", "provider": "AnyAPI", "cost": "0.5", "succeeded": True}]})
    statement = "select extraction_lease.finish_job(%s,%s,%s,%s,%s,%s)"
    forged = (assignment.job_id, assignment.generation, secrets.token_bytes(32), Jsonb({}), None, evidence)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_extraction.query(env["processor"], statement, forged)
    assert scoped_extraction.query(env["processor"], statement, (*assignment.params, Jsonb({}), None, evidence)) == (None,)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_extraction.query(env["processor"], statement, (*assignment.params, Jsonb({}), None, evidence))
    assert [c["cost"] for c in user.costs()] == [0.5]
    user.nothing_left()


def test_scoped_claim_and_delete_in_both_orders(env, user):
    first = user.text()
    user.file(first)
    make_scoped(env, first)
    with psycopg.connect(env["dispatch"], prepare_threshold=None) as claiming:
        row = claiming.execute("select * from extraction_lease.claim_jobs(%s)", (env["processor_name"],)).fetchone()
        assert row
        deleting = Deleting(user, first)
        deleting.start()
        assert deleting.blocked()
    assert deleting.finish() == 1
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_run(env, scoped_extraction.Assignment(row[0], row[1], bytes(row[2])))
    second = user.text()
    user.file(second)
    make_scoped(env, second)
    deleting = Deleting(user, second, hold=True)
    deleting.start()
    assert deleting.done_statement.wait(30)
    assert scoped_claim(env) is None, "a job being deleted was claimed"
    deleting.release()
    assert scoped_claim(env) is None
    user.nothing_left()


@pytest.mark.parametrize("first", ["finish", "delete"])
def test_scoped_finish_and_delete_in_both_orders(env, user, first):
    item = user.text()
    user.file(item)
    make_scoped(env, item)
    assignment = scoped_claim(env)
    statement = "select extraction_lease.finish_job(%s,%s,%s,%s,%s)"
    args = (*assignment.params, Jsonb({"markdown": TEXT}), TEXT)
    if first == "finish":
        with psycopg.connect(env["processor"], prepare_threshold=None) as finishing:
            assert finishing.execute(statement, args).fetchone()[0]
            deleting = Deleting(user, item)
            deleting.start()
            assert deleting.blocked()
        assert deleting.finish() == 1
    else:
        deleting = Deleting(user, item, hold=True)
        deleting.start()
        assert deleting.done_statement.wait(30)
        finishing = InBackground(lambda: scoped_extraction.query(env["processor"], statement, args))
        assert finishing.blocked()
        deleting.release()
        assert isinstance(finishing.finish().error, psycopg.errors.InsufficientPrivilege)
    user.nothing_left()


# ---- derivation worker ------------------------------------------------------

def test_derivation_worker_then_delete(env, user, monkeypatch):
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    derived(env, monkeypatch)
    assert user.rows("chunk_embeddings", "owner_id", user.id)
    user.delete(item)
    user.nothing_left()


def test_derivation_delete_while_embedding_call_is_in_flight(env, user, monkeypatch):
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    derived(env, monkeypatch, during=lambda: user.delete(item))
    user.nothing_left()


def test_derivation_claim_and_delete_in_both_orders(env, user, monkeypatch):
    first = user.text()
    user.file(first)
    extracted(env, user, first)
    with psycopg.connect(env["derive"], prepare_threshold=None) as claiming:
        row = claiming.execute("select * from extraction_lease.claim_derivation()").fetchone()
        assert row
        deleting = Deleting(user, first)
        deleting.start()
        assert deleting.blocked()
    assert deleting.finish() == 1
    fake_embeddings(monkeypatch)
    derivation_worker.process(env["derive"], scoped_extraction.Assignment(row[0], row[1], bytes(row[2])), api_key="fake")
    second = user.text()
    user.file(second)
    extracted(env, user, second)
    deleting = Deleting(user, second, hold=True)
    deleting.start()
    assert deleting.done_statement.wait(30)
    assert derivation_worker.claim(env["derive"]) is None
    deleting.release()
    user.nothing_left()


@pytest.mark.parametrize("first", ["worker", "delete"])
def test_derivation_chunk_write_and_delete_in_both_orders(env, user, first):
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    assignment = derivation_worker.claim(env["derive"])
    chunks = [{"ordinal": 0, "kind": "child", "text": TEXT, "parent_ordinal": None, "start_offset": 0,
               "end_offset": len(TEXT), "token_count": 30, "locator": {}}]
    statement = "select extraction_lease.store_hierarchical_chunks(%s,%s,%s,%s,%s)"
    args = (*assignment.params, "hierarchical-v1:cl100k_base:1500:500:64", Jsonb(chunks))
    if first == "worker":
        with psycopg.connect(env["derive"], prepare_threshold=None) as writing:
            assert writing.execute(statement, args).fetchone()[0]
            deleting = Deleting(user, item)
            deleting.start()
            assert deleting.blocked()
        assert deleting.finish() == 1
    else:
        deleting = Deleting(user, item, hold=True)
        deleting.start()
        assert deleting.done_statement.wait(30)
        writing = InBackground(lambda: scoped_extraction.query(env["derive"], statement, args))
        assert writing.blocked()
        deleting.release()
        assert isinstance(writing.finish().error, psycopg.errors.InsufficientPrivilege)
    user.nothing_left()


# ---- shared extraction ------------------------------------------------------

def test_search_and_evidence_after_deleting_the_producer_show_the_survivors_metadata(env, user, monkeypatch):
    first, second, result, space = shared(env, monkeypatch, user)
    before = env["admin"].execute("SELECT * FROM extraction_results WHERE id=%s", (result["id"],)).fetchone()
    chunks = len(user.rows("content_chunks", "owner_id", user.id))
    assert user.delete(first) == 1
    after = env["admin"].execute("SELECT * FROM extraction_results WHERE id=%s", (result["id"],)).fetchone()
    assert after == before, "the shared result was changed"
    assert len(user.rows("extraction_results", "owner_id", user.id)) == 1, "the result was copied"
    assert len(user.rows("content_chunks", "owner_id", user.id)) == chunks
    found = search(user, space)
    assert found["evidence"], found
    hit = found["evidence"][0]
    assert hit["item_id"] == second and hit["extracted_item_id"] == second
    assert hit["source"]["filename"] == "second-name.pdf" and hit["source"]["title"] == "second-name.pdf"
    assert "first-private-name" not in json.dumps(found, default=str)
    assert "original-name" not in json.dumps(found, default=str)
    with user.api() as conn:
        limits = retrieval.RetrievalConfig.from_settings(config.get_settings())
        details = retrieval.source_details(conn, user.subject, [space], second)
        context = retrieval.expand(conn, user.subject, [space], hit["evidence_id"], limits)
    assert "railway" in json.dumps(context, default=str).lower()
    assert "original-name" not in json.dumps([details, context], default=str)
    assert user.delete(second) == 1
    user.nothing_left()


def test_deleting_the_reusing_item_leaves_the_producer_untouched(env, user, monkeypatch):
    first, second, result, _ = shared(env, monkeypatch, user)
    user.delete(second)
    assert user.rows("extraction_results", "id", result["id"]) and not user.rows("item_anchors", "item_id", second)
    user.delete(first)
    user.nothing_left()


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_both_sharing_items_deleted_concurrently(env, user, monkeypatch, order):
    first, second, _, _ = shared(env, monkeypatch, user)
    pair = (first, second)
    holding = Deleting(user, pair[order[0]], hold=True)
    holding.start()
    assert holding.done_statement.wait(30)
    other = Deleting(user, pair[order[1]])
    other.start()
    assert other.blocked()
    holding.release()
    assert other.finish() == 1
    user.nothing_left()


def test_both_sharing_items_deleted_in_one_call(env, user, monkeypatch):
    first, second, _, _ = shared(env, monkeypatch, user)
    assert user.delete(first, second) == 2
    user.nothing_left()


def test_item_filed_while_the_producer_is_being_deleted(env, user, monkeypatch):
    first = user.upload("first-private-name.pdf")
    user.file(first)
    extracted(env, user, first)
    second = user.upload("second-name.pdf")
    deleting = Deleting(user, first, hold=True)
    deleting.start()
    assert deleting.done_statement.wait(30)
    filing = InBackground(lambda: user.file(second))
    filing.blocked()
    deleting.release()
    filing.finish()
    if filing.error:  # it saw the extraction that was being removed; filing again must work
        user.file(second)
    assert user.rows("space_saved_items", "item_id", second)
    user.delete(second)
    user.nothing_left()


def test_indexing_in_flight_moves_to_the_survivor(env, user, monkeypatch):
    first, second, result, space = shared(env, monkeypatch, user, index=False)
    old = derived(env, monkeypatch, during=lambda: user.delete(first))
    job = env["admin"].execute("SELECT * FROM content_derivation_jobs WHERE result_id=%s", (result["id"],)).fetchone()
    assert job["item_id"] == second and job["status"] == "pending"
    again = derived(env, monkeypatch)
    assert again.job_id == old.job_id
    assert search(user, space)["evidence"]


def test_indexing_can_be_retried_after_the_producer_is_gone(env, user, monkeypatch):
    first, second, result, space = shared(env, monkeypatch, user)
    user.delete(first)
    env["admin"].execute("UPDATE content_derivation_jobs SET status='dead' WHERE result_id=%s", (result["id"],))
    with user.api() as conn:
        assert conn.execute("SELECT extraction_lease.requeue_hierarchical_derivation(%s) AS ok",
                            (result["id"],)).fetchone()["ok"]
    derived(env, monkeypatch)
    assert search(user, space)["evidence"]
    user.delete(second)
    user.nothing_left()


@pytest.mark.parametrize("mode", ["legacy", "scoped"])
def test_queued_extraction_moves_to_the_survivor(env, user, monkeypatch, mode):
    first = user.upload("first-private-name.pdf")
    user.file(first)
    second = user.upload("second-name.pdf")
    user.file(second)
    env["admin"].execute("UPDATE extraction_jobs SET processing_mode=%s WHERE item_id=%s", (mode, first))
    assert not user.rows("extraction_jobs", "item_id", second)
    user.delete(first)
    jobs = env["admin"].execute("SELECT item_id,status,processing_mode FROM extraction_jobs WHERE owner_id=%s",
                                (user.id,)).fetchall()
    assert jobs == [{"item_id": second, "status": "pending", "processing_mode": mode}]
    user.delete(second)
    user.nothing_left()


def test_running_extraction_of_the_producer_is_replaced_and_its_worker_stores_nothing(env, user):
    first = user.upload("first-private-name.pdf")
    user.file(first)
    second = user.upload("second-name.pdf")
    user.file(second)
    make_scoped(env, first)
    old = scoped_claim(env)
    user.delete(first)
    replacement = scoped_claim(env)
    assert replacement.job_id != old.job_id
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_extraction.query(env["processor"], "select extraction_lease.finish_job(%s,%s,%s,%s,%s)",
                                (*old.params, Jsonb({"markdown": TEXT}), TEXT))
    scoped_extraction.query(env["processor"], "select extraction_lease.finish_job(%s,%s,%s,%s,%s)",
                            (*replacement.params, Jsonb({"markdown": TEXT}), TEXT))
    assert [r["item_id"] for r in user.rows("extraction_results", "owner_id", user.id)] == [second]
    user.delete(second)
    user.nothing_left()


def test_current_and_pinned_results_are_kept_and_unreachable_ones_are_not(env, user, monkeypatch):
    """A Space can pin only its own item's result (space_item_states_pin_result_fk)."""
    first, second, result, space = shared(env, monkeypatch, user, index=False)
    admin = env["admin"]
    copy = ("INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,"
            "provenance_status,outcome,extracted_text) SELECT b.owner_id,b.extraction_id,b.id,b.item_id,"
            "b.content_version_id,'legacy_unverified','completed',%s FROM extraction_input_bindings b "
            "WHERE b.item_id=%s AND b.extraction_id=%s RETURNING id,content_version_id")
    newer = admin.execute(copy, ("a later extraction", first, result["extraction_id"])).fetchone()["id"]
    unreachable = admin.execute(copy, ("never selected", first, result["extraction_id"])).fetchone()["id"]
    own = admin.execute(copy, ("the survivor's own extraction", second, result["extraction_id"])).fetchone()
    admin.execute("UPDATE extraction_identities SET current_result_id=%s WHERE id=%s", (newer, result["extraction_id"]))
    pin = ("UPDATE space_item_extraction_states SET selection_mode='pinned',pinned_result_id=%s,"
           "pinned_extraction_id=extraction_id,pinned_content_version_id=%s WHERE item_id=%s")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        admin.execute(pin, (newer, own["content_version_id"], second))
    admin.execute(pin, (own["id"], own["content_version_id"], second))
    user.delete(first)
    kept = {r["id"] for r in user.rows("extraction_results", "owner_id", user.id)}
    # The survivor's head still points at the result it shared, so that one stays reachable too.
    assert kept == {newer, own["id"], result["id"]} and unreachable not in kept
    user.delete(second)
    user.nothing_left()


# ---- Brain workers ----------------------------------------------------------

def brain_ready(env, user):
    brain_controls.reset(env["admin"])
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    item = user.text()
    user.file(item)
    result = extracted(env, user, item)
    env["admin"].execute("UPDATE content_derivation_jobs SET status='dead' WHERE result_id=%s", (result["id"],))
    assert env["admin"].execute("SELECT status FROM brain_concept_jobs WHERE result_id=%s AND recipe_version='brain-v1'",
                                (result["id"],)).fetchone() == {"status": "pending"}
    return item, result


def fake_brain_model(monkeypatch, during=None):
    def send(key, body):
        if during:
            during()
        return "billed", 0.01, 100, 10, {}, None
    monkeypatch.setattr(brain_worker, "send", send)
    monkeypatch.setattr(brain_worker, "read_concepts", lambda answer, passages: concepts_from(passages))


def brain_costs(user):
    return [r["status"] for r in user.rows("brain_spend", "owner_id", user.id)]


def test_brain_worker_then_delete(env, user, monkeypatch):
    item, result = brain_ready(env, user)
    fake_brain_model(monkeypatch)
    brain_worker.process(env["derive"], brain_worker.claim(env["derive"]), api_key="fake")
    assert user.rows("brain_result_concepts", "result_id", result["id"])
    user.delete(item)
    user.nothing_left()
    assert brain_costs(user) == ["settled"]


def test_brain_delete_while_model_call_is_in_flight(env, user, monkeypatch):
    item, _ = brain_ready(env, user)

    fake_brain_model(monkeypatch, during=lambda: user.delete(item))
    brain_worker.process(env["derive"], brain_worker.claim(env["derive"]), api_key="fake")
    user.nothing_left()
    assert brain_costs(user) == ["settled"]


@pytest.mark.parametrize("first", ["claim", "delete_before_claim", "finish", "delete_before_finish"])
def test_brain_claim_and_finish_against_delete(env, user, first):
    item, _ = brain_ready(env, user)
    if first == "claim":
        with psycopg.connect(env["derive"], prepare_threshold=None) as claiming:
            assert claiming.execute("select * from extraction_lease.claim_brain()").fetchone()
            deleting = Deleting(user, item)
            deleting.start()
            assert deleting.blocked()
        assert deleting.finish() == 1
    elif first == "delete_before_claim":
        deleting = Deleting(user, item, hold=True)
        deleting.start()
        assert deleting.done_statement.wait(30)
        assert brain_worker.claim(env["derive"]) is None
        deleting.release()
    else:
        assignment = brain_worker.claim(env["derive"])
        document, text, legacy, kind = scoped_extraction.query(
            env["derive"], "select * from extraction_lease.brain_input(%s,%s,%s)", assignment.params)
        reservation = scoped_extraction.query(
            env["derive"], "select * from extraction_lease.brain_authorize(%s,%s,%s,1000)", assignment.params)[1]
        scoped_extraction.query(env["derive"], "select extraction_lease.brain_settle(%s,%s,'billed',0.01,1,1)",
                                (reservation, assignment.capability))
        statement = "select extraction_lease.finish_brain(%s,%s,%s,%s,%s)"
        args = (*assignment.params, "fake", Jsonb(concepts_from(source_passages(document, text, legacy, kind))))
        if first == "finish":
            with psycopg.connect(env["derive"], prepare_threshold=None) as finishing:
                finishing.execute(statement, args)
                deleting = Deleting(user, item)
                deleting.start()
                assert deleting.blocked()
            assert deleting.finish() == 1
        else:
            deleting = Deleting(user, item, hold=True)
            deleting.start()
            assert deleting.done_statement.wait(30)
            finishing = InBackground(lambda: scoped_extraction.query(env["derive"], statement, args))
            assert finishing.blocked()
            deleting.release()
            assert isinstance(finishing.finish().error, psycopg.errors.InsufficientPrivilege)
    user.nothing_left()


@pytest.mark.parametrize("when", ["after", "in_flight"])
def test_brain_shadow_processor_against_delete(env, user, when):
    item, result = brain_ready(env, user)
    env["admin"].execute("UPDATE brain_concept_jobs SET status='dead' WHERE result_id=%s", (result["id"],))

    with psycopg.connect(env["owner"], autocommit=True) as conn:
        def run(statement, params=()):
            with conn.transaction():
                conn.execute("SET LOCAL ROLE contexo_lease_owner")
                return conn.execute(statement, params).fetchone()
        assert run("select extraction_lease.enqueue_brain_shadow(%s,%s)", (user.id, result["id"]))[0]
        assignment = brain_shadow.claim(run)

        def model(passages):
            if when == "in_flight":
                user.delete(item)
            word = "Synthetic"
            passage = passages[0]
            offset = passage.text.index(word)
            return [{"kind": "concept", "name": word, "confidence": 0.9, "evidence": [
                {"locator": passage.locator, "offset": offset, "length": len(word),
                 "sha256": hashlib.sha256(word.encode()).hexdigest()}]}]
        outcome = brain_shadow.process(run, assignment, extract=model, model="fake")
    assert outcome == ("completed" if when == "after" else "stale")
    if when == "after":
        assert user.rows("brain_result_concepts", "result_id", result["id"])
        user.delete(item)
    user.nothing_left()


# ---- operator maintenance ---------------------------------------------------

def test_operator_rechunk_after_deletion_writes_nothing(env, user):
    item = user.text()
    user.file(item)
    result = extracted(env, user, item)
    user.delete(item)
    with pytest.raises(Exception):
        with user.api() as conn:
            content_derivation.rechunk(conn, result["id"])
    user.nothing_left()


# ---- ownership and permissions ----------------------------------------------

def test_another_user_and_a_missing_subject_remove_nothing(env, user):
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    stranger = User(env)
    with stranger.api() as conn:
        assert conn.execute("SELECT purge_saved_items(%s::uuid[]) AS n", ([item],)).fetchone()["n"] == 0
        assert items.delete_items_for_user(conn, item_ids=[item], user_id=user.subject) == 0
    with psycopg.connect(env["api"], prepare_threshold=None) as conn:
        assert conn.execute("SELECT purge_saved_items(%s::uuid[])", ([item],)).fetchone()[0] == 0
    assert user.rows("saved_items", "id", item) and user.rows("extraction_results", "item_id", item)
    user.delete(item)
    user.nothing_left()


@pytest.mark.parametrize("statement", [
    "DELETE FROM extraction_results", "DELETE FROM provider_execution_evidence", "DELETE FROM content_versions",
    "DELETE FROM item_anchors", "SELECT * FROM item_anchors", "SET ROLE contexo_item_purge_owner"])
def test_the_api_login_gained_no_table_permission(env, user, statement):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with user.api() as conn:
            conn.execute(statement)


@pytest.mark.parametrize("login", ["worker", "processor", "dispatch", "derive"])
def test_worker_logins_cannot_purge(env, user, login):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_extraction.query(env[login], "SELECT purge_saved_items(%s::uuid[])", ([uuid4()],))


def test_a_plain_delete_of_an_extracted_item_is_still_refused(env, user):
    """Code deployed before the migration keeps failing safely instead of leaving records behind."""
    item = user.text()
    user.file(item)
    with pytest.raises(psycopg.errors.RestrictViolation):
        with user.api() as conn:
            conn.execute("DELETE FROM saved_items WHERE id=%s", (item,))
    plain = user.text(body=None)
    with user.api() as conn:
        assert conn.execute("DELETE FROM saved_items WHERE id=%s", (plain,)).rowcount == 1
    assert not user.rows("item_anchors", "item_id", plain)
    user.delete(item)
    user.nothing_left()


# ---- HTTP routes and folders ------------------------------------------------

@pytest.fixture
def client(env, user):
    from fastapi.testclient import TestClient

    from app.core.auth import AuthenticatedUser, get_current_user
    from app.main import app
    current = {"subject": user.subject}

    async def signed_in():
        token = db.set_auth_subject(current["subject"])
        try:
            yield AuthenticatedUser(current["subject"], None, None, {})
        finally:
            db.reset_auth_subject(token)
    app.dependency_overrides[get_current_user] = signed_in
    try:
        yield TestClient(app), current
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_delete_item_route(env, user, client):
    http, current = client
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    stranger = User(env)
    current["subject"] = stranger.subject
    assert http.delete(f"/api/v1/items/{item}").status_code in (403, 404)
    assert user.rows("saved_items", "id", item)
    current["subject"] = user.subject
    response = http.delete(f"/api/v1/items/{item}")
    assert response.status_code == 204, response.text
    assert http.delete(f"/api/v1/items/{item}").status_code in (403, 404)
    user.nothing_left()


def test_imported_folder_delete_route(env, user, client, monkeypatch):
    http, current = client
    inside = [user.text(), user.text(body=TEXT + " second"), user.text(body=None)]
    kept = user.text(body=TEXT + " third")
    for item in inside + [kept]:
        user.file(item)
    for item in (inside[0], kept):
        env["admin"].execute("UPDATE extraction_jobs SET status='dead' WHERE owner_id=%s", (user.id,))
        env["admin"].execute("UPDATE extraction_jobs SET status='pending' WHERE item_id=%s", (item,))
        extracted(env, user, item)
    with user.api() as conn:
        folders = [conn.execute("INSERT INTO provider_imported_folders(user_id,provider,external_id,name) "
                                "VALUES(%s,'google_drive',%s,'synthetic') RETURNING id",
                                (user.subject, uuid4().hex)).fetchone()["id"] for _ in range(2)]
        for folder, members in ((folders[0], inside + [kept]), (folders[1], [kept])):
            for item in members:
                conn.execute("INSERT INTO imported_folder_items(folder_id,item_id) VALUES(%s,%s)", (folder, item))
    stranger = User(env)
    current["subject"] = stranger.subject
    assert http.delete(f"/api/v1/connections/imported-folders/{folders[0]}").status_code == 404
    current["subject"] = user.subject
    response = http.delete(f"/api/v1/connections/imported-folders/{folders[0]}")
    assert response.status_code == 204, response.text
    assert [r["id"] for r in user.rows("saved_items", "owner_id", user.id)] == [kept]
    assert user.rows("extraction_results", "item_id", kept)
    assert http.delete(f"/api/v1/connections/imported-folders/{folders[1]}").status_code == 204
    user.nothing_left()


# ---- sustained concurrency --------------------------------------------------

def test_many_deletes_racing_live_workers(env, user, monkeypatch):
    """Shared pairs and single items deleted from several threads while real workers claim and finish."""
    ids = []
    for n in range(12):
        payload = f"synthetic shared document {n}".encode()
        first, second = user.upload(f"a{n}.pdf", payload), user.upload(f"b{n}.pdf", payload)
        user.file(first)
        user.file(second)
        single = user.text(body=f"{TEXT} number {n}")
        user.file(single)
        ids += [first, second, single]
    fake_embeddings(monkeypatch)
    stop, errors = threading.Event(), []

    def extraction_loop():
        while not stop.is_set():
            try:
                if not extraction_worker.run_once():
                    time.sleep(0.2)
            except Exception as exc:
                errors.append(("extraction", repr(exc)))
                return

    def derivation_loop():
        while not stop.is_set():
            try:
                if not derivation_worker.run_once(env["derive"], "fake"):
                    time.sleep(0.2)
            except Exception as exc:
                errors.append(("derivation", repr(exc)))
                return

    def delete_some(batch):
        for item in batch:
            try:
                assert user.delete(item) == 1
                time.sleep(0.3)
            except Exception as exc:
                errors.append(("delete", repr(exc)))
    workers = [threading.Thread(target=loop, daemon=True) for loop in (extraction_loop, derivation_loop, derivation_loop)]
    for thread in workers:
        thread.start()
    time.sleep(3)
    deleters = [threading.Thread(target=delete_some, args=(ids[n::4],), daemon=True) for n in range(4)]
    for thread in deleters:
        thread.start()
    for thread in deleters:
        thread.join(300)
    stop.set()
    for thread in workers:
        thread.join(120)
    assert not errors, errors
    assert not any(t.is_alive() for t in workers + deleters)
    user.nothing_left()


def test_deleting_both_shared_copies_at_once_cannot_deadlock_a_worker(env, user, monkeypatch):
    """The second delete must see the job the first one hands to it before a worker can take that job."""
    first, second = user.upload("first.pdf"), user.upload("second.pdf")
    user.file(first)
    user.file(second)
    fake_document_reader(monkeypatch)
    env["admin"].execute("UPDATE extraction_jobs SET processing_mode='legacy' WHERE owner_id=%s", (user.id,))
    errors, claimed = [], []

    def run(action):
        def guarded():
            try:
                action()
            except Exception as exc:
                errors.append(repr(exc))
        thread = threading.Thread(target=guarded, daemon=True)
        thread.start()
        return thread

    def wait_for_lock_waiters(count):
        deadline = time.monotonic() + 20
        while env["admin"].execute("SELECT count(*) AS n FROM pg_stat_activity "
                                   "WHERE datname=current_database() AND wait_event_type='Lock'").fetchone()["n"] < count:
            assert time.monotonic() < deadline, errors
            time.sleep(0.05)

    deadlocks = []
    real_remove = items._remove_items

    def watched(*args, **kwargs):
        try:
            return real_remove(*args, **kwargs)
        except psycopg.errors.DeadlockDetected as exc:
            deadlocks.append(exc)
            raise
    monkeypatch.setattr(items, "_remove_items", watched)

    # Pauses the second delete just before it removes its Space membership.
    with psycopg.connect(env["owner"]) as pause:
        pause.execute("SELECT 1 FROM space_saved_items WHERE item_id=%s FOR UPDATE", (second,))
        with user.api() as earlier:
            assert items.delete_items_for_user(earlier, item_ids=[first], user_id=user.subject) == 1
            deleting = run(lambda: user.delete(second))
            wait_for_lock_waiters(1)
        time.sleep(0.5)  # the first delete has committed; the second runs on to the paused row
        wait_for_lock_waiters(1)
        working = run(lambda: claimed.append(extraction_worker.run_once()))
        working.join(5)
        worker_waited = working.is_alive()
        pause.rollback()
    deleting.join(30)
    working.join(30)

    assert not errors and not deadlocks, (errors, deadlocks)
    assert not worker_waited, "the worker took the handed-over job while the second delete still needed it"
    user.nothing_left()


# ---- re-extraction, retries, costs and authorization after deletion ----------

NEW_TEXT = "Synthetic lighthouse maintenance record listing lantern repairs, keeper rotations and harbour inspections."


def fake_document_reader(monkeypatch, text=NEW_TEXT):
    """Stands in for storage and the local document parser used by the in-process worker."""
    class Stored:
        def get_object(self, **_):
            return {"Body": type("Body", (), {"read": lambda self: b"synthetic shared document"})()}
    monkeypatch.setattr(extraction_worker, "get_storage_client", lambda: Stored())
    monkeypatch.setattr(extraction_worker, "extract_document", lambda raw, **_: {
        "markdown": text, "content": [{"type": "paragraph", "text": text}],
        "document": {"filename": "second-name.pdf", "metadata": {}}, "extraction": {"status": "completed"}})


@pytest.mark.parametrize("worker", ["legacy", "scoped", "scoped-without-evidence"])
def test_survivor_reextraction_becomes_current_and_searchable(env, user, client, monkeypatch, worker):
    http, _ = client
    first, second, result, space = shared(env, monkeypatch, user)
    user.delete(first)
    response = http.post(f"/api/v1/spaces/{space}/items/{second}/extraction/refresh")
    assert response.status_code == 202, response.text
    if worker == "legacy":
        env["admin"].execute("UPDATE extraction_jobs SET processing_mode='legacy' WHERE item_id=%s AND status='pending'",
                             (second,))
        fake_document_reader(monkeypatch)
        assert run_in_process(monkeypatch) is True
    else:
        make_scoped(env, second)
        assignment = scoped_claim(env)
        payload = {"markdown": NEW_TEXT, "content": [{"type": "paragraph", "text": NEW_TEXT}],
                   "document": {"filename": "second-name.pdf"}, "extraction": {"status": "completed"}}
        args = (*assignment.params, Jsonb(payload), NEW_TEXT)
        if worker == "scoped":
            scoped_extraction.query(env["processor"], "select extraction_lease.finish_job(%s,%s,%s,%s,%s,%s)", (*args, None))
        else:
            scoped_extraction.query(env["processor"], "select extraction_lease.finish_job(%s,%s,%s,%s,%s)", args)
    row = env["admin"].execute("SELECT id FROM extraction_results WHERE item_id=%s", (second,)).fetchone()
    assert row, env["admin"].execute("SELECT status,last_error,processing_mode FROM extraction_jobs WHERE item_id=%s",
                                     (second,)).fetchall()
    fresh = row["id"]
    current = env["admin"].execute("SELECT current_result_id FROM extraction_identities WHERE id=%s",
                                   (result["extraction_id"],)).fetchone()["current_result_id"]
    assert current == fresh, "the survivor's new extraction did not become current"
    content = http.get(f"/api/v1/spaces/{space}/items/{second}/extraction/content")
    assert content.status_code == 200 and "lighthouse" in content.json()["text"]
    derived(env, monkeypatch)
    hits = search(user, space, "lighthouse lantern")["evidence"]
    assert hits and hits[0]["item_id"] == second and hits[0]["extracted_item_id"] == second
    assert not search(user, space, "railway timetable")["evidence"]
    user.delete(second)
    user.nothing_left()


def test_refreshing_a_live_shared_item_still_does_not_replace_the_producers_result(env, user, client, monkeypatch):
    """Unchanged behaviour: the relaxation applies only once the producing item has been deleted."""
    http, _ = client
    first, second, result, space = shared(env, monkeypatch, user, index=False)
    assert http.post(f"/api/v1/spaces/{space}/items/{second}/extraction/refresh").status_code == 202
    make_scoped(env, second)
    assignment = scoped_claim(env)
    scoped_extraction.query(env["processor"], "select extraction_lease.finish_job(%s,%s,%s,%s,%s)",
                            (*assignment.params, Jsonb({"markdown": NEW_TEXT}), NEW_TEXT))
    current = env["admin"].execute("SELECT current_result_id FROM extraction_identities WHERE id=%s",
                                   (result["extraction_id"],)).fetchone()["current_result_id"]
    assert current == result["id"]
    user.delete(first, second)
    user.nothing_left()


def test_indexing_retry_route_across_successive_deletions(env, user, client, monkeypatch):
    http, _ = client
    first, second, result, space = shared(env, monkeypatch, user)
    third = user.upload("third-name.pdf")
    third_space = user.file(third, "Third")
    user.delete(first)
    holder = env["admin"].execute("SELECT item_id FROM content_derivation_jobs WHERE result_id=%s",
                                  (result["id"],)).fetchone()["item_id"]
    assert holder in (second, third)
    for survivor, its_space in ((second, space), (third, third_space)) if holder == second else ((third, third_space), (second, space)):
        env["admin"].execute("UPDATE content_derivation_jobs SET status='dead',attempts=5 WHERE result_id=%s", (result["id"],))
        response = http.post(f"/api/v1/spaces/{its_space}/items/{survivor}/indexing/retry")
        assert response.status_code == 202 and response.json() == {"status": "pending"}, response.text
        derived(env, monkeypatch)
        assert search(user, its_space)["evidence"]
        user.delete(survivor)
    user.nothing_left()


def test_provider_costs_stay_with_their_owner_and_visible_to_them(env, user, monkeypatch):
    stranger = User(env)
    for mode, cost in (("legacy", "0.11"), ("scoped", "0.22")):
        item = user.link()
        user.file(item)
        if mode == "scoped":
            make_scoped(env, item)
            fake_provider(monkeypatch, scoped_extraction, cost=cost)
            scoped_run(env, scoped_claim(env))
        else:
            fake_provider(monkeypatch, extraction_worker, cost=cost)
            assert run_in_process(monkeypatch) is True
        user.delete(item)
    assert [(c["cost"], c["extraction_id"]) for c in user.costs()] == [(0.11, None), (0.22, None)]
    for who, expected in ((user, 2), (stranger, 0)):
        with who.api() as conn:
            assert conn.execute("SELECT count(*) AS n FROM anyapi_requests").fetchone()["n"] == expected
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with stranger.api() as conn:  # the API cannot attribute a cost to someone else
            conn.execute("INSERT INTO anyapi_requests(owner_id,sku,provider,succeeded) VALUES(%s,'x','x',true)", (user.id,))


@pytest.mark.parametrize("rls", ["true", "false"])
def test_route_authorization_with_rls_on_and_off(env, user, client, monkeypatch, rls):
    """With RLS off the API connects as the database owner; ownership must still hold."""
    http, current = client
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    stranger = User(env)
    monkeypatch.setenv("RLS_ENABLED", rls)
    config.get_settings.cache_clear()
    with db._idle_lock:
        while db._idle:
            db._idle.pop()[0].close()
    assert config.get_settings().rls_enabled is (rls == "true")
    current["subject"] = stranger.subject
    assert http.delete(f"/api/v1/items/{item}").status_code in (403, 404)
    with db.get_connection() as conn:  # even calling the function directly, as this subject's session
        conn.execute("SELECT set_config('app.auth_subject',%s,true)", (stranger.subject,))
        assert conn.execute("SELECT purge_saved_items(%s::uuid[])", ([item],)).fetchone()
    assert user.rows("saved_items", "id", item) and user.rows("extraction_results", "item_id", item)
    current["subject"] = user.subject
    response = http.delete(f"/api/v1/items/{item}")
    assert response.status_code == 204, response.text
    user.nothing_left()


def test_ownership_holds_with_row_level_security_switched_off(env, user):
    """The function filters by owner itself. RLS is disabled inside a transaction that is rolled back."""
    item = user.text()
    user.file(item)
    extracted(env, user, item)
    stranger = User(env)
    with psycopg.connect(env["owner"]) as conn:
        for (table,) in conn.execute("SELECT c.relname FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid "
                                     "WHERE p.polname='item_purge'").fetchall():
            conn.execute(sql.SQL("ALTER TABLE public.{} DISABLE ROW LEVEL SECURITY").format(sql.Identifier(table)))
        conn.execute("GRANT contexo_api TO CURRENT_USER WITH SET TRUE")
        conn.execute("SELECT set_config('app.auth_subject',%s,true)", (stranger.subject,))
        conn.execute("SET LOCAL ROLE contexo_api")
        assert conn.execute("SELECT purge_saved_items(%s::uuid[])", ([item],)).fetchone()[0] == 0
        conn.execute("RESET ROLE")
        assert conn.execute("SELECT count(*) FROM saved_items WHERE id=%s", (item,)).fetchone()[0] == 1
        conn.execute("SELECT set_config('app.auth_subject',%s,true)", (user.subject,))
        conn.execute("SET LOCAL ROLE contexo_api")
        assert conn.execute("SELECT purge_saved_items(%s::uuid[])", ([item],)).fetchone()[0] == 1
        conn.rollback()
    user.delete(item)
    user.nothing_left()


def test_a_deadlocked_delete_is_retried(env, user):
    """Another transaction takes the same two locks in the opposite order, so PostgreSQL aborts the delete once."""
    item = user.text()
    user.file(item)
    result = extracted(env, user, item)
    with psycopg.connect(env["owner"]) as other:
        pid = other.execute("SELECT pg_backend_pid()").fetchone()[0]  # the server's, not the pooler's
        other.execute("SELECT 1 FROM extraction_identities WHERE id=%s FOR UPDATE", (result["extraction_id"],))
        deleting = Deleting(user, item)
        deleting.start()
        deadline = time.monotonic() + 30
        while not env["admin"].execute("SELECT 1 FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                                       (pid,)).fetchone():
            assert time.monotonic() < deadline and deleting.is_alive(), "the delete never reached the identity lock"
        # Completing this proves the delete was the one aborted: it held this job's lock.
        other.execute("SELECT 1 FROM extraction_jobs WHERE extraction_id=%s FOR UPDATE", (result["extraction_id"],))
        assert deleting.is_alive()
        other.commit()
    assert deleting.finish() == 1
    user.nothing_left()
