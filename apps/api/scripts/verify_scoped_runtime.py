"""Disposable-only real worker process checks, launched by verify_scoped_leases."""

import hashlib
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx
from psycopg import sql


MODULE = "app.services.scoped_extraction"
GATED_PROCESSOR = """
import os, time
from pathlib import Path
from app.services import scoped_extraction as worker
extract = worker._extract
gate = Path(os.environ['CONTEXO_TEST_GATE'])
def gated_extract(*args, progress, **kwargs):
    gate.with_suffix('.ready').touch()
    while not gate.exists():
        time.sleep(0.05)
    return extract(*args, progress=progress, **kwargs)
worker._extract = gated_extract
worker.main()
"""
LEGACY_DIAGNOSTICS = """
import os
from pathlib import Path
import psycopg
from app.services.scoped_extraction import main
try:
    main()
except psycopg.Error as exc:
    detail = exc.diag.message_primary or ''
    if not detail.startswith('permission denied for table '):
        detail = ''
    Path(os.environ['CONTEXO_LEGACY_ERROR']).write_text(f'{type(exc).__name__} {detail}')
    raise SystemExit(1)
"""


def wait_for(label, predicate, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(.25)
    raise AssertionError(f"Timed out waiting for {label}")


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def accepting(port_number):
    try:
        with socket.create_connection(("127.0.0.1", port_number), timeout=.25):
            return True
    except OSError:
        return False


def make_tls(directory):
    openssl = os.environ.get("CONTEXO_TEST_OPENSSL") or shutil.which("openssl")
    if not openssl:
        raise RuntimeError("Set CONTEXO_TEST_OPENSSL to the OpenSSL executable")

    def command(*args):
        subprocess.run([openssl, *args], cwd=directory, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    command("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=Contexo disposable test CA", "-keyout", "ca.key", "-out", "ca.pem")
    (directory / "san").write_text("subjectAltName=IP:127.0.0.1\n")
    for name in ("dispatcher", "a", "b", "broker"):
        command("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={name}",
                "-keyout", f"{name}.key", "-out", f"{name}.csr")
        command("x509", "-req", "-days", "1", "-in", f"{name}.csr", "-CA", "ca.pem",
                "-CAkey", "ca.key", "-CAcreateserial", "-extfile", "san", "-out", f"{name}.pem")


def run(admin, config, roles, passwords, fixture, key, jobs):
    storage_only = os.environ.get("CONTEXO_TEST_STORAGE_ONLY") == "1"
    if not key and not storage_only:
        raise RuntimeError("ANYAPI_API_KEY is required for the disposable runtime test")
    if admin.execute("""select 1 from extraction_jobs
        where processing_mode='scoped' and status in ('pending','running') limit 1""").fetchone():
        raise RuntimeError("The disposable scoped queue must be empty before running isolated fixtures")
    processes = []
    tag = uuid4().hex[:10]
    legacy_login = f"lease_legacy_{tag}"
    policy = f"fixture_jobs_{tag}"
    password = uuid4().hex + uuid4().hex

    def url(login, secret):
        from urllib.parse import quote

        return (f"postgresql://{quote(login, safe='')}:{quote(secret, safe='')}@"
                f"{config['host']}/{config['dbname']}?sslmode=require")

    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)

    def status(job):
        return admin.execute(
            "select status,scoped_processor_login,attempts from extraction_jobs where id=%s", (job,)
        ).fetchone()

    def results(job):
        return admin.execute("select count(*) from extraction_results where job_id=%s", (job,)).fetchone()[0]

    def create(label, mode="scoped"):
        return fixture(f"{label}-{tag}", mode, runtime_url=f"https://example.com/?contexo={label}-{tag}")

    def api_client(email, password):
        with httpx.Client(base_url="http://localhost:3300", trust_env=False, timeout=20,
                          headers={"Origin": "http://localhost:3300"}) as auth:
            login = auth.post("/api/auth/sign-in/email", json={"email": email, "password": password})
            login.raise_for_status()
            # Treat this fixed loopback URL as a secure context, as browsers do.
            for cookie in auth.cookies.jar:
                cookie.secure = False
            session = auth.get("/api/auth/get-session").raise_for_status()
            token = session.headers.get("set-auth-jwt")
            if not token:
                token = auth.get("/api/auth/token").raise_for_status().json()["token"]
        return httpx.Client(base_url="http://localhost:8300/api/v1", trust_env=False, timeout=20,
                            headers={"Authorization": f"Bearer {token}"})

    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        make_tls(directory)
        digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert((directory / "dispatcher.pem").read_text())).hexdigest()
        ports = {"a": port(), "b": port()}

        def launch(role, cert=None, gate=None, **overrides):
            system_names = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE", "COMSPEC"}
            env = {name: value for name, value in os.environ.items() if name.upper() in system_names} | {
                "DATABASE_URL": "", "DATABASE_API_URL": "", "DATABASE_WORKER_URL": "",
                "EXTRACTION_DISPATCHER_DATABASE_URL": "", "EXTRACTION_PROCESSOR_DATABASE_URL": "",
                "EXTRACTION_BROKER_URL": "", "ANYAPI_API_KEY": "", "RLS_ENABLED": "true",
                "PYTHONUNBUFFERED": "1", "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            } | overrides
            if cert:
                env.update(EXTRACTION_TLS_CA=str(directory / "ca.pem"),
                           EXTRACTION_TLS_CERT=str(directory / f"{cert}.pem"),
                           EXTRACTION_TLS_KEY=str(directory / f"{cert}.key"))
            args = [sys.executable, "-m", MODULE, role]
            if gate:
                env["CONTEXO_TEST_GATE"] = str(gate)
                args = [sys.executable, "-c", GATED_PROCESSOR, role]
            if role == "legacy":
                env["CONTEXO_LEGACY_ERROR"] = str(directory / "legacy-error")
                args = [sys.executable, "-c", LEGACY_DIAGNOSTICS, role]
            proc = subprocess.Popen(args, env=env, cwd=directory, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            processes.append(proc)
            return proc

        def processor(name, index, gate=None, api_key=key, broker_url=""):
            proc = launch("processor", cert=name, gate=gate, ANYAPI_API_KEY=api_key,
                          EXTRACTION_LISTEN_PORT=str(ports[name]), EXTRACTION_TRUSTED_PEER_SHA256=digest,
                          EXTRACTION_BROKER_URL=broker_url,
                          EXTRACTION_PROCESSOR_DATABASE_URL=url(roles[index], passwords[index]))
            wait_for(f"processor {name} listener", lambda: accepting(ports[name]), timeout=15)
            return proc

        def dispatch(name, index):
            return launch("dispatcher", cert="dispatcher", EXTRACTION_TARGET_LOGIN=roles[index],
                          EXTRACTION_PROCESSOR_URL=f"https://127.0.0.1:{ports[name]}",
                          EXTRACTION_DISPATCHER_DATABASE_URL=url(roles[0], passwords[0]))

        def storage_recovery():
            from app.core.storage import get_storage_bucket, get_storage_client

            broker_login = f"lease_broker_{tag}"
            broker_password = uuid4().hex + uuid4().hex
            broker_port = port()
            processor_pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert((directory / "b.pem").read_text())).hexdigest()
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(broker_login), sql.Literal(broker_password)))
            try:
                admin.execute(sql.SQL("GRANT contexo_broker_scope TO {}").format(sql.Identifier(broker_login)))
                storage_env = {name: os.environ[name] for name in (
                    "NEON_STORAGE_ENDPOINT", "NEON_STORAGE_REGION", "NEON_STORAGE_BUCKET",
                    "NEON_STORAGE_ACCESS_KEY_ID", "NEON_STORAGE_SECRET_ACCESS_KEY",
                )}
                broker = launch("broker", cert="broker", EXTRACTION_LISTEN_PORT=str(broker_port),
                                EXTRACTION_TRUSTED_PEER_SHA256=processor_pin,
                                EXTRACTION_BROKER_DATABASE_URL=url(broker_login, broker_password),
                                EXTRACTION_TARGET_LOGIN=roles[2], **storage_env)
                wait_for("storage broker listener", lambda: accepting(broker_port), timeout=15)
                worker = processor("b", 2, api_key="", broker_url=f"https://127.0.0.1:{broker_port}")
                dispatcher = dispatch("b", 2)
                client, bucket = get_storage_client(), get_storage_bucket()
                data = b"Disposable storage retry test.\n"
                digest = hashlib.sha256(data).hexdigest()
                object_key = f"runtime-fixtures/{tag}/sha256/{digest}/fixture.txt"
                missing, _ = fixture(f"download-retry-{tag}", "scoped",
                                     storage_object=(bucket, object_key, len(data), digest))
                wait_for("storage download failure", lambda: status(missing) == ("pending", None, 1))
                assert results(missing) == 0
                client.put_object(Bucket=bucket, Key=object_key, Body=data, ContentType="text/plain")
                admin.execute("update extraction_jobs set available_at=clock_timestamp() where id=%s", (missing,))
                wait_for("verified download on retry", lambda: status(missing) == ("completed", None, 2))
                assert results(missing) == 1
                invalid_digest = "0" * 64
                mismatch_key = f"runtime-fixtures/{tag}/sha256/{invalid_digest}/fixture.txt"
                client.put_object(Bucket=bucket, Key=mismatch_key, Body=data, ContentType="text/plain")
                mismatch, _ = fixture(f"checksum-invalid-{tag}", "scoped",
                                      storage_object=(bucket, mismatch_key, len(data), invalid_digest))
                wait_for("incorrect checksum rejected", lambda: status(mismatch) == ("dead", None, 1))
                assert results(mismatch) == 0
                assert all(proc.poll() is None for proc in (broker, worker, dispatcher))
                print("Neon storage: missing object retried, verified download completed, and incorrect SHA-256 rejected.",
                      flush=True)
            finally:
                for proc in reversed(processes):
                    stop(proc)
                admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(broker_login)))

        def http_flow():
            gate_b = directory / "http-go"
            processor("b", 2, gate_b)
            with api_client(os.environ["CONTEXO_TEST_HTTP_EMAIL"], os.environ["CONTEXO_TEST_HTTP_PASSWORD"]) as api:
                name = "Disposable extraction verification"
                item_id = api.post("/items", json={"title": name,
                    "source_url": f"https://example.com/?contexo=http-{tag}"}).raise_for_status().json()["id"]
                assert admin.execute("select count(*) from extraction_jobs where item_id=%s",
                                     (item_id,)).fetchone() == (0,)
                space_id = api.post("/spaces", json={"name": name}).raise_for_status().json()["id"]
                api.post(f"/spaces/{space_id}/items", json={"item_ids": [item_id]}).raise_for_status()
                job_id, = admin.execute("""update extraction_jobs set processing_mode='scoped'
                    where item_id=%s and status='pending' returning id""", (item_id,)).fetchone()
                jobs.append(job_id)
                dispatch("b", 2)
                wait_for("HTTP-created item in extraction", gate_b.with_suffix(".ready").exists)
                with api.stream("GET", f"/spaces/{space_id}/extractions/events", timeout=45) as stream:
                    stream.raise_for_status()
                    lines = stream.iter_lines()
                    assert next(lines) == "event: status"
                    initial = next(lines)
                    assert '"status":"running"' in initial and '"stage":"extracting_text"' in initial
                    gate_b.touch()
                    assert any('"status":"completed"' in line for line in lines)
                returned = api.get(f"/spaces/{space_id}/items/{item_id}/extraction/content")
                text = returned.raise_for_status().json()["text"]
                assert text and admin.execute(
                    "select extracted_text from extraction_results where job_id=%s", (job_id,)
                ).fetchone() == (text,)
                assert status(job_id) == ("completed", None, 1) and results(job_id) == 1
                print("Authenticated HTTP capture and Space membership, live SSE running-to-completed, "
                      "and content endpoint verified.", flush=True)
                print(f"Disposable Space path: /spaces/{space_id}", flush=True)

        try:
            if storage_only:
                storage_recovery()
                return
            if os.environ.get("CONTEXO_TEST_HTTP_EMAIL"):
                http_flow()
                return
            gate_a, gate_b = directory / "a-go", directory / "b-go"
            a = processor("a", 1, gate_a)
            b = processor("b", 2, gate_b)
            legacy_job, legacy_owner = create("legacy", "legacy")
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(legacy_login), sql.Literal(password)))
            admin.execute(sql.SQL("GRANT contexo_worker TO {}").format(sql.Identifier(legacy_login)))
            admin.execute(sql.SQL("""CREATE POLICY {} ON extraction_jobs AS RESTRICTIVE TO {}
                USING (owner_id={}) WITH CHECK (owner_id={})""").format(
                    sql.Identifier(policy), sql.Identifier(legacy_login),
                    sql.Literal(legacy_owner), sql.Literal(legacy_owner)))
            # Model a legacy assignment already in flight when scoped mode is
            # introduced. The restarted loop must leave it alone until expiry.
            legacy_token = uuid4()
            admin.execute("""update extraction_jobs set status='running',attempts=1,lease_token=%s,
                lease_expires_at=clock_timestamp()+interval '10 minutes' where id=%s""",(legacy_token,legacy_job))
            admin.execute("""insert into extraction_job_attempts(owner_id,extraction_id,job_id,attempt_no,status,lease_token,lease_expires_at)
                select owner_id,extraction_id,id,1,'running',lease_token,lease_expires_at from extraction_jobs where id=%s""",(legacy_job,))
            legacy = launch("legacy", DATABASE_URL=url(legacy_login, password),
                            DATABASE_WORKER_URL=url(legacy_login, password), ANYAPI_API_KEY=key)
            first, _ = create("crash")
            da = dispatch("a", 1)
            wait_for("processor A in extraction", gate_a.with_suffix(".ready").exists)
            second, _ = create("concurrent")
            db = dispatch("b", 2)
            wait_for("processor B in extraction", gate_b.with_suffix(".ready").exists)
            assert status(first) == ("running", roles[1], 1)
            assert status(second) == ("running", roles[2], 1)
            assert all(proc.poll() is None for proc in (a, b, da, db, legacy))
            assert status(legacy_job)==("running",None,1) and results(legacy_job)==0
            admin.execute("""update extraction_jobs set lease_expires_at=clock_timestamp()-interval '1 second'
                where id=%s""",(legacy_job,))
            admin.execute("""update extraction_job_attempts set lease_expires_at=clock_timestamp()-interval '1 second'
                where job_id=%s and attempt_no=1""",(legacy_job,))
            def legacy_completed():
                if legacy.poll() is not None:
                    error_file = directory / "legacy-error"
                    error = error_file.read_text() if error_file.exists() else "no database diagnostic"
                    raise AssertionError(f"Legacy worker exited: {error}")
                return status(legacy_job) == ("completed", None, 2)

            wait_for("legacy-mode completion with both scoped leases active", legacy_completed)
            assert results(legacy_job) == 1 and results(first) == results(second) == 0
            assert admin.execute("select status from extraction_job_attempts where job_id=%s order by attempt_no",(legacy_job,)).fetchall()==[("abandoned",),("completed",)]
            print("Mixed mode: legacy loop recovered a pre-existing expired attempt while two scoped processors held distinct jobs.", flush=True)

            stop(da)
            stop(a)
            assert status(first) == ("running", roles[1], 1)
            assert results(first) == 0
            # Advance only the killed fixture's lease to exercise real reclaim without a ten-minute delay.
            admin.execute("update extraction_jobs set lease_expires_at=clock_timestamp()-interval '1 second' where id=%s",
                          (first,))
            gate_b.touch()
            wait_for("both scoped results", lambda: status(first)[0] == status(second)[0] == "completed")
            assert status(first) == ("completed", None, 2) and status(second) == ("completed", None, 1)
            assert results(first) == results(second) == 1
            assert admin.execute("""select status from extraction_job_attempts
                where job_id=%s order by attempt_no""", (first,)).fetchall() == [("abandoned",), ("completed",)]
            print("Crash recovery: terminated A; B reclaimed the expired lease and committed one result.", flush=True)

            stop(db)
            retry, _ = create("provider-retry")
            invalid = processor("a", 1, api_key="invalid-disposable-test-key")
            da = dispatch("a", 1)
            wait_for("real AnyAPI failure recorded as pending", lambda: status(retry) == ("pending", None, 1))
            assert results(retry) == 0
            stop(da)
            stop(invalid)
            admin.execute("update extraction_jobs set available_at=clock_timestamp() where id=%s", (retry,))
            dispatch("b", 2)
            wait_for("retry with real AnyAPI credentials", lambda: status(retry) == ("completed", None, 2))
            assert results(retry) == 1
            for job in (first, second, retry):
                assert admin.execute("""select p.provider='AnyAPI', r.provenance_status,
                    p.request_record->>'source_url'=v.source_url, length(r.extracted_text)>0,
                    p.response_at>=p.request_at,
                    p.response_record->>'output_sha256'=encode(sha256(convert_to(r.data::text,'UTF8')),'hex')
                    from extraction_results r join provider_execution_evidence p on p.id=r.provider_evidence_id
                    join content_versions v on v.id=r.content_version_id where r.job_id=%s""",
                    (job,)).fetchone() == (True, "provider_unverified", True, True, True, True)
            print("Real AnyAPI rejection and successful retry verified, with persisted URL, text and output digest.",
                  flush=True)
        finally:
            for proc in reversed(processes):
                stop(proc)
            admin.execute(sql.SQL("DROP POLICY IF EXISTS {} ON extraction_jobs").format(sql.Identifier(policy)))
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(legacy_login)))
