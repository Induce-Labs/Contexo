"""End to end against a throwaway local Postgres with every migration applied.

CONTEXO_TEST_EVENT_DISPATCH=postgresql://postgres@127.0.0.1:55442/postgres
Creates roles and rows, so it refuses anything that is not localhost.
"""

import datetime
import ipaddress
import os
import ssl
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import psycopg
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from app.core import db as core_db
from app.core.config import get_settings
from app.services import coordinator, derivation_worker, scoped_extraction, spaces, wakeup

ADMIN = os.environ.get("CONTEXO_TEST_EVENT_DISPATCH")
pytestmark = pytest.mark.skipif(not ADMIN, reason="Throwaway local database not configured")


@pytest.fixture(scope="module")
def db():
    assert conninfo_to_dict(ADMIN)["host"] in {"127.0.0.1", "localhost"}
    suffix = uuid4().hex[:8]
    roles = {"dispatcher": ["contexo_dispatch_scope"], "processor": ["contexo_processor_scope"],
             "derivation": ["contexo_derivation_scope"], "recovery": ["contexo_api"], "outsider": ["contexo_worker"]}
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("UPDATE content_derivation_jobs SET status='cancelled',processor_login=NULL,"
                      "capability_digest=NULL,lease_expires_at=NULL")
        admin.execute("UPDATE extraction_jobs SET status='dead',scoped_processor_login=NULL,"
                      "scoped_capability_digest=NULL,lease_expires_at=NULL WHERE status IN ('pending','running')")
        admin.execute("DELETE FROM extraction_lease.processors")
        dsns = {}
        for name, groups in roles.items():
            role = f"t_{name}_{suffix}"
            admin.execute(f"CREATE ROLE {role} LOGIN")
            for group in groups:
                admin.execute(f"GRANT {group} TO {role}")
            target = conninfo_to_dict(ADMIN)  # the services require URL-form credentials
            dsns[name] = f"postgresql://{role}@{target['host']}:{target.get('port', 5432)}/{target['dbname']}"
        login = conninfo_to_dict(dsns["processor"])["user"]
        admin.execute("INSERT INTO extraction_lease.processors(login) VALUES (%s)", (login,))
    return {"admin": ADMIN, "login": login, **dsns}


def add_text_items(db, count):
    subject = str(uuid4())
    with psycopg.connect(db["admin"], row_factory=dict_row) as conn:
        conn.execute("select set_config('app.auth_subject',%s,false)", (subject,))
        conn.execute("select register_current_app_user()")
        space = spaces.create_space(conn, subject, "Event test", None)["id"]
        items = [conn.execute("""insert into saved_items(user_id,category_id,content_type,title,extracted_text)
                     values(%s,'texts','text',%s,%s) returning id""",
                     (subject, f"note {n}", f"Saved note {n}")).fetchone()["id"]
                 for n in range(count)]
        spaces.add_items(conn, space, subject, items)
        conn.execute("""update extraction_jobs set processing_mode='scoped'
                        where item_id=any(%s) and status='pending'""", (items,))
        conn.commit()
    return items


def due(db, role, function):
    return wakeup.seconds_until_due(lambda statement: scoped_extraction.query(db[role], statement), function)


def statuses(db, table, items):
    with psycopg.connect(db["admin"]) as conn:
        return [row[0] for row in conn.execute(
            f"select status from {table} where item_id=any(%s) order by created_at,id", (items,))]


def certificates(directory):
    def key():
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)

    now = datetime.datetime.now(datetime.timezone.utc)

    def build(name, subject_key, issuer, issuer_key, extensions):
        builder = (x509.CertificateBuilder()
                   .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
                   .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
                   .public_key(subject_key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - datetime.timedelta(minutes=5))
                   .not_valid_after(now + datetime.timedelta(days=1)))
        for extension, critical in extensions:
            builder = builder.add_extension(extension, critical)
        return builder.sign(issuer_key, hashes.SHA256())

    ca_key, leaf_key = key(), key()
    usage = {name: False for name in ("content_commitment", "key_encipherment", "data_encipherment",
                                      "key_agreement", "encipher_only", "decipher_only")}
    ca = build("ca", ca_key, "ca", ca_key, [
        (x509.BasicConstraints(ca=True, path_length=None), True),
        (x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, **usage), True),
        (x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)])
    leaf = build("worker", leaf_key, "ca", ca_key, [
        (x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False),
        (x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)])
    pem = serialization.Encoding.PEM
    values = {"CA": ca.public_bytes(pem), "CERT": leaf.public_bytes(pem),
              "KEY": leaf_key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())}
    return {f"EXTRACTION_TLS_{name}_PEM": value.decode() for name, value in values.items()}, \
        ssl.PEM_cert_to_DER_cert(values["CERT"].decode())


def test_only_the_intended_roles_can_ask_for_due_times(db):
    assert due(db, "recovery", "extraction_next_due") is None
    assert due(db, "recovery", "derivation_next_due") is None
    assert due(db, "outsider", "extraction_next_due") is wakeup.UNKNOWN  # e.g. a queue-worker login


def test_leases_retries_and_recovery(db, monkeypatch):
    items = add_text_items(db, 2)
    assert due(db, "dispatcher", "extraction_next_due") == 0
    first = scoped_extraction.claim(db["dispatcher"], db["login"])
    assert 590 < due(db, "dispatcher", "extraction_next_due") <= 600  # busy: wait for the lease
    assert scoped_extraction.claim(db["dispatcher"], db["login"]) is None
    # The processor dies: once the lease lapses the same job is claimable again.
    with psycopg.connect(db["admin"]) as conn:
        conn.execute("update extraction_jobs set lease_expires_at=clock_timestamp() where id=%s", (first.job_id,))
    assert due(db, "dispatcher", "extraction_next_due") == 0
    again = scoped_extraction.claim(db["dispatcher"], db["login"])
    assert again.job_id == first.job_id and again.generation == first.generation + 1
    scoped_extraction.query(db["processor"], "select extraction_lease.fail_job(%s,%s,%s,%s)", (*again.params, True))
    assert due(db, "dispatcher", "extraction_next_due") == 0  # the other job is waiting
    other = scoped_extraction.claim(db["dispatcher"], db["login"])
    scoped_extraction.query(db["processor"], "select extraction_lease.fail_job(%s,%s,%s,%s)", (*other.params, False))
    assert 50 < due(db, "dispatcher", "extraction_next_due") <= 120  # retry backoff is preserved
    with psycopg.connect(db["admin"]) as conn:
        conn.execute("update extraction_jobs set status='dead' where item_id=any(%s) and status='pending'", (items,))
    assert due(db, "dispatcher", "extraction_next_due") is None


def test_stuck_jobs_are_visible(db):
    items = add_text_items(db, 1)
    with psycopg.connect(db["admin"]) as conn:
        conn.execute("update extraction_jobs set available_at=clock_timestamp()-interval '1 hour' where item_id=any(%s)", (items,))

    def health():
        with psycopg.connect(db["recovery"], row_factory=dict_row) as conn:
            return {row["queue"]: row for row in conn.execute("select * from extraction_lease.queue_health()")}

    stuck = health()["extraction"]
    assert stuck["waiting"] == 1 and stuck["running"] == 0 and stuck["oldest_overdue_seconds"] > 3500
    claimed = scoped_extraction.claim(db["dispatcher"], db["login"])
    with psycopg.connect(db["admin"]) as conn:
        conn.execute("update extraction_jobs set lease_expires_at=clock_timestamp()-interval '30 minutes' where id=%s", (claimed.job_id,))
    stuck = health()["extraction"]
    assert stuck["expired_leases"] == 1 and stuck["oldest_overdue_seconds"] > 1700
    with psycopg.connect(db["outsider"]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select * from extraction_lease.queue_health()")
    with psycopg.connect(db["admin"]) as conn:
        conn.execute("""update extraction_jobs set status='dead',scoped_processor_login=null,scoped_capability_digest=null,
                        lease_expires_at=null where item_id=any(%s)""", (items,))


def test_cold_processor_drains_several_jobs_then_indexing(db, monkeypatch, tmp_path):
    environment, certificate = certificates(tmp_path)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    fingerprint = __import__("hashlib").sha256(certificate).hexdigest()
    with __import__("socket").socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("EXTRACTION_LISTEN_PORT", str(port))
    url = f"https://127.0.0.1:{port}"
    items = add_text_items(db, 3)

    busy, dispatcher = threading.Lock(), None

    def handle(assignment):
        if not busy.acquire(blocking=False):
            raise scoped_extraction.ProcessorBusy()

        def run():
            try:
                scoped_extraction.process(db["processor"], assignment, anyapi_key=None)
            finally:
                busy.release()
                dispatcher.wake()  # what the real processor does over HTTP

        threading.Thread(target=run, daemon=True).start()

    client = httpx.Client(verify=scoped_extraction.client_tls(), trust_env=False, timeout=5)

    # Processor asleep: nothing is claimed and no attempt is used.
    with pytest.raises(scoped_extraction.ProcessorUnavailable):
        scoped_extraction.processor_ready(client, url, delays=(0,))
    with psycopg.connect(db["admin"]) as conn:
        assert conn.execute("select sum(attempts) from extraction_jobs where item_id=any(%s)", (items,)).fetchone()[0] == 0

    dispatcher = wakeup.Drainer(
        lambda: scoped_extraction.dispatch_when_ready(db["dispatcher"], db["login"], url, client),
        lambda: due(db, "dispatcher", "extraction_next_due")).start()
    time.sleep(1.5)  # the cold start
    threading.Thread(target=scoped_extraction.serve,
                     args=(handle, fingerprint, lambda: 409 if busy.locked() else 200), daemon=True).start()
    deadline = time.monotonic() + 30
    while statuses(db, "extraction_jobs", items) != ["completed"] * 3:
        assert time.monotonic() < deadline, statuses(db, "extraction_jobs", items)
        time.sleep(0.2)
    dispatcher.stop()
    with psycopg.connect(db["admin"]) as conn:
        assert conn.execute("select max(attempts) from extraction_jobs where item_id=any(%s)", (items,)).fetchone()[0] == 1

    # Each result queued an indexing job; one wake-up drains them all.
    assert statuses(db, "content_derivation_jobs", items) == ["pending"] * 3
    assert due(db, "derivation", "derivation_next_due") == 0
    monkeypatch.setattr(derivation_worker, "request_embeddings",
                        lambda _client, _key, texts, config: [[0.1] * config.dimensions for _ in texts])
    indexing = wakeup.Drainer(lambda: derivation_worker.run_once(db["derivation"], "unused"),
                              lambda: due(db, "derivation", "derivation_next_due"))
    assert indexing.drain() is None  # drained, idle, no timer left
    assert statuses(db, "content_derivation_jobs", items) == ["completed"] * 3


def free_port():
    with __import__("socket").socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_real_service_commands_wake_each_other(db, monkeypatch, tmp_path):
    """The actual `processor` and `dispatcher` entry points plus the API coordinator."""
    environment, certificate = certificates(tmp_path)
    token = "w" * 40
    processor_port, dispatcher_port = free_port(), free_port()
    indexing_wakes = []
    indexing = wakeup.serve_wake("127.0.0.1", 0, token, lambda: indexing_wakes.append(1))
    shared = {**os.environ, **environment, "WORKER_DISPATCH_MODE": "event", "WORKER_WAKE_TOKEN": token,
              "WORKER_WAKE_HOST": "127.0.0.1", "ENVIRONMENT": "development", "RLS_ENABLED": "false",
              "DATABASE_URL": "",
              "DISPATCHER_WAKE_URL": f"http://127.0.0.1:{dispatcher_port}/wake",
              "DERIVATION_WAKE_URL": f"http://127.0.0.1:{indexing.server_address[1]}/wake"}
    fingerprint = __import__("hashlib").sha256(certificate).hexdigest()
    processor_env = {**shared, "EXTRACTION_PROCESSOR_DATABASE_URL": db["processor"],
                     "EXTRACTION_LISTEN_HOST": "127.0.0.1", "EXTRACTION_LISTEN_PORT": str(processor_port),
                     "EXTRACTION_TRUSTED_PEER_SHA256": fingerprint}
    processor_env.pop("EXTRACTION_BROKER_URL", None)
    dispatcher_env = {**shared, "EXTRACTION_DISPATCHER_DATABASE_URL": db["dispatcher"],
                      "EXTRACTION_TARGET_LOGIN": db["login"],
                      "EXTRACTION_PROCESSOR_URL": f"https://127.0.0.1:{processor_port}",
                      "WORKER_WAKE_PORT": str(dispatcher_port)}

    def start(role, env):
        log = open(tmp_path / f"{role}.log", "w")
        return subprocess.Popen([sys.executable, "-m", "app.services.scoped_extraction", role],
                                env=env, stdout=log, stderr=log)

    processes = [start("processor", processor_env), start("dispatcher", dispatcher_env)]
    api = None
    try:
        health = f"http://127.0.0.1:{dispatcher_port}/health"
        deadline = time.monotonic() + 30
        while True:
            try:
                httpx.get(health, timeout=1).raise_for_status()
                break
            except httpx.HTTPError:
                assert time.monotonic() < deadline, (tmp_path / "dispatcher.log").read_text()
                time.sleep(0.2)
        time.sleep(1)  # startup drain found nothing; the dispatcher is now blocked
        items = add_text_items(db, 2)
        time.sleep(1.5)
        assert statuses(db, "extraction_jobs", items) == ["pending"] * 2  # no polling

        monkeypatch.setenv("DATABASE_URL", db["recovery"])
        monkeypatch.setenv("RLS_ENABLED", "false")
        get_settings.cache_clear()
        monkeypatch.setattr(core_db, "_idle", [])  # other tests leave mock connections pooled
        api = coordinator.Coordinator(SimpleNamespace(
            worker_recovery_seconds=600, worker_wake_token=token,
            dispatcher_wake_url=dispatcher_env["DISPATCHER_WAKE_URL"], derivation_wake_url=None),
            scan_imports=None).start()
        deadline = time.monotonic() + 30
        while statuses(db, "extraction_jobs", items) != ["completed"] * 2:
            assert time.monotonic() < deadline, (tmp_path / "processor.log").read_text()
            time.sleep(0.2)
        while not indexing_wakes:
            assert time.monotonic() < deadline, "processor did not wake indexing"
            time.sleep(0.1)
    finally:
        if api:
            api.stop()
        for process in processes:
            process.terminate()
            process.wait(timeout=10)
        indexing.shutdown()
        indexing.server_close()
        get_settings.cache_clear()
        with psycopg.connect(db["admin"]) as conn:
            conn.execute("UPDATE content_derivation_jobs SET status='cancelled' WHERE status='pending'")
