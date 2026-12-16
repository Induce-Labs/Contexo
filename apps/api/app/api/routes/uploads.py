"""Authenticated uploads and virtual format folders."""
from __future__ import annotations

import json
import hashlib
import time
from pathlib import PurePath
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import AppError, NotFoundError
from app.core.storage import asset_bucket, get_documents_bucket, get_presign_ttl_seconds, get_storage_bucket, get_storage_client
from app.services.upload_formats import MAX_UPLOAD_BYTES, detect_upload_format
from app.services.folders import add_image_item_to_general_folder
from app.services.extraction_identity import FINGERPRINT_ALGORITHM, input_fingerprint

router = APIRouter(tags=["uploads"])
GROUPS = ("pdfs", "documents", "text-files", "spreadsheets", "presentations", "other")
GROUP_NAMES = {"pdfs":"PDFs", "documents":"Documents", "text-files":"Text files", "spreadsheets":"Spreadsheets", "presentations":"Presentations", "other":"Other"}


@router.post("/uploads", status_code=201)
async def upload_file(request: Request, filename: str = Query(min_length=1, max_length=255), group: str | None = None, scope: str | None = None, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    name = PurePath(filename.replace("\\", "/")).name
    if not name or name in {".", ".."}:
        raise AppError("A filename is required.", code="invalid_file", status_code=422)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_UPLOAD_BYTES:
            raise AppError("Files must be 25 MB or smaller.", code="file_too_large", status_code=413)
    return store_file(user.user_id, name, bytes(data), group=group, scope=scope)


def store_file(user_id: str, name: str, data: bytes, *, group: str | None = None, scope: str | None = None, extra_metadata: dict | None = None) -> dict:
    detected = detect_upload_format(name, data)
    if scope == "files" and detected.group == "images":
        raise AppError("Upload images in the Images category.", code="wrong_format", status_code=422)
    if group and group != detected.group:
        raise AppError("This file does not belong in the selected folder.", code="wrong_format", status_code=422)
    client = get_storage_client()
    bucket = get_storage_bucket() if detected.group == "images" else get_documents_bucket()
    content_hash = hashlib.sha256(data).hexdigest()
    # Repeated uploads of the same bytes and MIME type resolve to the same
    # immutable-by-content object reference and manifest within this owner.
    mime_key = hashlib.sha256(detected.mime.encode("utf-8")).hexdigest()[:12]
    key = f"{user_id}/sha256/{content_hash}/{mime_key}/content"
    client.put_object(Bucket=bucket, Key=key, Body=bytes(data), ContentType=detected.mime)
    try:
        with get_connection() as conn:
            category = "images" if detected.group == "images" else "pdfs"
            kind = "image" if category == "images" else "pdf" if detected.group == "pdfs" else "file"
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.skip_initial_content_version','true',true)")
                cur.execute("""INSERT INTO saved_items (user_id,category_id,content_type,title,metadata,activity_at)
                               VALUES (%s,%s,%s,%s,%s::jsonb,now()) RETURNING id""", (user_id, category, kind, name, json.dumps({"upload_format": detected.group, **(extra_metadata or {})})))
                item_id = cur.fetchone()["id"]
                manifest_object = {
                    "ordinal": 0,
                    "storage_provider": "neon_object_storage",
                    "bucket": bucket,
                    "object_key": key,
                    "mime_type": detected.mime,
                    "byte_size": len(data),
                    "hash_algorithm": "sha256",
                    "content_hash": content_hash,
                    "content_addressed": True,
                }
                cur.execute("SELECT source_url,metadata,content_type FROM saved_items WHERE id=%s", (item_id,))
                saved = cur.fetchone()
                canonical_input = {
                    "source_url": saved["source_url"],
                    "provider": (saved["metadata"] or {}).get("provider"),
                    "provider_version": (saved["metadata"] or {}).get("provider_version"),
                    "content_type": saved["content_type"],
                    "objects": [manifest_object],
                }
                fingerprint = input_fingerprint(
                    provenance_status="verified",
                    source_url=saved["source_url"],
                    provider=canonical_input["provider"],
                    provider_version=canonical_input["provider_version"],
                    content_type=saved["content_type"],
                    objects=[manifest_object],
                )
                if fingerprint is None:
                    raise RuntimeError("uploaded object did not produce an exact input fingerprint")
                cur.execute("""SELECT record_verified_uploaded_input(
                                  %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) AS content_version_id""",
                            (item_id, "neon_object_storage", bucket, key, detected.mime, len(data),
                             "sha256", content_hash, FINGERPRINT_ALGORITHM, fingerprint,
                             json.dumps({**canonical_input, "fingerprint_algorithm": FINGERPRINT_ALGORITHM,
                                         "input_fingerprint": fingerprint})))
                content_version_id = cur.fetchone()["content_version_id"]
                cur.execute("""INSERT INTO uploaded_assets (user_id,item_id,content_version_id,storage_key,mime_type,byte_size,metadata)
                               VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                            (user_id,item_id,content_version_id,key,detected.mime,len(data),
                             json.dumps({"original_filename":name,"storage_bucket":bucket,"sha256":content_hash})))
                if category == "pdfs":
                    cur.execute("""INSERT INTO collection_folders (user_id,category_id,name,system_format)
                                   VALUES (%s,'pdfs',%s,%s)
                                   ON CONFLICT (user_id,system_format) WHERE system_format IS NOT NULL
                                   DO UPDATE SET system_format=EXCLUDED.system_format RETURNING id""", (user_id,GROUP_NAMES[detected.group],detected.group))
                    folder_id = cur.fetchone()["id"]
                    cur.execute("INSERT INTO collection_folder_items(folder_id,item_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (folder_id,item_id))
            if category == "images":
                add_image_item_to_general_folder(conn,user_id=user_id,item_id=item_id)
            conn.commit()
    except Exception:
        client.delete_object(Bucket=bucket, Key=key)
        raise
    return {"item_id":str(item_id),"format":detected.group,"filename":name,"size":len(data)}


@router.get("/upload-formats")
def list_formats(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT coalesce(metadata->>'upload_format','pdfs') AS format, count(*)::int AS count
                       FROM saved_items WHERE user_id=%s AND category_id='pdfs' GROUP BY 1""", (user.user_id,))
        counts = {row["format"]:row["count"] for row in cur.fetchall()}
    return {"items":[{"id":group,"count":counts.get(group,0)} for group in GROUPS]}


@router.get("/upload-formats/{group}/items")
def list_format_items(group: str, response: Response, user: AuthenticatedUser = Depends(get_current_user), limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)) -> dict:
    if group not in GROUPS:
        raise NotFoundError("Format folder not found")
    started=time.perf_counter()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT i.id,i.category_id,i.content_type,i.title,i.source_url,i.source_domain,i.source_section,NULL::text AS extracted_text,i.created_at,i.updated_at,
                              a.mime_type,a.byte_size
                       FROM saved_items i LEFT JOIN LATERAL (SELECT mime_type,byte_size FROM uploaded_assets WHERE item_id=i.id AND user_id=%s ORDER BY created_at DESC LIMIT 1) a ON true
                       WHERE i.user_id=%s AND i.category_id='pdfs' AND coalesce(i.metadata->>'upload_format','pdfs')=%s ORDER BY i.created_at DESC
                       LIMIT %s OFFSET %s""", (user.user_id,user.user_id,group,limit,offset))
        rows=cur.fetchall()
    response.headers["X-Response-Rows"]=str(len(rows))
    response.headers["X-Database-Work-Ms"]=str(max(0,int((time.perf_counter()-started)*1000)))
    response.headers["X-Large-Content-Fields"]="extracted_text excluded"
    return {"items":[{**row,"id":str(row["id"]),"created_at":row["created_at"].isoformat(),"updated_at":row["updated_at"].isoformat()} for row in rows]}


@router.get("/items/{item_id}/file-url")
def file_url(item_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT storage_key, metadata FROM uploaded_assets WHERE item_id=%s AND user_id=%s ORDER BY created_at DESC LIMIT 1",(item_id,user.user_id))
        row=cur.fetchone()
    if not row:
        raise NotFoundError("Uploaded file not found")
    url=get_storage_client().generate_presigned_url("get_object", Params={"Bucket":asset_bucket(row.get("metadata")), "Key":row["storage_key"], "ResponseContentDisposition":"attachment", "ResponseContentType":"application/octet-stream"}, ExpiresIn=get_presign_ttl_seconds(), HttpMethod="GET")
    return {"url":url}
