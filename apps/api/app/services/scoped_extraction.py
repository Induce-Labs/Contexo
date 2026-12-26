"""Out-of-process dispatcher and processor for the scoped extraction queue."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import ssl
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from time import sleep
from uuid import UUID

import httpx
import psycopg
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.core.db import get_extraction_database_url
from app.core.logging import configure_logging
from app.services.document_extraction import extract_document
from app.services.extraction_worker import _extract, _text, saved_text_result, AnyAPIRequestError
from app.services.remote_images import fetch_remote_image
from app.services import wakeup

LOG = logging.getLogger(__name__)
MAX_ASSIGNMENT_BYTES = 1024
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class Assignment:
    job_id: UUID
    generation: int
    capability: bytes = field(repr=False)

    @property
    def params(self):
        return self.job_id, self.generation, self.capability

    def payload(self):
        return {"job_id": str(self.job_id), "generation": self.generation, "capability": self.capability.hex()}

    @classmethod
    def parse(cls, payload):
        generation = payload["generation"]
        capability = bytes.fromhex(payload["capability"])
        if type(generation) is not int or generation < 1 or len(capability) != 32:
            raise ValueError("Invalid assignment")
        return cls(UUID(payload["job_id"]), generation, capability)


def query(dsn, statement, params=()):
    with psycopg.connect(dsn, connect_timeout=10, prepare_threshold=None) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        cursor = conn.execute(statement, params)
        return cursor.fetchone()


def claim(dsn, processor_login):
    row = query(dsn, "select * from extraction_lease.claim_jobs(%s)", (processor_login,))
    return Assignment(row[0], row[1], bytes(row[2])) if row else None


def _load_tls_credentials(context):
    ca, certificate, key = (os.environ.get(f"EXTRACTION_TLS_{name}_PEM") for name in ("CA", "CERT", "KEY"))
    if any((ca, certificate, key)):
        if not all((ca, certificate, key)):
            raise ValueError("The CA, certificate, and key PEM values must all be configured")
        context.load_verify_locations(cadata=ca)
        with TemporaryDirectory(prefix="contexo-worker-tls-") as directory:
            cert_path, key_path = Path(directory) / "cert", Path(directory) / "key"
            cert_path.write_text(certificate, encoding="ascii")
            with open(os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="ascii") as key_file:
                key_file.write(key)
            context.load_cert_chain(cert_path, key_path)
        return
    context.load_verify_locations(os.environ["EXTRACTION_TLS_CA"])
    context.load_cert_chain(os.environ["EXTRACTION_TLS_CERT"], os.environ["EXTRACTION_TLS_KEY"])


def client_tls():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    _load_tls_credentials(context)
    return context


def dispatch_once(dsn, login, processor_url, client):
    if httpx.URL(processor_url).scheme != "https":
        raise ValueError("Processor endpoint requires HTTPS")
    assignment = claim(dsn, login)
    if not assignment:
        return False
    # On an ambiguous delivery failure the database lease expires naturally.
    client.post(processor_url, json=assignment.payload()).raise_for_status()
    return True


class ProcessorUnavailable(Exception):
    pass


def processor_ready(client, processor_url, delays=wakeup.WAKE_DELAYS, wait=sleep):
    """True when the processor can take a job, False when busy. Waits out a cold start."""
    for delay in delays:
        wait(delay)
        try:
            status = client.get(processor_url).status_code
        except httpx.HTTPError:
            continue
        if status in (200, 409):
            return status == 200
    raise ProcessorUnavailable()


def dispatch_when_ready(dsn, login, processor_url, client):
    """Event mode: claim only when a job is due and the processor has confirmed it is ready."""
    due = wakeup.seconds_until_due(lambda statement: query(dsn, statement), "extraction_next_due")
    if due is not wakeup.UNKNOWN and (due is None or due > 0):
        return False  # nothing to do, so do not wake the processor
    if not processor_ready(client, processor_url):
        return False  # it wakes the dispatcher when it finishes
    return dispatch_once(dsn, login, processor_url, client)


def download_input(assignment, broker_url):
    if httpx.URL(broker_url).scheme != "https":
        raise ValueError("Broker endpoint requires HTTPS")
    with httpx.Client(verify=client_tls(), trust_env=False, timeout=60) as broker:
        response = broker.post(broker_url, json=assignment.payload())
        response.raise_for_status()
        manifest = response.json()

    if httpx.URL(manifest["url"]).scheme != "https":
        raise ValueError("Storage endpoint requires HTTPS")
    expected_size = manifest["byte_size"]
    if not 0 < expected_size <= MAX_UPLOAD_BYTES:
        raise ValueError("Invalid storage size")
    data = bytearray()
    with httpx.Client(trust_env=False, timeout=60) as storage:
        with storage.stream("GET", manifest["url"]) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > expected_size:
                    raise ValueError("Storage size exceeds manifest")
    if len(data) != expected_size or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), manifest["sha256"]):
        raise ValueError("Storage bytes do not match manifest")
    return bytes(data), manifest


def _evidence(calls):
    return Jsonb({"calls": [
        {"sku": call.get("sku"), "provider": call.get("provider"),
         "succeeded": call.get("succeeded", True),
         "cost": str(call.get("cost")) if call.get("cost") is not None else None,
         "request_at": call["request_at"].isoformat() if call.get("request_at") else None,
         "response_at": call["response_at"].isoformat() if call.get("response_at") else None}
        for call in calls
    ]})


def process(dsn, assignment, *, anyapi_key, broker_url=None):
    params = assignment.params
    row = query(dsn, "select * from extraction_lease.get_extraction_inputs(%s,%s,%s)", params)
    if row is None:
        raise RuntimeError("Missing extraction input")
    kind, source_url, version_id, manifest_id = row
    stop = Event()
    lost = Event()

    def renew():
        while not stop.wait(30):
            try:
                query(dsn, "select extraction_lease.renew_job_lease(%s,%s,%s)", params)
            except psycopg.Error:
                lost.set()
                return

    heartbeat = Thread(target=renew, daemon=True)
    heartbeat.start()

    def progress(stage=None, **_):
        if lost.is_set():
            raise RuntimeError("Extraction lease lost")
        if stage and stage != "completed":
            query(dsn, "select extraction_lease.update_progress(%s,%s,%s,%s)", (*params, stage))

    failure_code = "scoped_extraction_failed"
    calls = []  # kept outside the try: provider calls already made outlive a failed extraction
    try:
        evidence = None
        if kind == "text":
            progress(stage="extracting_text")
            row = query(dsn,"select extraction_lease.get_saved_text(%s,%s,%s)",params)
            result = saved_text_result(row[0] if row else {})
        elif kind in {"document", "image"} and manifest_id and broker_url:
            progress(stage="downloading_file")
            failure_code = "storage_download_failed"
            try:
                raw, manifest = download_input(assignment, broker_url)
            except ValueError:
                failure_code = "storage_integrity_failed"
                raise
            failure_code = "scoped_extraction_failed"
            original_name = query(dsn,"select extraction_lease.get_document_name(%s,%s,%s)",params)[0]
            result = extract_document(raw, filename=original_name or manifest["filename"], mime_type=manifest["mime_type"], progress=progress)
            result["document"]["metadata"]["input_reference"] = {
                "content_version_id":str(version_id),"manifest_id":str(manifest_id),
                "sha256":manifest["sha256"],"byte_size":manifest["byte_size"],
            }
        elif kind == "image" and manifest_id is None and source_url:
            # Browser-captured images have a lease-bound public URL rather than
            # an uploaded object manifest. No storage attestation is claimed.
            progress(stage="downloading_file")
            failure_code = "storage_download_failed"
            raw, mime, filename = fetch_remote_image(source_url)
            failure_code = "scoped_extraction_failed"
            result = extract_document(raw, filename=filename, mime_type=mime, progress=progress)
        elif kind in {"webpage", "social_post", "social_profile"} and source_url and anyapi_key:
            failure_code = "provider_request_failed"
            if kind == "webpage":
                progress(stage="extracting_text")
            result, _ = _extract(kind, source_url, anyapi_key, calls, progress=progress)
            evidence = _evidence(calls)
        else:
            failure_code = "provider_or_input_unavailable"
            raise ValueError("Extraction provider or input is unavailable")
        # A lost lease stores nothing, but provider calls already made are still reported: if the item was
        # deleted meanwhile, finishing records their cost (db/migrations/080).
        if lost.is_set() and evidence is None:
            return
        query(dsn, "select extraction_lease.finish_job(%s,%s,%s,%s,%s,%s)",
              (*params, Jsonb(result), _text(result) or _text(result.get("data")), evidence))
    except Exception as exc:
        # Never include URLs, capabilities, or provider responses in logs.
        LOG.warning("Scoped extraction failed (%s)", type(exc).__name__)
        if calls:
            # If the job was cancelled or deleted midway, this is the only record of what was charged.
            try:
                if query(dsn, "select extraction_lease.record_lost_calls(%s,%s,%s,%s)", (*params, _evidence(calls)))[0]:
                    return
            except psycopg.Error as error:
                LOG.warning("Provider calls not recorded (%s)", type(error).__name__)
        if not lost.is_set():
            try:
                retryable = not isinstance(exc,ValueError)
                if isinstance(exc,AnyAPIRequestError):
                    if exc.code in {"source_http_429","provider_http_429"}:
                        failure_code = "provider_rate_limited"
                    elif exc.code in {"source_content_unavailable","unsupported_source_content_type","source_http_404","source_http_410"}:
                        failure_code = "unsupported_source"
                        retryable = False
                    elif exc.code == "provider_timeout":
                        failure_code = "provider_timeout"
                    else:
                        failure_code = "provider_fetch_failed"
                query(dsn, "select extraction_lease.fail_job(%s,%s,%s,%s,%s)",
                      (*params, retryable, failure_code))
            except psycopg.errors.InsufficientPrivilege:
                pass
    finally:
        stop.set()
        heartbeat.join()


def broker_input(dsn, login, assignment):
    from app.core.storage import get_storage_client

    row = query(dsn, "select * from extraction_lease.get_storage_input(%s,%s,%s,%s)",
                (*assignment.params, login))
    if row is None:
        raise ValueError("Missing authorized storage input")
    bucket, key, version, mime, size, digest, remaining = row
    settings = get_settings()
    if settings.is_staging and bucket != settings.neon_storage_bucket:
        raise ValueError("Storage input is outside the staging bucket")
    if remaining < 5 or not 0 < size <= MAX_UPLOAD_BYTES:
        raise ValueError("Storage input is unavailable")
    params = {"Bucket": bucket, "Key": key}
    if version:
        params["VersionId"] = version
    url = get_storage_client().generate_presigned_url(
        "get_object", Params=params, ExpiresIn=min(60, remaining - 2), HttpMethod="GET")
    suffix = {"application/pdf": ".pdf", "text/plain": ".txt", "image/png": ".png",
              "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif",
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx"}.get(mime, "")
    return {"url": url, "mime_type": mime, "byte_size": size, "sha256": digest,
            "filename": "upload" + suffix}


class ProcessorBusy(Exception):
    pass


def serve(handle, trusted_fingerprint, ready=lambda: 200):
    if not trusted_fingerprint or len(trusted_fingerprint) != 64:
        raise ValueError("A pinned SHA-256 peer certificate fingerprint is required")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    _load_tls_credentials(context)
    context.verify_mode = ssl.CERT_REQUIRED

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            """Readiness, with the same pinned peer as assignments."""
            try:
                peer = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
                status = ready() if hmac.compare_digest(peer, trusted_fingerprint) else 403
            except Exception:
                status = 503
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            try:
                peer = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
                if not hmac.compare_digest(peer, trusted_fingerprint):
                    self.send_error(403)
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_ASSIGNMENT_BYTES:
                    self.send_error(400)
                    return
                result = handle(Assignment.parse(json.loads(self.rfile.read(length))))
            except ProcessorBusy:
                self.send_error(503, "Processor busy")
                return
            except Exception:
                self.send_error(400, "Assignment rejected")
                return
            body = json.dumps(result).encode() if result is not None else b""
            self.send_response(200 if body else 204)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

    class Server(HTTPServer):
        def get_request(self):
            connection, address = super().get_request()
            connection.settimeout(10)
            try:
                return context.wrap_socket(connection, server_side=True), address
            except OSError:
                connection.close()
                raise

    with Server((os.environ.get("EXTRACTION_LISTEN_HOST", "127.0.0.1"),
                 int(os.environ["EXTRACTION_LISTEN_PORT"])), Handler) as server:
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("dispatcher", "processor", "broker", "legacy"))
    role = parser.parse_args().role
    stop = Event()
    if role == "legacy":
        from app.services.extraction_worker import run_once
        while True:
            stop.wait(0.25 if run_once() else 3)
    peer = os.environ.get("EXTRACTION_TRUSTED_PEER_SHA256")
    if role == "broker":
        dsn = os.environ["EXTRACTION_BROKER_DATABASE_URL"]
        # The pinned certificate maps to this single registered login.
        login = os.environ["EXTRACTION_TARGET_LOGIN"]
        serve(lambda assignment: broker_input(dsn, login, assignment), peer)
        return
    dsn = get_extraction_database_url(role)
    if role == "processor":
        busy = Lock()
        settings = get_settings()
        broker_url = os.environ.get("EXTRACTION_BROKER_URL")
        wakers = []
        if settings.worker_dispatch_mode == "event":
            configure_logging(debug=settings.debug)
            wakers = [wakeup.waker_for(url, settings.worker_wake_token)
                      for url in (settings.dispatcher_wake_url, settings.derivation_wake_url)]
            if not all(wakers):
                raise ValueError("Event mode requires DISPATCHER_WAKE_URL and DERIVATION_WAKE_URL")

        def ready():
            if busy.locked():
                return 409
            if broker_url:  # wakes a sleeping broker before a job depends on it
                with httpx.Client(verify=client_tls(), trust_env=False, timeout=10) as broker:
                    return 200 if broker.get(broker_url).status_code == 200 else 503
            return 200

        def handle(assignment):
            if not busy.acquire(blocking=False):
                raise ProcessorBusy()

            def run():
                try:
                    process(dsn, assignment, anyapi_key=settings.anyapi_api_key,
                            broker_url=broker_url)
                except Exception as exc:
                    LOG.warning("Scoped assignment stopped (%s)", type(exc).__name__)
                finally:
                    busy.release()
                    # Next extraction job, and the indexing job this one may have created.
                    for waker in wakers:
                        waker.wake()

            Thread(target=run, daemon=True).start()
        serve(handle, peer, ready)
        return
    settings = get_settings()
    with httpx.Client(verify=client_tls(), trust_env=False, timeout=15) as client:
        if settings.worker_dispatch_mode == "event":
            configure_logging(debug=settings.debug)
            login, processor_url = os.environ["EXTRACTION_TARGET_LOGIN"], os.environ["EXTRACTION_PROCESSOR_URL"]
            drainer = wakeup.Drainer(
                lambda: dispatch_when_ready(dsn, login, processor_url, client),
                lambda: wakeup.seconds_until_due(lambda statement: query(dsn, statement), "extraction_next_due"),
                name="dispatcher")
            wakeup.serve_wake(settings.worker_wake_host, settings.worker_wake_port,
                              settings.worker_wake_token, drainer.wake)
            drainer.run()
            return
        while True:
            try:
                worked = dispatch_once(dsn, os.environ["EXTRACTION_TARGET_LOGIN"],
                                       os.environ["EXTRACTION_PROCESSOR_URL"], client)
            except (httpx.HTTPError, psycopg.Error) as exc:
                LOG.warning("Scoped dispatch interrupted (%s)", type(exc).__name__)
                worked = False
            stop.wait(0.25 if worked else 3)


if __name__ == "__main__":
    main()
