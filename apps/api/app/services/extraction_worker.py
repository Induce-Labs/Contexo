"""Durable AnyAPI extraction worker. Provider payloads remain user-scoped in Postgres."""
from __future__ import annotations

import json
import hashlib
import re
import time
from datetime import datetime, timezone
from uuid import UUID, uuid4

import httpx
import psycopg
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.storage import asset_bucket, get_storage_client
from app.services.document_extraction import ExtractionError, extract_document, searchable_text
from app.services import provider_resources
from app.services.remote_images import fetch_remote_image
from app.services import space_events
from app.services.source_adapters import webpage_source, social_source, normalized_social_text

_RUN_URL = "https://api.getanyapi.com/v1/run/{}"
_MAX_COST_USD = "0.50"


def _worker_connect(settings, *, row_factory=None) -> psycopg.Connection:
    """Use the cross-tenant queue role with only extraction permissions."""
    database_url = settings.database_worker_url if settings.rls_enabled else settings.database_url
    if not database_url:
        raise RuntimeError("DATABASE_WORKER_URL is required when RLS_ENABLED is true")
    return psycopg.connect(database_url, row_factory=row_factory, prepare_threshold=None)


def _verify_uploaded_input(settings, *, owner_id, item_id, content_version_id, object_key: str,
                           bucket: str, mime_type: str, raw: bytes) -> bool:
    """Verify exact bytes before a local upload result can be marked verified."""
    with _worker_connect(settings, row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute("""SELECT v.provenance_status,m.finalized_at,o.storage_provider,o.bucket,o.object_key,
                            o.mime_type,o.byte_size,o.hash_algorithm,o.content_hash
                     FROM content_versions v
                     LEFT JOIN input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
                     LEFT JOIN input_objects o ON o.owner_id=m.owner_id AND o.manifest_id=m.id AND o.ordinal=0
                     WHERE v.owner_id=%s AND v.item_id=%s AND v.id=%s""",
                    (owner_id,item_id,content_version_id))
        manifest = cur.fetchone()
    if not manifest:
        return False
    if manifest["provenance_status"] != "verified":
        return False
    digest = hashlib.sha256(raw).hexdigest()
    matches = (
        manifest["finalized_at"] is not None
        and manifest["storage_provider"] == "neon_object_storage"
        and manifest["bucket"] == bucket
        and manifest["object_key"] == object_key
        and manifest["mime_type"] == mime_type
        and manifest["byte_size"] == len(raw)
        and manifest["hash_algorithm"] == "sha256"
        and manifest["content_hash"] == digest
    )
    if not matches:
        raise ExtractionError("Stored file no longer matches its verified input manifest.")
    return True


class AnyAPIRequestError(Exception):
    def __init__(self, sku: str, code: str, evidence: dict | None = None):
        self.sku = sku
        self.code = code
        self.evidence = evidence or {}


def _handle(url: str) -> str:
    match = re.search(r"instagram\.com/([\w.]+)", url, re.I)
    if not match:
        raise ValueError("unsupported_profile_url")
    return match.group(1).rstrip(".")


def _call(client: httpx.Client, key: str, sku: str, data: dict, *, timeout=None) -> dict:
    requested_at = datetime.now(timezone.utc)
    evidence = {
        "sku": sku,
        "provider": "AnyAPI",
        "request_record": {"method": "POST", "url": _RUN_URL.format(sku),
                           "params": {"max_cost_usd": _MAX_COST_USD}, "body": data},
        "request_at": requested_at,
    }
    try:
        response = client.post(_RUN_URL.format(sku), params={"max_cost_usd": _MAX_COST_USD},
                               json=data, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        evidence.update(response_record={"error": "timeout"}, response_at=datetime.now(timezone.utc))
        raise AnyAPIRequestError(sku, "provider_timeout", evidence) from exc
    except httpx.HTTPStatusError as exc:
        try:
            body = exc.response.json()
        except ValueError:
            body = exc.response.text[:4000]
        evidence.update(response_record={"http_status": exc.response.status_code, "body": body},
                        response_at=datetime.now(timezone.utc))
        raise AnyAPIRequestError(sku, f"provider_http_{exc.response.status_code}", evidence) from exc
    except httpx.HTTPError as exc:
        evidence.update(response_record={"error": type(exc).__name__}, response_at=datetime.now(timezone.utc))
        raise AnyAPIRequestError(sku, "provider_connection_failed", evidence) from exc
    try:
        body = response.json()
    except ValueError as exc:
        evidence.update(response_record={"http_status": response.status_code, "body": response.text[:12000]},
                        response_at=datetime.now(timezone.utc))
        raise AnyAPIRequestError(sku, "invalid_provider_response", evidence) from exc
    evidence.update(response_record={"http_status": response.status_code, "body": body},
                    response_at=datetime.now(timezone.utc),
                    attestation=body.get("attestation") if isinstance(body, dict) else None)
    return {**evidence, "provider": body.get("provider", "AnyAPI"),
            "cost": body.get("costUsd"), "output": body.get("output", {}), "succeeded": True}


def _run(calls: list[dict], client: httpx.Client, key: str, sku: str, data: dict) -> dict:
    try:
        call = _call(client, key, sku, data)
    except AnyAPIRequestError as exc:
        calls.append(exc.evidence | {"succeeded": False, "error": exc.code})
        raise
    calls.append(call)
    return call


def _extract(kind: str, url: str, key: str, calls: list[dict] | None = None, progress=None) -> tuple[dict, list[dict]]:
    calls = calls if calls is not None else []
    progress = progress or (lambda **kwargs: None)
    with httpx.Client(timeout=httpx.Timeout(90, connect=10)) as client:
        if kind == "webpage":
            call = _run(calls, client, key, "web.scrape", {"url": url, "formats": ["markdown","html"],
                "onlyMainContent": True,"blockAds":True,"excludeTags":["nav","footer","aside"],
                "requireFields":["statusCode","contentType"]})
            output = call["output"]
            if not isinstance(output,dict):
                raise AnyAPIRequestError("web.scrape","invalid_provider_response")
            page = output.get("data") if isinstance(output.get("data"),dict) else output
            status = page.get("statusCode")
            if isinstance(status,int) and status >= 400:
                raise AnyAPIRequestError("web.scrape",f"source_http_{status}")
            content_type = page.get("contentType")
            if isinstance(content_type,str) and not content_type.lower().startswith(("text/html","application/xhtml+xml","text/plain")):
                raise AnyAPIRequestError("web.scrape","unsupported_source_content_type")
            if output.get("found") is False or not isinstance(page.get("markdown"),str) or not page["markdown"].strip():
                raise AnyAPIRequestError("web.scrape","source_content_unavailable")
            source = webpage_source(output,url)
            # HTML is used only for source metadata; keep the clean Markdown.
            page.pop("html",None)
            page.pop("rawHtml",None)
            return {**output,"source":source}, calls
        if kind == "social_post":
            host = (httpx.URL(url).host or "").lower().removeprefix("www.")
            sku = "linkedin.post" if host.endswith("linkedin.com") else "twitter.tweet" if host in {"x.com", "twitter.com"} else "instagram.post"
            call = _run(calls, client, key, sku, {"url": url})
            result = call["output"]
            if not isinstance(result,dict) or result.get("found") is False:
                raise AnyAPIRequestError(sku,"source_content_unavailable")
            post = result.get("data") if isinstance(result, dict) else None
            if isinstance(post, dict) and (post.get("productType") in {"clips", "reel"} or "reel" in url.lower()):
                try:
                    transcript = _call(client, key, "instagram.reel_transcript", {"url": url}, timeout=httpx.Timeout(35, connect=8))
                    calls.append(transcript)
                    result["transcript"] = transcript["output"]
                except AnyAPIRequestError as exc:
                    calls.append(exc.evidence | {"succeeded": False, "error": exc.code})
                    result["transcript_error"] = exc.code
            if isinstance(result,dict):
                result["normalized_social"] = social_source(result,url,False)
                if result.get("transcript_error"):
                    result["extraction"] = {"status":"partially_completed","error":"transcript_unavailable"}
            return result, calls
        host = (httpx.URL(url).host or "").lower().removeprefix("www.")
        if host.endswith("linkedin.com"):
            progress(stage="fetching_profile")
            profile = _run(calls, client, key, "linkedin.profile", {"url": url})
            progress(stage="extracting_posts")
            posts_call = _run(calls, client, key, "linkedin.profile_posts_full", {"url": url, "limit": 20})
        elif host in {"x.com", "twitter.com"}:
            handle = url.rstrip("/").split("/")[-1].removeprefix("@")
            progress(stage="fetching_profile")
            profile = _run(calls, client, key, "twitter.profile", {"handle": handle})
            progress(stage="extracting_posts")
            posts_call = _run(calls, client, key, "twitter.user_posts", {"handle": handle})
            posts_call = _page_social_posts(calls,client,key,"twitter.user_posts",handle,posts_call)
        else:
            handle = _handle(url)
            progress(stage="fetching_profile")
            profile = _run(calls, client, key, "instagram.profile", {"handle": handle})
            progress(stage="extracting_posts")
            posts_call = _run(calls, client, key, "instagram.user_posts", {"handle": handle})
            posts_call = _page_social_posts(calls,client,key,"instagram.user_posts",handle,posts_call)
        output = {"profile": profile["output"], "posts": posts_call["output"]}
        if output["profile"].get("found") is False:
            raise AnyAPIRequestError(profile["sku"],"source_content_unavailable")
        rows = posts_call["output"].get("data", [])
        if isinstance(rows, dict):
            # AnyAPI uses platform-specific normalized collection names.
            rows = rows.get("posts", rows.get("tweets", rows.get("items", [])))
        if not isinstance(rows, list):
            rows = []
        rows = [row for row in rows if isinstance(row,dict)][:20]
        progress(stage="processing_reels", posts_total=len(rows), posts_completed=len(rows))
        output["posts"] = {**posts_call["output"], "data": rows}
        reels = [p for p in rows if p.get("productType") in {"clips", "reel"} or "/reel/" in (p.get("url") or "")][:5] if host=="instagram.com" or host.endswith(".instagram.com") else []
        progress(reels_total=len(reels), reels_completed=0)
        reels_done = 0
        for post in reels:
            post_url = post.get("url") or post.get("postUrl") or post.get("link")
            if post_url:
                try:
                    transcript = _call(client, key, "instagram.reel_transcript", {"url": post_url}, timeout=httpx.Timeout(35, connect=8))
                    calls.append(transcript)
                    post["transcript"] = transcript["output"]
                    reels_done += 1
                except AnyAPIRequestError as exc:
                    calls.append(exc.evidence | {"succeeded": False, "error": exc.code})
                    post["transcript_error"] = exc.code
                progress(reels_completed=reels_done)
        progress(stage="completed")
        output["normalized_social"] = social_source(output,url,True)
        profile_data = profile["output"].get("data") or {}
        expected_posts = next((profile_data[k] for k in ("tweets","postsCount","posts","mediaCount")
                               if isinstance(profile_data,dict) and isinstance(profile_data.get(k),int)),0)
        if posts_call["output"].get("found") is False or (expected_posts>0 and not rows):
            output["extraction"] = {"status":"partially_completed","error":"profile_posts_unavailable"}
        elif any(not call.get("succeeded",True) for call in calls):
            output["extraction"] = {"status":"partially_completed","error":"transcript_unavailable"}
        return output, calls


def _page_social_posts(calls,client,key,sku,handle,first_call):
    first_data = first_call["output"].get("data") or {}
    if not isinstance(first_data,dict):
        return first_call
    posts = list(first_data.get("posts") or first_data.get("tweets") or first_data.get("items") or [])
    cursor = first_data.get("nextCursor")
    seen = set()
    for _ in range(4):
        if len(posts)>=20 or not cursor or cursor in seen:
            break
        seen.add(cursor)
        page = _run(calls,client,key,sku,{"handle":handle,"cursor":cursor})
        data = page["output"].get("data") or {}
        if not isinstance(data,dict):
            break
        posts.extend(data.get("posts") or data.get("tweets") or data.get("items") or [])
        cursor = data.get("nextCursor")
    return {**first_call,"output":{**first_call["output"],"data":{**first_data,"posts":posts[:20],"nextCursor":cursor}}}


def _set_progress(settings, extraction_id, job_id, lease_token, **values):
    assignments = [f"{key}=%s" for key in values]
    params = list(values.values()) + [extraction_id, job_id, lease_token]
    affected_space_ids: list[str] = []
    with _worker_connect(settings) as conn, conn.cursor() as cur:
        if assignments:
            cur.execute(f"""UPDATE extraction_identities SET {','.join(assignments)},updated_at=now()
                           WHERE id=%s AND EXISTS (SELECT 1 FROM extraction_jobs j
                             JOIN item_extraction_heads h ON h.owner_id=j.owner_id AND h.item_id=j.item_id
                               AND h.desired_binding_id=j.input_binding_id
                             WHERE j.id=%s AND j.lease_token=%s AND j.status='running')""", params)
            cur.execute(f"""UPDATE space_item_extraction_states SET {','.join(assignments)},updated_at=now()
                           WHERE extraction_id=%s AND EXISTS (SELECT 1 FROM extraction_jobs j
                             JOIN item_extraction_heads h ON h.owner_id=j.owner_id AND h.item_id=j.item_id
                               AND h.desired_binding_id=j.input_binding_id
                             WHERE j.id=%s AND j.lease_token=%s AND j.status='running')
                           RETURNING space_id""", params)
            affected_space_ids = [str(row[0]) for row in cur.fetchall()]
    space_events.publish_many(affected_space_ids)


def run_once() -> bool:
    settings = get_settings()
    if not settings.database_url:
        return False
    affected_space_ids: list[str] = []
    with _worker_connect(settings) as conn:
        with conn.cursor() as cur:
            cur.execute("""WITH candidate AS (
                SELECT j.id,j.extraction_id,COALESCE(cv.source_url,e.source_url) AS source_url,e.extraction_type,e.source_key,e.user_id,
                       e.owner_id,j.input_binding_id,j.item_id,j.content_version_id
                FROM extraction_jobs j JOIN extraction_identities e ON e.id=j.extraction_id
                JOIN content_versions cv ON cv.owner_id=j.owner_id AND cv.item_id=j.item_id
                     AND cv.id=j.content_version_id
                WHERE coalesce(to_jsonb(j)->>'processing_mode','legacy')='legacy' AND
                  ((j.status='pending' AND j.available_at<=now())
                   OR (j.status='running' AND j.lease_expires_at<now()))
                ORDER BY j.created_at FOR UPDATE OF j SKIP LOCKED LIMIT 1)
                SELECT id,extraction_id,source_url,extraction_type,source_key,user_id,owner_id,
                       input_binding_id,item_id,content_version_id FROM candidate""")
            job = cur.fetchone()
            if not job:
                conn.commit()
                return False
            (job_id, extraction_id, url, kind, source_key, user_id, owner_id,
             input_binding_id, item_id, content_version_id) = job
            lease = uuid4()
            started = time.monotonic()
            cur.execute("""UPDATE extraction_job_attempts SET status='abandoned',lease_token=NULL,
                           lease_expires_at=NULL,finished_at=now(),error_code='lease_expired'
                           WHERE job_id=%s AND status='running' AND lease_expires_at<now()""", (job_id,))
            cur.execute("""UPDATE extraction_jobs SET status='running',attempts=attempts+1,
                           lease_token=%s,lease_expires_at=now()+interval '10 minutes'
                           WHERE id=%s RETURNING attempts""", (lease, job_id))
            attempt_no = cur.fetchone()[0]
            cur.execute("""INSERT INTO extraction_job_attempts
                           (owner_id,extraction_id,job_id,attempt_no,status,lease_token,lease_expires_at)
                           VALUES(%s,%s,%s,%s,'running',%s,now()+interval '10 minutes') RETURNING id""",
                        (owner_id, extraction_id, job_id, attempt_no, lease))
            attempt_id = cur.fetchone()[0]
            start_stage = 'downloading_file' if kind in {'document','image'} else 'fetching_profile'
            cur.execute("UPDATE extraction_identities SET status='running',stage=%s,posts_total=0,posts_completed=0,reels_total=0,reels_completed=0,pages_total=0,pages_completed=0,updated_at=now() WHERE id=%s", (start_stage,extraction_id))
            cur.execute("UPDATE space_item_extraction_states SET status='running',stage=%s,posts_total=0,posts_completed=0,reels_total=0,reels_completed=0,pages_total=0,pages_completed=0,updated_at=now() WHERE extraction_id=%s RETURNING space_id", (start_stage,extraction_id))
            affected_space_ids = [str(row[0]) for row in cur.fetchall()]
            conn.commit()
    space_events.publish_many(affected_space_ids)
    calls: list[dict] = []
    retryable = True
    verified_input = False
    try:
        if kind == "text":
            with _worker_connect(settings) as conn:
                snapshot = conn.execute("""SELECT capture_metadata FROM content_versions
                    WHERE owner_id=%s AND item_id=%s AND id=%s AND content_type='text'""",
                    (owner_id,item_id,content_version_id)).fetchone()
            result = saved_text_result(snapshot[0] if snapshot else {})
            document_text = result["text"]
            success,error = True,None
        elif kind in {"document", "image"}:
            progress = lambda **v: _set_progress(settings, extraction_id, job_id, lease, **v)
            if kind == "image":
                progress(stage="downloading_file")
                item_id = UUID(str(item_id))
                with _worker_connect(settings, row_factory=dict_row) as conn, conn.cursor() as cur:
                    cur.execute("""SELECT i.title,i.metadata,a.storage_key,a.mime_type,a.metadata AS asset_metadata
                                   FROM saved_items i
                                   LEFT JOIN LATERAL (SELECT storage_key,mime_type,metadata FROM uploaded_assets
                                                      WHERE item_id=i.id AND user_id=i.user_id AND content_version_id=%s
                                                      ORDER BY created_at DESC LIMIT 1) a ON true
                                   WHERE i.id=%s AND i.user_id=%s""", (content_version_id,item_id,user_id))
                    image_item = cur.fetchone()
                if not image_item:
                    raise ExtractionError("The saved image item could not be found.")
                if image_item.get("storage_key"):
                    bucket = asset_bucket(image_item.get("asset_metadata"))
                    stored = get_storage_client().get_object(Bucket=bucket, Key=image_item["storage_key"])
                    raw = stored["Body"].read()
                    filename = (image_item.get("asset_metadata") or {}).get("original_filename") or image_item["title"] or "saved-image.png"
                    mime = image_item.get("mime_type") or "application/octet-stream"
                    verified_input = _verify_uploaded_input(settings,owner_id=owner_id,item_id=item_id,
                        content_version_id=content_version_id,object_key=image_item["storage_key"],
                        bucket=bucket,mime_type=mime,raw=raw)
                elif (image_item.get("metadata") or {}).get("provider") == "google_drive":
                    with _worker_connect(settings, row_factory=dict_row) as conn:
                        raw, mime, filename = provider_resources.google_drive_image_content(conn, item_id=item_id, user_id=user_id)
                        conn.commit()
                else:
                    raw, mime, filename = fetch_remote_image(url)
            else:
                with _worker_connect(settings) as conn, conn.cursor() as cur:
                    item_id = UUID(str(item_id))
                    cur.execute("""SELECT a.storage_key,a.mime_type,a.metadata,i.title
                               FROM uploaded_assets a JOIN saved_items i ON i.id=a.item_id AND i.user_id=a.user_id
                               WHERE a.item_id=%s AND a.user_id=%s AND a.content_version_id=%s
                               ORDER BY a.created_at DESC LIMIT 1""", (item_id,user_id,content_version_id))
                    asset = cur.fetchone()
                if not asset:
                    raise ExtractionError("The uploaded source file could not be found.")
                progress(stage="downloading_file")
                stored = get_storage_client().get_object(Bucket=asset_bucket(asset[2]), Key=asset[0])
                raw = stored["Body"].read()
                filename = (asset[2] or {}).get("original_filename") or asset[3] or "uploaded-file"
                mime = asset[1] or "application/octet-stream"
                verified_input = _verify_uploaded_input(settings,owner_id=owner_id,item_id=item_id,
                    content_version_id=content_version_id,object_key=asset[0],
                    bucket=asset_bucket(asset[2]),mime_type=mime,raw=raw)
            result = extract_document(raw, filename=filename, mime_type=mime, progress=progress)
            result["document"]["metadata"]["input_reference"] = {
                "content_version_id":str(content_version_id),"sha256":hashlib.sha256(raw).hexdigest(),
                "byte_size":len(raw),
            }
            document_text = searchable_text(result)
            success, error = True, None
        else:
            result, calls = _extract(kind, url, settings.anyapi_api_key, calls, lambda **v: _set_progress(settings, extraction_id, job_id, lease, **v))
            document_text = _text(result)
            success, error = True, None
    except AnyAPIRequestError as exc:
        result, success, error, failed_sku = None, False, exc.code, exc.sku
        document_text = None
        retryable = exc.code not in {"source_content_unavailable","unsupported_source_content_type","source_http_400","source_http_403","source_http_404","source_http_410","provider_http_400","provider_http_404","provider_http_422"}
    except AppError as exc:
        result, success, error, failed_sku, document_text = None, False, exc.message[:1000], "image.provider", None
        retryable = exc.status_code >= 500 or exc.status_code == 429
    except (ExtractionError, OSError) as exc:
        result, success, error, failed_sku, document_text = None, False, str(exc)[:1000], "document.local", None
        retryable = not isinstance(exc, ExtractionError)
    except (ValueError, KeyError, TypeError):
        result, success, error, failed_sku = None, False, "invalid_provider_response", _sku(kind)
        document_text = None
    except Exception as exc:
        result, success, error, failed_sku, document_text = None, False, f"extraction_failed:{type(exc).__name__}", _sku(kind), None
    affected_space_ids = []
    with _worker_connect(settings) as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT status,lease_token,lease_expires_at>clock_timestamp()
                           FROM extraction_jobs WHERE id=%s FOR UPDATE""", (job_id,))
            active_job = cur.fetchone()
            if not active_job:
                # The item was deleted meanwhile. Nothing is stored, but the provider calls were made.
                for call in calls:
                    cur.execute("""INSERT INTO anyapi_requests(owner_id,extraction_id,sku,provider,cost_usd,succeeded)
                                   VALUES(%s,(SELECT id FROM extraction_identities WHERE id=%s),%s,%s,%s,%s)""",
                                (owner_id, extraction_id, call["sku"], call["provider"], call.get("cost"),
                                 call.get("succeeded", True)))
                return True
            if active_job[0] != "running" or active_job[1] != lease or not active_job[2]:
                return True
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
            evidence_ids: list[UUID] = []
            for call in calls:
                cur.execute("INSERT INTO anyapi_requests(extraction_id,sku,provider,cost_usd,succeeded) VALUES(%s,%s,%s,%s,%s)", (extraction_id, call["sku"], call["provider"], call.get("cost"), call.get("succeeded", True)))
                cur.execute("""INSERT INTO provider_execution_evidence
                               (owner_id,extraction_id,job_id,attempt_id,provider,request_record,
                                response_record,request_at,response_at,attestation,redaction_info)
                               VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s::jsonb,'{}'::jsonb)
                               RETURNING id""",
                            (owner_id,extraction_id,job_id,attempt_id,call.get("provider","AnyAPI"),
                             json.dumps(call.get("request_record",{})),
                             json.dumps(call.get("response_record",{})),call.get("request_at") or datetime.now(timezone.utc),
                             call.get("response_at"),json.dumps(call.get("attestation")) if call.get("attestation") is not None else None))
                evidence_ids.append(cur.fetchone()[0])
            if success:
                partial_error = result.get("extraction", {}).get("error")
                final_status = "partially_completed" if partial_error or any(not call.get("succeeded", True) for call in calls) else "completed"
                pages_processed = result.get("extraction", {}).get("pages_processed", 0) if kind in {"document", "image"} else 0
                provenance_status = "provider_unverified" if evidence_ids else "verified" if verified_input else "legacy_unverified"
                cur.execute("""INSERT INTO extraction_results
                               (owner_id,extraction_id,input_binding_id,item_id,content_version_id,job_id,attempt_id,
                                provenance_status,provider_evidence_id,outcome,data,extracted_text,filename,mime_type,
                                provider_metadata,legacy_metadata)
                               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s::jsonb,'{}'::jsonb)
                               RETURNING id""",
                            (owner_id,extraction_id,input_binding_id,item_id,content_version_id,job_id,attempt_id,
                             provenance_status,evidence_ids[0] if evidence_ids else None,
                             "partial" if final_status == "partially_completed" else "completed",
                             json.dumps(result),document_text,
                             result.get("document",{}).get("filename") if isinstance(result,dict) else None,
                             result.get("document",{}).get("mime_type") if isinstance(result,dict) else None,
                             json.dumps({"provider":"AnyAPI" if evidence_ids else "local",
                                         "requests":[{"sku":c.get("sku"),"cost_usd":c.get("cost")} for c in calls]})))
                result_id = cur.fetchone()[0]
                cur.execute("""UPDATE extraction_identities e SET current_result_id=%s,
                               provenance_status=%s,refreshed_at=now(),updated_at=now()
                               WHERE e.id=%s AND NOT EXISTS(
                                 SELECT 1 FROM extraction_results previous
                                 JOIN content_versions previous_version ON previous_version.owner_id=previous.owner_id
                                   AND previous_version.item_id=previous.item_id AND previous_version.id=previous.content_version_id
                                 JOIN content_versions this_version ON this_version.owner_id=%s AND this_version.item_id=%s AND this_version.id=%s
                                 WHERE previous.id=e.current_result_id AND previous_version.version_no>this_version.version_no
                                   -- A deleted item's result never outranks one for an item that still exists.
                                   AND EXISTS(SELECT 1 FROM saved_items alive WHERE alive.id=previous.item_id))""",
                            (result_id,provenance_status,extraction_id,owner_id,item_id,content_version_id))
                cur.execute("""INSERT INTO item_extraction_heads
                               (owner_id,item_id,extraction_type,recipe_family,desired_binding_id,
                                successful_extraction_id,successful_binding_id,successful_result_id,updated_at)
                               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now())
                               ON CONFLICT(owner_id,item_id,extraction_type,recipe_family)
                               DO UPDATE SET successful_extraction_id=EXCLUDED.successful_extraction_id,
                                 successful_binding_id=EXCLUDED.successful_binding_id,
                                 successful_result_id=EXCLUDED.successful_result_id,updated_at=now()
                               WHERE item_extraction_heads.successful_result_id IS NULL
                                  OR NOT EXISTS(
                                    SELECT 1 FROM extraction_input_bindings prior_binding
                                    JOIN content_versions prior_version ON prior_version.owner_id=prior_binding.owner_id
                                      AND prior_version.item_id=prior_binding.item_id AND prior_version.id=prior_binding.content_version_id
                                    JOIN extraction_input_bindings this_binding ON this_binding.owner_id=%s AND this_binding.id=%s
                                    JOIN content_versions this_version ON this_version.owner_id=this_binding.owner_id
                                      AND this_version.item_id=this_binding.item_id AND this_version.id=this_binding.content_version_id
                                    WHERE prior_binding.id=item_extraction_heads.successful_binding_id
                                      AND prior_version.version_no>this_version.version_no)""",
                            (owner_id,item_id,kind,kind,input_binding_id,extraction_id,input_binding_id,result_id,
                             owner_id,input_binding_id))
                cur.execute("""UPDATE extraction_identities SET status=%s,last_error=%s,stage='completed',
                               pages_total=%s,pages_completed=%s,duration_ms=%s,updated_at=now()
                               WHERE id=%s AND EXISTS(SELECT 1 FROM item_extraction_heads h
                                 WHERE h.owner_id=%s AND h.item_id=%s AND h.extraction_type=%s
                                   AND h.recipe_family=%s AND h.desired_binding_id=%s)""",
                            (final_status,partial_error,pages_processed,pages_processed,duration_ms,extraction_id,
                             owner_id,item_id,kind,kind,input_binding_id))
                cur.execute("""UPDATE space_item_extraction_states SET status=%s,last_error=%s,stage='completed',
                               pages_total=%s,pages_completed=%s,duration_ms=%s,extracted_at=now(),updated_at=now()
                               WHERE extraction_id=%s AND owner_id=%s AND item_id=%s AND EXISTS(
                                 SELECT 1 FROM item_extraction_heads h WHERE h.owner_id=%s AND h.item_id=%s
                                   AND h.extraction_type=%s AND h.recipe_family=%s AND h.desired_binding_id=%s)
                               RETURNING space_id""",
                            (final_status,partial_error,pages_processed,pages_processed,duration_ms,extraction_id,
                             owner_id,item_id,owner_id,item_id,kind,kind,input_binding_id))
                affected_space_ids = [str(row[0]) for row in cur.fetchall()]
                # Identical files share one extraction and one job. The other copies are waiting on this result too.
                if provenance_status == "verified":
                    cur.execute("""UPDATE item_extraction_heads h SET successful_extraction_id=%s,
                                   successful_binding_id=h.desired_binding_id,successful_result_id=%s,updated_at=now()
                                   FROM extraction_input_bindings b, extraction_identities e
                                   WHERE b.owner_id=h.owner_id AND b.id=h.desired_binding_id AND b.extraction_id=%s
                                     AND e.owner_id=b.owner_id AND e.id=b.extraction_id AND e.reuse_eligible
                                     AND h.owner_id=%s AND h.item_id<>%s""",
                                (extraction_id,result_id,extraction_id,owner_id,item_id))
                    cur.execute("""UPDATE space_item_extraction_states s SET status=%s,last_error=%s,stage='completed',
                                   pages_total=%s,pages_completed=%s,duration_ms=%s,extracted_at=now(),updated_at=now()
                                   WHERE s.extraction_id=%s AND s.owner_id=%s AND s.item_id<>%s
                                     AND s.status IN ('pending','running') AND s.selection_mode='follow_latest'
                                     AND EXISTS(SELECT 1 FROM extraction_identities e WHERE e.owner_id=s.owner_id
                                       AND e.id=s.extraction_id AND e.reuse_eligible)
                                   RETURNING space_id""",
                                (final_status,partial_error,pages_processed,pages_processed,duration_ms,
                                 extraction_id,owner_id,item_id))
                    affected_space_ids += [str(row[0]) for row in cur.fetchall()]
                cur.execute("UPDATE extraction_jobs SET status='completed',lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=%s AND lease_token=%s", (job_id, lease))
                cur.execute("""UPDATE extraction_job_attempts SET status=%s,lease_token=NULL,lease_expires_at=NULL,
                               finished_at=now(),error_code=%s,error_detail=%s WHERE id=%s AND lease_token=%s""",
                            ("partial" if final_status == "partially_completed" else "completed",partial_error,partial_error,attempt_id,lease))
            else:
                if not calls:
                    cur.execute("INSERT INTO anyapi_requests(extraction_id,sku,provider,succeeded) VALUES(%s,%s,'AnyAPI',false)", (extraction_id, failed_sku))
                cur.execute("""UPDATE extraction_identities SET status='failed',last_error=%s,duration_ms=%s,updated_at=now()
                               WHERE id=%s AND EXISTS(SELECT 1 FROM item_extraction_heads h
                                 WHERE h.owner_id=%s AND h.item_id=%s AND h.desired_binding_id=%s)""",
                            (error,duration_ms,extraction_id,owner_id,item_id,input_binding_id))
                cur.execute("""UPDATE space_item_extraction_states SET status='failed',last_error=%s,duration_ms=%s,updated_at=now()
                               WHERE extraction_id=%s AND owner_id=%s AND item_id=%s AND EXISTS(
                                 SELECT 1 FROM item_extraction_heads h WHERE h.owner_id=%s AND h.item_id=%s
                                   AND h.desired_binding_id=%s)
                               RETURNING space_id""",
                            (error,duration_ms,extraction_id,owner_id,item_id,owner_id,item_id,input_binding_id))
                affected_space_ids = [str(row[0]) for row in cur.fetchall()]
                cur.execute("""UPDATE space_item_extraction_states s SET status='failed',last_error=%s,duration_ms=%s,updated_at=now()
                               WHERE s.extraction_id=%s AND s.owner_id=%s AND s.item_id<>%s
                                 AND s.status IN ('pending','running') AND s.selection_mode='follow_latest'
                               RETURNING space_id""",
                            (error,duration_ms,extraction_id,owner_id,item_id))
                affected_space_ids += [str(row[0]) for row in cur.fetchall()]
                cur.execute("UPDATE extraction_jobs SET status=CASE WHEN attempts>=5 OR %s=false THEN 'dead' ELSE 'pending' END,available_at=now()+make_interval(secs=>least(3600,power(2,attempts)::int*30)),lease_token=NULL,lease_expires_at=NULL,last_error=%s,updated_at=now() WHERE id=%s AND lease_token=%s", (retryable,error,job_id,lease))
                cur.execute("""UPDATE extraction_job_attempts SET status='failed',lease_token=NULL,lease_expires_at=NULL,
                               finished_at=now(),error_code=%s,error_detail=%s WHERE id=%s AND lease_token=%s""",
                            (error[:120],error[:2000],attempt_id,lease))
    space_events.publish_many(affected_space_ids)
    return True


def _sku(kind: str) -> str:
    return {"webpage": "web.scrape", "social_profile": "instagram.profile", "social_post": "instagram.post"}.get(kind, "unknown")


def _text(value):
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("content"), list):
        return searchable_text(value)
    if isinstance(value.get("normalized_social"),dict):
        return normalized_social_text(value["normalized_social"])
    candidates = [value.get("markdown"), value.get("caption"), value.get("text"), value.get("transcript")]
    if not any(isinstance(x,str) and x for x in candidates) and isinstance(value.get("data"),dict):
        return _text(value["data"])
    return "\n\n".join(x for x in candidates if isinstance(x, str) and x)


def saved_text_result(snapshot: dict) -> dict:
    text = snapshot.get("text")
    if not isinstance(text,str) or not text.strip():
        raise ValueError("saved_text_missing")
    return {"text":text,"source":{"title":snapshot.get("title"),"url":snapshot.get("source_url"),
            "domain":snapshot.get("source_domain"),"section":snapshot.get("source_section"),
            "context":snapshot.get("context") or {}},
            "extraction":{"method":"captured_text","status":"completed"}}
