"""Durable AnyAPI extraction worker. Provider payloads remain user-scoped in Postgres."""
from __future__ import annotations

import json
import re
from uuid import uuid4

import httpx
import psycopg

from app.core.config import get_settings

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
    if not settings.anyapi_api_key or not settings.database_url:
        return False
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""WITH candidate AS (
                SELECT j.id,j.extraction_id,e.source_url,e.extraction_type
                FROM item_extraction_jobs j JOIN item_extractions e ON e.id=j.extraction_id
                WHERE (j.status='pending' AND j.available_at<=now())
                   OR (j.status='running' AND j.lease_expires_at<now())
                ORDER BY j.created_at FOR UPDATE OF j SKIP LOCKED LIMIT 1)
                SELECT * FROM candidate""")
            job = cur.fetchone()
            if not job:
                conn.commit()
                return False
            job_id, extraction_id, url, kind = job
            lease = uuid4()
            cur.execute("UPDATE item_extraction_jobs SET status='running',attempts=attempts+1,lease_token=%s,lease_expires_at=now()+interval '10 minutes' WHERE id=%s", (lease, job_id))
            cur.execute("UPDATE item_extractions SET status='running',stage='fetching_profile',posts_total=0,posts_completed=0,reels_total=0,reels_completed=0,updated_at=now() WHERE id=%s", (extraction_id,))
            cur.execute("UPDATE space_item_extractions SET status='running',stage='fetching_profile',posts_total=0,posts_completed=0,reels_total=0,reels_completed=0,updated_at=now() WHERE extraction_id=%s", (extraction_id,))
            conn.commit()
    calls: list[dict] = []
    try:
        result, calls = _extract(kind, url, settings.anyapi_api_key, calls, lambda **v: _set_progress(settings, extraction_id, **v))
        success, error = True, None
    except AnyAPIRequestError as exc:
        result, success, error, failed_sku = None, False, exc.code, exc.sku
    except (ValueError, KeyError, TypeError):
        result, success, error, failed_sku = None, False, "invalid_provider_response", _sku(kind)
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            for call in calls:
                cur.execute("INSERT INTO anyapi_requests(extraction_id,sku,provider,cost_usd,succeeded) VALUES(%s,%s,%s,%s,%s)", (extraction_id, call["sku"], call["provider"], call.get("cost"), call.get("succeeded", True)))
            if success:
                final_status = "partially_completed" if any(not call.get("succeeded", True) for call in calls) else "completed"
                cur.execute("UPDATE item_extractions SET status=%s,data=%s::jsonb,extracted_text=%s,last_error=NULL,stage='completed',refreshed_at=now(),updated_at=now() WHERE id=%s", (final_status,json.dumps(result),_text(result),extraction_id))
                cur.execute("""UPDATE space_item_extractions SET status=%s,data=%s::jsonb,extracted_text=%s,
                               last_error=NULL,stage='completed',extracted_at=now(),updated_at=now() WHERE extraction_id=%s""",
                            (final_status,json.dumps(result),_text(result),extraction_id))
                cur.execute("UPDATE item_extraction_jobs SET status='completed',lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=%s AND lease_token=%s", (job_id, lease))
            else:
                cur.execute("INSERT INTO anyapi_requests(extraction_id,sku,provider,succeeded) VALUES(%s,%s,'AnyAPI',false)", (extraction_id, failed_sku))
                cur.execute("UPDATE item_extractions SET status='failed',last_error=%s,updated_at=now() WHERE id=%s", (error, extraction_id))
                cur.execute("UPDATE space_item_extractions SET status='failed',last_error=%s,updated_at=now() WHERE extraction_id=%s", (error,extraction_id))
                cur.execute("UPDATE item_extraction_jobs SET status=CASE WHEN attempts>=5 THEN 'dead' ELSE 'pending' END,available_at=now()+make_interval(secs=>least(3600,power(2,attempts)::int*30)),lease_token=NULL,lease_expires_at=NULL,last_error=%s,updated_at=now() WHERE id=%s AND lease_token=%s", (error, job_id, lease))
    return True


def _sku(kind: str) -> str:
    return {"webpage": "web.scrape", "social_profile": "instagram.profile", "social_post": "instagram.post"}.get(kind, "unknown")


def _text(value):
    if not isinstance(value, dict):
        return None
    candidates = [value.get("markdown"), value.get("caption"), value.get("text"), value.get("transcript")]
    return "\n\n".join(x for x in candidates if isinstance(x, str) and x)
