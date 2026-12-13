"""Durable AnyAPI extraction worker. Provider payloads remain user-scoped in Postgres."""
from __future__ import annotations

import json
import re
import time
from uuid import UUID, uuid4

import httpx
import psycopg
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.storage import asset_bucket, get_storage_client
from app.services.document_extraction import ExtractionError, extract_document
from app.services import provider_resources
from app.services.remote_images import fetch_remote_image

_RUN_URL = "https://api.getanyapi.com/v1/run/{}"
_MAX_COST_USD = "0.50"


class AnyAPIRequestError(Exception):
    def __init__(self, sku: str, code: str):
        self.sku = sku
        self.code = code


def _handle(url: str) -> str:
    match = re.search(r"instagram\.com/([\w.]+)", url, re.I)
    if not match:
        raise ValueError("unsupported_profile_url")
    return match.group(1).rstrip(".")


def _call(client: httpx.Client, key: str, sku: str, data: dict, *, timeout=None) -> dict:
    try:
        response = client.post(_RUN_URL.format(sku), params={"max_cost_usd": _MAX_COST_USD},
                               json=data, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise AnyAPIRequestError(sku, "provider_timeout") from exc
    except httpx.HTTPStatusError as exc:
        raise AnyAPIRequestError(sku, f"provider_http_{exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise AnyAPIRequestError(sku, "provider_connection_failed") from exc
    body = response.json()
    return {"sku": sku, "provider": body.get("provider", "AnyAPI"),
            "cost": body.get("costUsd"), "output": body.get("output", {})}


def _run(calls: list[dict], client: httpx.Client, key: str, sku: str, data: dict) -> dict:
    call = _call(client, key, sku, data)
    calls.append(call)
    return call


def _extract(kind: str, url: str, key: str, calls: list[dict] | None = None, progress=None) -> tuple[dict, list[dict]]:
    calls = calls if calls is not None else []
    progress = progress or (lambda **kwargs: None)
    with httpx.Client(timeout=httpx.Timeout(90, connect=10)) as client:
        if kind == "webpage":
            call = _run(calls, client, key, "web.scrape", {"url": url, "formats": ["markdown"], "onlyMainContent": True})
            return call["output"], calls
        if kind == "social_post":
            host = (httpx.URL(url).host or "").lower().removeprefix("www.")
            sku = "linkedin.post" if host.endswith("linkedin.com") else "twitter.tweet" if host in {"x.com", "twitter.com"} else "instagram.post"
            call = _run(calls, client, key, sku, {"url": url})
            result = call["output"]
            post = result.get("data") if isinstance(result, dict) else None
            if isinstance(post, dict) and (post.get("productType") in {"clips", "reel"} or "reel" in url.lower()):
                try:
                    transcript = _call(client, key, "instagram.reel_transcript", {"url": url}, timeout=httpx.Timeout(35, connect=8))
                    calls.append(transcript)
                    result["transcript"] = transcript["output"]
                except AnyAPIRequestError as exc:
                    calls.append({"sku": exc.sku, "provider": "AnyAPI", "cost": None, "succeeded": False, "error": exc.code})
                    result["transcript_error"] = exc.code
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
        else:
            handle = _handle(url)
            progress(stage="fetching_profile")
            profile = _run(calls, client, key, "instagram.profile", {"handle": handle})
            progress(stage="extracting_posts")
            posts_call = _run(calls, client, key, "instagram.user_posts", {"handle": handle})
            first_data = posts_call["output"].get("data") or {}
            instagram_posts = list(first_data.get("posts", [])) if isinstance(first_data, dict) else []
            cursor = first_data.get("nextCursor") if isinstance(first_data, dict) else None
            while len(instagram_posts) < 20 and cursor:
                page = _run(calls, client, key, "instagram.user_posts", {"handle": handle, "cursor": cursor})
                page_data = page["output"].get("data") or {}
                if not isinstance(page_data, dict):
                    break
                instagram_posts.extend(page_data.get("posts", []))
                next_cursor = page_data.get("nextCursor")
                if not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor
            posts_call["output"] = {**posts_call["output"], "data": {**(first_data if isinstance(first_data, dict) else {}), "posts": instagram_posts[:20], "nextCursor": cursor}}
        output = {"profile": profile["output"], "posts": posts_call["output"]}
        rows = posts_call["output"].get("data", [])
        if isinstance(rows, dict):
            # AnyAPI uses platform-specific normalized collection names.
            rows = rows.get("posts", rows.get("tweets", rows.get("items", [])))
        if not isinstance(rows, list):
            rows = []
        rows = rows[:20]
        progress(stage="processing_reels", posts_total=len(rows), posts_completed=len(rows))
        output["posts"] = {**posts_call["output"], "data": rows}
        reels = [p for p in rows if p.get("productType") in {"clips", "reel"} or "/reel/" in p.get("url", "")][:5]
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
                    calls.append({"sku": exc.sku, "provider": "AnyAPI", "cost": None, "succeeded": False, "error": exc.code})
                    post["transcript_error"] = exc.code
                progress(reels_completed=reels_done)
        progress(stage="completed")
        return output, calls


def _set_progress(settings, extraction_id, **values):
    assignments = [f"{key}=%s" for key in values]
    params = list(values.values()) + [extraction_id]
    with psycopg.connect(settings.database_url) as conn, conn.cursor() as cur:
        if assignments:
            cur.execute(f"UPDATE item_extractions SET {','.join(assignments)},updated_at=now() WHERE id=%s", params)
            cur.execute(f"UPDATE space_item_extractions SET {','.join(assignments)},updated_at=now() WHERE extraction_id=%s", params)


def run_once() -> bool:
    settings = get_settings()
    if not settings.database_url:
        return False
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""WITH candidate AS (
                SELECT j.id,j.extraction_id,e.source_url,e.extraction_type,e.source_key,e.user_id
                FROM item_extraction_jobs j JOIN item_extractions e ON e.id=j.extraction_id
                WHERE (j.status='pending' AND j.available_at<=now())
                   OR (j.status='running' AND j.lease_expires_at<now())
                ORDER BY j.created_at FOR UPDATE OF j SKIP LOCKED LIMIT 1)
                SELECT * FROM candidate""")
            job = cur.fetchone()
            if not job:
                conn.commit()
                return False
            job_id, extraction_id, url, kind, source_key, user_id = job
            lease = uuid4()
            started = time.monotonic()
            cur.execute("UPDATE item_extraction_jobs SET status='running',attempts=attempts+1,lease_token=%s,lease_expires_at=now()+interval '10 minutes' WHERE id=%s", (lease, job_id))
            start_stage = 'downloading_file' if kind in {'document','image'} else 'fetching_profile'
            cur.execute("UPDATE item_extractions SET status='running',stage=%s,posts_total=0,posts_completed=0,reels_total=0,reels_completed=0,pages_total=0,pages_completed=0,updated_at=now() WHERE id=%s", (start_stage,extraction_id))
            cur.execute("UPDATE space_item_extractions SET status='running',stage=%s,posts_total=0,posts_completed=0,reels_total=0,reels_completed=0,pages_total=0,pages_completed=0,updated_at=now() WHERE extraction_id=%s", (start_stage,extraction_id))
            conn.commit()
    calls: list[dict] = []
    retryable = True
    try:
        if kind in {"document", "image"}:
            progress = lambda **v: _set_progress(settings, extraction_id, **v)
            if kind == "image":
                progress(stage="downloading_file")
                item_id = UUID(source_key.removeprefix("image:"))
                with psycopg.connect(settings.database_url, row_factory=dict_row) as conn, conn.cursor() as cur:
                    cur.execute("""SELECT i.title,i.metadata,a.storage_key,a.mime_type,a.metadata AS asset_metadata
                                   FROM saved_items i
                                   LEFT JOIN LATERAL (SELECT storage_key,mime_type,metadata FROM uploaded_assets
                                                      WHERE item_id=i.id AND user_id=i.user_id ORDER BY created_at DESC LIMIT 1) a ON true
                                   WHERE i.id=%s AND i.user_id=%s""", (item_id,user_id))
                    image_item = cur.fetchone()
                if not image_item:
                    raise ExtractionError("The saved image item could not be found.")
                if image_item.get("storage_key"):
                    stored = get_storage_client().get_object(Bucket=asset_bucket(image_item.get("asset_metadata")), Key=image_item["storage_key"])
                    raw = stored["Body"].read()
                    filename = (image_item.get("asset_metadata") or {}).get("original_filename") or image_item["title"] or "saved-image.png"
                    mime = image_item.get("mime_type") or "application/octet-stream"
                elif (image_item.get("metadata") or {}).get("provider") == "google_drive":
                    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
                        raw, mime, filename = provider_resources.google_drive_image_content(conn, item_id=item_id, user_id=user_id)
                        conn.commit()
                else:
                    raw, mime, filename = fetch_remote_image(url)
            else:
                with psycopg.connect(settings.database_url) as conn, conn.cursor() as cur:
                    item_id = source_key.removeprefix("file:")
                    cur.execute("""SELECT a.storage_key,a.mime_type,a.metadata,i.title
                               FROM uploaded_assets a JOIN saved_items i ON i.id=a.item_id AND i.user_id=a.user_id
                               WHERE a.item_id=%s AND a.user_id=%s ORDER BY a.created_at DESC LIMIT 1""", (item_id,user_id))
                    asset = cur.fetchone()
                if not asset:
                    raise ExtractionError("The uploaded source file could not be found.")
                progress(stage="downloading_file")
                stored = get_storage_client().get_object(Bucket=asset_bucket(asset[2]), Key=asset[0])
                raw = stored["Body"].read()
                filename = (asset[2] or {}).get("original_filename") or asset[3] or "uploaded-file"
                mime = asset[1] or "application/octet-stream"
            result = extract_document(raw, filename=filename, mime_type=mime, progress=progress)
            document_text = None
            success, error = True, None
        else:
            result, calls = _extract(kind, url, settings.anyapi_api_key, calls, lambda **v: _set_progress(settings, extraction_id, **v))
            document_text = _text(result)
            success, error = True, None
    except AnyAPIRequestError as exc:
        result, success, error, failed_sku = None, False, exc.code, exc.sku
        document_text = None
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
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
            for call in calls:
                cur.execute("INSERT INTO anyapi_requests(extraction_id,sku,provider,cost_usd,succeeded) VALUES(%s,%s,%s,%s,%s)", (extraction_id, call["sku"], call["provider"], call.get("cost"), call.get("succeeded", True)))
            if success:
                partial_error = result.get("extraction", {}).get("error") if kind in {"document", "image"} else None
                final_status = "partially_completed" if partial_error or any(not call.get("succeeded", True) for call in calls) else "completed"
                if kind in {"document", "image"}:
                    cur.execute("""INSERT INTO document_extraction_results(extraction_id,filename,mime_type,data,updated_at)
                                   SELECT %s,%s,a.mime_type,%s::jsonb,now()
                                   FROM uploaded_assets a JOIN item_extraction_items x ON x.item_id=a.item_id
                                   WHERE x.extraction_id=%s AND a.mime_type IS NOT NULL ORDER BY a.created_at DESC LIMIT 1
                                   ON CONFLICT(extraction_id) DO UPDATE SET filename=EXCLUDED.filename,mime_type=EXCLUDED.mime_type,data=EXCLUDED.data,updated_at=now()""",
                                (extraction_id,result["document"]["filename"],json.dumps(result),extraction_id))
                cur.execute("UPDATE item_extractions SET status=%s,data=%s::jsonb,extracted_text=%s,last_error=%s,stage='completed',pages_total=%s,pages_completed=%s,duration_ms=%s,refreshed_at=now(),updated_at=now() WHERE id=%s", (final_status,None if kind == "document" else json.dumps(result),document_text,partial_error, result.get("extraction",{}).get("pages_processed",0) if kind == "document" else 0,result.get("extraction",{}).get("pages_processed",0) if kind == "document" else 0,duration_ms,extraction_id))
                cur.execute("""UPDATE space_item_extractions SET status=%s,data=%s::jsonb,extracted_text=%s,
                               last_error=%s,stage='completed',pages_total=%s,pages_completed=%s,duration_ms=%s,extracted_at=now(),updated_at=now() WHERE extraction_id=%s""",
                            (final_status,None if kind == "document" else json.dumps(result),None if kind == "document" else document_text,partial_error,result.get("extraction",{}).get("pages_processed",0) if kind == "document" else 0,result.get("extraction",{}).get("pages_processed",0) if kind == "document" else 0,duration_ms,extraction_id))
                cur.execute("UPDATE item_extraction_jobs SET status='completed',lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=%s AND lease_token=%s", (job_id, lease))
            else:
                if kind in {"document", "image"}:
                    cur.execute("DELETE FROM document_extraction_results WHERE extraction_id=%s", (extraction_id,))
                else:
                    cur.execute("INSERT INTO anyapi_requests(extraction_id,sku,provider,succeeded) VALUES(%s,%s,'AnyAPI',false)", (extraction_id, failed_sku))
                cur.execute("UPDATE item_extractions SET status='failed',last_error=%s,duration_ms=%s,updated_at=now() WHERE id=%s", (error,duration_ms,extraction_id))
                cur.execute("UPDATE space_item_extractions SET status='failed',last_error=%s,duration_ms=%s,updated_at=now() WHERE extraction_id=%s", (error,duration_ms,extraction_id))
                cur.execute("UPDATE item_extraction_jobs SET status=CASE WHEN attempts>=5 OR %s=false THEN 'dead' ELSE 'pending' END,available_at=now()+make_interval(secs=>least(3600,power(2,attempts)::int*30)),lease_token=NULL,lease_expires_at=NULL,last_error=%s,updated_at=now() WHERE id=%s AND lease_token=%s", (retryable,error,job_id,lease))
    return True


def _sku(kind: str) -> str:
    return {"webpage": "web.scrape", "social_profile": "instagram.profile", "social_post": "instagram.post"}.get(kind, "unknown")


def _text(value):
    if not isinstance(value, dict):
        return None
    candidates = [value.get("markdown"), value.get("caption"), value.get("text"), value.get("transcript")]
    return "\n\n".join(x for x in candidates if isinstance(x, str) and x)
