"""Provider resource browsing and initial import for Drive and OneDrive."""

from __future__ import annotations

import json
from io import BytesIO
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlparse
from uuid import UUID

import httpx
import psycopg

from app.core.errors import AppError, ForbiddenError
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials
from app.services import connections as connections_service
from app.services import items as items_service
from app.services.classification import classify_saved_item
from app.services.provider_oauth import provider_config

_GRAPH = "https://graph.microsoft.com/v1.0"
_GOOGLE = "https://www.googleapis.com/drive/v3"
_MAX_PAGE = 100
_IMPORT_BATCH = 40
_MAX_SCOPE_FILES = 2000
_MAX_BYTES = 20 * 1024 * 1024


def _valid_access_token(credentials: dict) -> str | None:
    expires_at = credentials.get("expires_at")
    if credentials.get("access_token") and expires_at:
        try:
            expiry = datetime.fromisoformat(str(expires_at))
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry > datetime.now(timezone.utc) + timedelta(seconds=90):
                return credentials["access_token"]
        except ValueError:
            pass
    return None


def _account_and_token(conn: psycopg.Connection, *, connection_id: UUID, user_id: str) -> tuple[dict, str]:
    account = connections_service.get_connection_for_user(
        conn, connection_id=connection_id, user_id=user_id
    )
    if account["status"] != "connected":
        raise ForbiddenError("Reconnect this provider before browsing or importing files.")
    credentials = connections_service.get_provider_credentials_for_user(
        conn, connection_id=connection_id, user_id=user_id
    )
    token = _valid_access_token(credentials)
    if token:
        return account, token
    # Lock the account row until the caller commits. A competing refresh waits,
    # then re-reads the credentials so a rotating refresh token is never reused.
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM connected_accounts WHERE id=%s AND user_id=%s FOR UPDATE", (connection_id, user_id))
        locked = cur.fetchone()
    if not locked or locked["status"] != "connected":
        raise ForbiddenError("Reconnect this provider before browsing or importing files.")
    credentials = connections_service.get_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id)
    token = _valid_access_token(credentials)
    if token:
        return account, token
    refresh_token = credentials.get("refresh_token")
    if not refresh_token:
        raise AppError("Provider authorization expired. Reconnect this account.", code="provider_reauthorization_required", status_code=401)
    config = provider_config(account["provider"])
    try:
        response = httpx.post(config["token"], data={
            "client_id": config["client_id"], "client_secret": config["client_secret"],
            "grant_type": "refresh_token", "refresh_token": refresh_token,
            "scope": credentials.get("scope") or " ".join(config["scopes"]),
        }, timeout=20, trust_env=False)
        response.raise_for_status()
        updated = response.json()
    except httpx.HTTPStatusError as exc:
        try:
            error = exc.response.json().get("error")
        except (ValueError, AttributeError):
            error = None
        if exc.response.status_code == 400 and error == "invalid_grant":
            with conn.cursor() as cur:
                cur.execute("UPDATE connected_accounts SET status='error',updated_at=now() WHERE id=%s AND user_id=%s", (connection_id, user_id))
            conn.commit()
            raise AppError("Provider authorization expired. Reconnect this account.", code="provider_reauthorization_required", status_code=401) from exc
        if exc.response.status_code == 429:
            raise AppError("The provider is rate limiting requests. Wait a moment and try again.", code="provider_rate_limited", status_code=429) from exc
        raise AppError("The provider could not refresh authorization. Try again.", code="provider_unavailable", status_code=502) from exc
    except httpx.HTTPError as exc:
        raise AppError("The provider could not be reached. Try again.", code="provider_unavailable", status_code=502) from exc
    credentials.update({
        "access_token": updated["access_token"],
        "refresh_token": updated.get("refresh_token") or refresh_token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=int(updated.get("expires_in", 3600)))).isoformat(),
        "scope": updated.get("scope", credentials.get("scope", "")),
        "token_type": updated.get("token_type", "Bearer"),
    })
    encrypted = encrypt_provider_credentials(credentials)
    with conn.cursor() as cur:
        cur.execute("UPDATE connected_account_secrets SET encrypted_payload=%s,updated_at=now() WHERE connected_account_id=%s", (encrypted, connection_id))
    return account, credentials["access_token"]


def _request_json(url: str, token: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, params=params, timeout=25, trust_env=False)
        if response.status_code == 404:
            raise AppError("This file is no longer available to the connected account.", code="provider_resource_unavailable", status_code=404)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise AppError("The provider denied access to this resource. Reconnect or review its selection.", code="provider_resource_forbidden", status_code=403) from exc
        if exc.response.status_code == 429:
            raise AppError("The provider is rate limiting requests. Wait a moment and try again.", code="provider_rate_limited", status_code=429) from exc
        raise AppError("The provider could not return this resource.", code="provider_request_failed", status_code=502) from exc
    except httpx.HTTPError as exc:
        raise AppError("The provider could not be reached. Try again.", code="provider_unavailable", status_code=502) from exc


def _google_resource(token: str, resource_id: str) -> dict[str, Any]:
    return _request_json(
        f"{_GOOGLE}/files/{quote(resource_id, safe='')}", token,
        params={"fields": "id,name,mimeType,webViewLink,modifiedTime,size,parents,capabilities(canDownload)", "supportsAllDrives": "true"},
    )


def google_image_preview(conn: psycopg.Connection, *, item_id: UUID, user_id: str) -> tuple[bytes, str]:
    """Fetch an owner-scoped Drive image thumbnail for display in Contexo."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT ca.id AS connection_id, si.metadata->>'provider_resource_id' AS external_id,
                      si.metadata->>'mime_type' AS mime_type
               FROM saved_items si
               JOIN sync_states ss ON ss.item_id=si.id
               JOIN connected_accounts ca ON ca.id=ss.connected_account_id
               WHERE si.id=%s AND si.user_id=%s AND ca.user_id=%s
                 AND ca.provider='google_drive'
               ORDER BY ss.last_synced_at DESC NULLS LAST LIMIT 1""",
            (item_id, user_id, user_id),
        )
        row = cur.fetchone()
    if not row or not row.get("external_id") or not (row.get("mime_type") or "").startswith("image/"):
        raise AppError("No Google Drive image preview is available for this item.", code="image_preview_unavailable", status_code=404)

    _, token = _account_and_token(conn, connection_id=row["connection_id"], user_id=user_id)
    metadata = _request_json(
        f"{_GOOGLE}/files/{quote(row['external_id'], safe='')}", token,
        params={"fields": "mimeType,thumbnailLink", "supportsAllDrives": "true"},
    )
    mime_type = metadata.get("mimeType") or row["mime_type"]
    thumbnail_url = metadata.get("thumbnailLink")
    if not mime_type.startswith("image/") or not thumbnail_url:
        raise AppError("Google Drive has not provided a preview for this image yet.", code="image_preview_unavailable", status_code=404)

    parsed = urlparse(thumbnail_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == "googleusercontent.com" or host.endswith(".googleusercontent.com") or host == "drive.google.com"):
        raise AppError("Google Drive returned an invalid image preview URL.", code="provider_request_failed", status_code=502)
    try:
        response = httpx.get(thumbnail_url, headers={"Authorization": f"Bearer {token}"}, timeout=20, trust_env=False)
        response.raise_for_status()
        content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
        if not content_type.startswith("image/") or len(response.content) > 10 * 1024 * 1024:
            raise AppError("Google Drive returned an invalid image preview.", code="image_preview_unavailable", status_code=502)
        return response.content, content_type
    except httpx.HTTPStatusError as exc:
        raise AppError("Google Drive could not load this image preview. Reconnect Drive and retry.", code="image_preview_unavailable", status_code=502) from exc
    except httpx.HTTPError as exc:
        raise AppError("Google Drive could not be reached to load this image preview.", code="provider_unavailable", status_code=502) from exc


def _graph_resource(token: str, resource_id: str) -> dict[str, Any]:
    return _request_json(
        f"{_GRAPH}/me/drive/items/{quote(resource_id, safe='')}", token,
        params={"$select": "id,name,folder,file,webUrl,size,lastModifiedDateTime,parentReference,eTag,fileSystemInfo"},
    )


def _resource_response(value: dict[str, Any], provider: str) -> dict[str, Any]:
    if provider == "google_drive":
        return {
            "id": value["id"], "name": value.get("name", "Untitled"),
            "resource_type": "folder" if value.get("mimeType") == "application/vnd.google-apps.folder" else "file",
            "mime_type": value.get("mimeType"), "web_url": value.get("webViewLink"),
            "modified_at": value.get("modifiedTime"), "size": int(value["size"]) if value.get("size") else None,
            "parent_id": (value.get("parents") or [None])[0],
        }
    parent = value.get("parentReference") or {}
    return {
        "id": value["id"], "name": value.get("name", "Untitled"),
        "resource_type": "folder" if "folder" in value else "file",
        "mime_type": (value.get("file") or {}).get("mimeType"), "web_url": value.get("webUrl"),
        "modified_at": value.get("lastModifiedDateTime"), "size": value.get("size"),
        "parent_id": parent.get("id"),
    }


def list_resources(
    conn: psycopg.Connection, *, connection_id: UUID, user_id: str,
    parent_id: str | None, page_token: str | None,
) -> dict[str, Any]:
    account, token = _account_and_token(conn, connection_id=connection_id, user_id=user_id)
    if account["provider"] == "google_drive":
        raise AppError("Choose Google Drive files with the Picker. Folder browsing is not supported with the current limited Drive permission.", code="google_picker_required", status_code=409)
    if page_token:
        try:
            cursor = decrypt_provider_credentials(page_token)
        except (ValueError, RuntimeError) as exc:
            raise AppError("Invalid provider page token.", code="invalid_page_token", status_code=422) from exc
        if cursor.get("connection_id") != str(connection_id) or cursor.get("parent_id") != parent_id:
            raise AppError("This page token does not match the current folder.", code="invalid_page_token", status_code=422)
        next_url = cursor.get("url")
        parsed = urlparse(next_url or "")
        if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
            raise AppError("Invalid provider page token.", code="invalid_page_token", status_code=422)
        result = _request_json(next_url, token)
    else:
        path = f"/me/drive/items/{quote(parent_id, safe='')}/children" if parent_id else "/me/drive/root/children"
        result = _request_json(f"{_GRAPH}{path}", token, params={
            "$select": "id,name,folder,file,webUrl,size,lastModifiedDateTime,parentReference,eTag",
            "$top": _MAX_PAGE,
        })
    next_link = result.get("@odata.nextLink")
    next_page_token = None
    if next_link:
        parsed = urlparse(next_link)
        if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
            raise AppError("The provider returned an invalid page link.", code="invalid_page_token", status_code=502)
        next_page_token = encrypt_provider_credentials({
            "connection_id": str(connection_id), "parent_id": parent_id, "url": next_link,
        })
    return {"items": [_resource_response(item, "onedrive") for item in result.get("value", [])],
            "next_page_token": next_page_token}


def _verify_selected_resource(token: str, provider: str, external_id: str) -> dict[str, Any]:
    value = _google_resource(token, external_id) if provider == "google_drive" else _graph_resource(token, external_id)
    result = _resource_response(value, provider)
    if provider == "google_drive" and result["resource_type"] == "folder":
        raise AppError("Select individual Google Drive files. Folder access does not reliably include its descendants with the current limited permission.", code="google_folder_selection_unsupported", status_code=422)
    return result


def replace_selections(
    conn: psycopg.Connection, *, connection_id: UUID, user_id: str,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    account, token = _account_and_token(conn, connection_id=connection_id, user_id=user_id)
    if len(items) > 100:
        raise AppError("Select no more than 100 files or folders at a time.", code="selection_limit_exceeded", status_code=422)
    clean: dict[str, dict[str, Any]] = {}
    for item in items:
        external_id = str(item.get("external_id", "")).strip()
        resource_type = item.get("resource_type")
        if not external_id or resource_type not in ("folder", "file"):
            raise AppError("Each selection needs a provider resource ID and type.", code="invalid_selection", status_code=422)
        actual = _verify_selected_resource(token, account["provider"], external_id)
        if actual["resource_type"] != resource_type:
            raise AppError("The provider resource type changed. Refresh the resource list and try again.", code="selection_changed", status_code=409)
        clean[external_id] = {**actual, "external_path": item.get("external_path")}
    with conn.cursor() as cur:
        cur.execute("SELECT id,external_id FROM sync_selections WHERE connected_account_id=%s", (connection_id,))
        current = {row["external_id"]: row["id"] for row in cur.fetchall()}
        removed = [selection_id for external_id, selection_id in current.items() if external_id not in clean]
        if removed:
            cur.execute("""UPDATE saved_items SET metadata=metadata || '{"sync_status":"not_selected"}'::jsonb
                          WHERE user_id=%s AND id IN (SELECT item_id FROM sync_states WHERE selection_id=ANY(%s) AND item_id IS NOT NULL)""",
                        (user_id, removed))
            cur.execute("DELETE FROM sync_selections WHERE id = ANY(%s)", (removed,))
        for external_id, value in clean.items():
            cur.execute(
                """INSERT INTO sync_selections(connected_account_id,external_id,external_path,resource_type,metadata)
                   VALUES (%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT (connected_account_id,external_id) DO UPDATE SET
                     external_path=EXCLUDED.external_path,resource_type=EXCLUDED.resource_type,metadata=EXCLUDED.metadata""",
                (connection_id, external_id, value.get("external_path"), value["resource_type"],
                 json.dumps({"name": value["name"], "mime_type": value.get("mime_type"), "web_url": value.get("web_url")})),
            )
            if value["resource_type"] == "file":
                cur.execute("""UPDATE sync_states SET status='active',metadata=metadata - 'user_removed'
                              WHERE connected_account_id=%s AND external_id=%s""", (connection_id, external_id))
        cur.execute("SELECT id,connected_account_id,external_id,external_path,resource_type,metadata,created_at FROM sync_selections WHERE connected_account_id=%s ORDER BY created_at", (connection_id,))
        return list(cur.fetchall())


def _google_file_content(token: str, item: dict[str, Any]) -> tuple[str | None, str]:
    mime = item.get("mimeType", "application/octet-stream")
    file_id = item["id"]
    if mime == "application/vnd.google-apps.document":
        url, params, output_type = f"{_GOOGLE}/files/{quote(file_id, safe='')}/export", {"mimeType": "text/plain"}, "text/plain"
    elif mime == "application/pdf":
        url, params, output_type = f"{_GOOGLE}/files/{quote(file_id, safe='')}", {"alt": "media"}, mime
    elif mime.startswith("text/"):
        url, params, output_type = f"{_GOOGLE}/files/{quote(file_id, safe='')}", {"alt": "media"}, mime
    else:
        return None, "metadata_only"
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, params=params, timeout=30, trust_env=False)
        response.raise_for_status()
        if len(response.content) > _MAX_BYTES:
            return None, "too_large"
        if output_type == "application/pdf":
            return _extract_pdf(response.content)
        return response.content.decode("utf-8", errors="replace")[:100_000], "extracted"
    except (httpx.HTTPError, UnicodeError):
        return None, "extraction_unavailable"


def _onedrive_file_content(token: str, item: dict[str, Any]) -> tuple[str | None, str]:
    mime = ((item.get("file") or {}).get("mimeType") or "application/octet-stream").lower()
    is_pdf = mime == "application/pdf"
    if not (mime.startswith("text/") or mime in ("application/json", "application/xml") or is_pdf):
        return None, "metadata_only"
    try:
        response = httpx.get(f"{_GRAPH}/me/drive/items/{quote(item['id'], safe='')}/content", headers={"Authorization": f"Bearer {token}"}, follow_redirects=False, timeout=20, trust_env=False)
        if response.status_code != 302 or not response.headers.get("location"):
            response.raise_for_status()
            return None, "extraction_unavailable"
        download_url = response.headers["location"]
        parsed = urlparse(download_url)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith((".sharepoint.com", ".1drv.com")):
            return None, "extraction_unavailable"
        download = httpx.get(download_url, timeout=30, trust_env=False)
        download.raise_for_status()
        if len(download.content) > _MAX_BYTES:
            return None, "too_large"
        if is_pdf:
            return _extract_pdf(download.content)
        return download.content.decode("utf-8", errors="replace")[:100_000], "extracted"
    except httpx.HTTPError:
        return None, "extraction_unavailable"


def _extract_pdf(data: bytes) -> tuple[str | None, str]:
    try:
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(data))
        text = " ".join((page.extract_text() or "") for page in reader.pages[:50])
        text = " ".join(text.split())[:100_000]
        return (text or None), "extracted" if text else "metadata_only"
    except Exception:
        return None, "extraction_unavailable"


def _update_imported_item(conn, *, item_id: UUID, user_id: str, item: dict[str, Any], provider: str, account_id: str, indexed_text: str | None, extraction_status: str) -> None:
    resource = _resource_response(item, provider)
    source_url = resource.get("web_url") or (f"https://drive.google.com/open?id={resource['id']}" if provider == "google_drive" else None)
    hint = "text" if (indexed_text or resource.get("mime_type", "").startswith("text/") or resource.get("mime_type") == "application/vnd.google-apps.document") else None
    classification = classify_saved_item(source_url=source_url, mime_type=resource.get("mime_type"), content_type_hint=hint)
    provider_name = "Google Drive" if provider == "google_drive" else "OneDrive"
    searchable_text = f"{provider_name} {indexed_text or ''}"[:20_000]
    metadata = {"provider": provider, "provider_account_id": account_id, "provider_resource_id": resource["id"],
                "provider_name": provider_name, "mime_type": resource.get("mime_type"),
                "provider_modified_at": resource.get("modified_at"), "extraction_status": extraction_status,
                "index_status": "ready" if extraction_status == "extracted" else "partial",
                "sync_status": "active"}
    with conn.cursor() as cur:
        cur.execute("""UPDATE saved_items SET category_id=%s,content_type=%s,title=%s,source_url=%s,
                      source_domain=%s,source_section=%s,
                      indexed_text=CASE WHEN %s='extracted' THEN %s ELSE indexed_text END,
                      metadata=metadata || %s::jsonb,
                      activity_at=now(),updated_at=now() WHERE id=%s AND user_id=%s""",
                    (classification.category_id, classification.content_type, resource["name"], source_url,
                     classification.source_domain, classification.source_section, extraction_status, searchable_text,
                     json.dumps(metadata), item_id, user_id))


def _import_one(conn, *, user_id: str, account: dict, token: str, external_id: str,
                selection_id: UUID | None) -> tuple[str, str | None]:
    provider = account["provider"]
    value = _google_resource(token, external_id) if provider == "google_drive" else _graph_resource(token, external_id)
    resource = _resource_response(value, provider)
    if resource["resource_type"] != "file":
        raise AppError("Folders are imported through their selected scope, not as file items.", code="invalid_import_resource", status_code=422)
    if resource.get("size") and resource["size"] > _MAX_BYTES:
        indexed_text, extraction_status = None, "too_large"
    elif provider == "google_drive":
        indexed_text, extraction_status = _google_file_content(token, value)
    else:
        indexed_text, extraction_status = _onedrive_file_content(token, value)
    source_url = resource.get("web_url") or (f"https://drive.google.com/open?id={external_id}" if provider == "google_drive" else None)
    hint = "text" if indexed_text is not None or (resource.get("mime_type") or "").startswith("text/") or resource.get("mime_type") == "application/vnd.google-apps.document" else None
    provider_name = "Google Drive" if provider == "google_drive" else "OneDrive"
    searchable_text = f"{provider_name} {indexed_text or ''}"[:20_000]
    metadata = {"provider": provider, "provider_account_id": account["provider_account_id"],
                "provider_resource_id": external_id, "provider_name": provider_name,
                "mime_type": resource.get("mime_type"), "provider_modified_at": resource.get("modified_at"),
                "extraction_status": extraction_status,
                "index_status": "ready" if extraction_status == "extracted" else "partial",
                "sync_status": "active"}
    with conn.cursor() as cur:
        cur.execute("SELECT item_id,selection_id FROM sync_states WHERE connected_account_id=%s AND external_id=%s FOR UPDATE", (account["id"], external_id))
        state = cur.fetchone()
    if state and state.get("item_id"):
        _update_imported_item(conn, item_id=state["item_id"], user_id=user_id, item=value, provider=provider,
                              account_id=account["provider_account_id"], indexed_text=indexed_text,
                              extraction_status=extraction_status)
        item_id, outcome = state["item_id"], "updated"
    else:
        row = items_service.create_item_for_user(conn, user_id=user_id, title=resource["name"], source_url=source_url,
                                                  indexed_text=searchable_text, mime_type=resource.get("mime_type"),
                                                  content_type_hint=hint, metadata=metadata)
        item_id = row["id"]
        with conn.cursor() as cur:
            cur.execute("UPDATE saved_items SET metadata=metadata || %s::jsonb WHERE id=%s AND user_id=%s",
                        (json.dumps(metadata), item_id, user_id))
        outcome = "imported"
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO sync_states(connected_account_id,selection_id,external_id,item_id,external_version,status,last_synced_at,metadata)
                      VALUES (%s,%s,%s,%s,%s,'active',now(),%s::jsonb)
                      ON CONFLICT (connected_account_id,external_id) DO UPDATE SET selection_id=EXCLUDED.selection_id,
                      item_id=EXCLUDED.item_id,external_version=EXCLUDED.external_version,status='active',last_synced_at=now(),metadata=EXCLUDED.metadata""",
                    (account["id"], state["selection_id"] if state and state.get("selection_id") else selection_id, external_id, item_id,
                     value.get("modifiedTime") or value.get("eTag"), json.dumps({"extraction_status": extraction_status})))
    return outcome, extraction_status


def _collect_folder_files(token: str, folder_id: str) -> tuple[list[str], bool]:
    queue = [folder_id]
    files: list[str] = []
    truncated = False
    while queue and len(files) <= _MAX_SCOPE_FILES:
        folder = queue.pop(0)
        result = _request_json(f"{_GRAPH}/me/drive/items/{quote(folder, safe='')}/children", token,
                               params={"$select": "id,name,folder,file,webUrl,size,lastModifiedDateTime,parentReference,eTag", "$top": _MAX_PAGE})
        for child in result.get("value", []):
            if "folder" in child:
                queue.append(child["id"])
            elif "file" in child:
                files.append(child["id"])
                if len(files) > _MAX_SCOPE_FILES:
                    truncated = True
                    break
        # Large folder paging is capped for a synchronous initial import.
        if result.get("@odata.nextLink") and len(files) <= _MAX_SCOPE_FILES:
            while result.get("@odata.nextLink") and len(files) <= _MAX_SCOPE_FILES:
                next_link = result["@odata.nextLink"]
                parsed = urlparse(next_link)
                if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
                    raise AppError("The provider returned an invalid page link.", code="invalid_page_token", status_code=502)
                result = _request_json(next_link, token)
                for child in result.get("value", []):
                    if "folder" in child:
                        queue.append(child["id"])
                    elif "file" in child:
                        files.append(child["id"])
                        if len(files) > _MAX_SCOPE_FILES:
                            truncated = True
                            break
            if result.get("@odata.nextLink") and len(files) > _MAX_SCOPE_FILES:
                truncated = True
    return files[:_MAX_SCOPE_FILES], bool(queue) or truncated or len(files) > _MAX_SCOPE_FILES


def import_selected(
    conn: psycopg.Connection, *, connection_id: UUID, user_id: str, selection_ids: list[UUID], cursor: int = 0,
) -> dict[str, Any]:
    if not selection_ids:
        raise AppError("Select at least one file or folder to import.", code="empty_import", status_code=422)
    if cursor < 0:
        raise AppError("Invalid import cursor.", code="invalid_import_cursor", status_code=422)
    if len(selection_ids) > 100:
        raise AppError("Import no more than 100 selections at a time.", code="selection_limit_exceeded", status_code=422)
    account, token = _account_and_token(conn, connection_id=connection_id, user_id=user_id)
    connections_service.get_connection_for_user(conn, connection_id=connection_id, user_id=user_id)
    with conn.cursor() as cur:
        cur.execute("""SELECT id,external_id,resource_type FROM sync_selections
                      WHERE connected_account_id=%s AND id=ANY(%s)""", (connection_id, selection_ids))
        selections = list(cur.fetchall())
    if len(selections) != len(set(selection_ids)):
        raise ForbiddenError("Import is limited to this account's currently selected files and folders.")
    file_scopes: dict[str, UUID] = {}
    folder_ids = {row["external_id"]: row["id"] for row in selections if row["resource_type"] == "folder"}
    for row in selections:
        if row["resource_type"] == "file":
            file_scopes[row["external_id"]] = row["id"]
    if folder_ids and account["provider"] == "google_drive":
        raise AppError("Google Drive folder imports are not available with the current limited permission. Select individual files instead.", code="google_folder_selection_unsupported", status_code=422)
    truncated = False
    for folder_id, selection_id in folder_ids.items():
        discovered, folder_truncated = _collect_folder_files(token, folder_id)
        truncated = truncated or folder_truncated
        for external_id in discovered:
            file_scopes.setdefault(external_id, selection_id)
    if truncated:
        raise AppError("This folder contains more than 2,000 files. Select smaller folders or individual files.", code="import_scope_too_large", status_code=422)
    all_files = list(file_scopes)
    directly_selected = {row["external_id"] for row in selections if row["resource_type"] == "file"}
    if all_files:
        with conn.cursor() as cur:
            cur.execute("""SELECT external_id FROM sync_states WHERE connected_account_id=%s
                          AND status='deleted' AND metadata->>'user_removed'='true' AND external_id=ANY(%s)""",
                        (connection_id, all_files))
            suppressed = {row["external_id"] for row in cur.fetchall()} - directly_selected
        all_files = [external_id for external_id in all_files if external_id not in suppressed]
    if cursor > len(all_files):
        raise AppError("Invalid import cursor.", code="invalid_import_cursor", status_code=422)
    deduped = all_files[cursor:cursor + _IMPORT_BATCH]
    next_cursor = cursor + len(deduped) if cursor + len(deduped) < len(all_files) else None
    imported = updated = skipped = partial = 0
    failed: list[dict[str, str]] = []
    for external_id in deduped:
        try:
            # Bind each discovered descendant to a selected ancestor before import.
            selected_file_ids = {row["external_id"] for row in selections if row["resource_type"] == "file"}
            if external_id not in selected_file_ids:
                value = _graph_resource(token, external_id) if account["provider"] == "onedrive" else _google_resource(token, external_id)
                parent_id = ((value.get("parentReference") or {}).get("id")) if account["provider"] == "onedrive" else (value.get("parents") or [None])[0]
                allowed = external_id in selected_file_ids
                for _depth in range(16):
                    if parent_id in folder_ids:
                        allowed = True
                        break
                    if not parent_id:
                        break
                    parent = _graph_resource(token, parent_id) if account["provider"] == "onedrive" else _google_resource(token, parent_id)
                    parent_id = ((parent.get("parentReference") or {}).get("id")) if account["provider"] == "onedrive" else (parent.get("parents") or [None])[0]
                if not allowed:
                    raise ForbiddenError("The file is outside the selected folder scope.")
            outcome, extraction_status = _import_one(conn, user_id=user_id, account=account, token=token,
                                                     external_id=external_id, selection_id=file_scopes[external_id])
            if outcome == "imported":
                imported += 1
            else:
                updated += 1
            if extraction_status != "extracted":
                partial += 1
        except AppError as exc:
            if exc.code in {"provider_reauthorization_required", "provider_resource_forbidden", "provider_rate_limited", "provider_unavailable"}:
                raise
            failed.append({"resource_id": external_id, "reason": exc.message})
    if not deduped:
        skipped = len(selections)
    return {"imported": imported, "updated": updated, "skipped": skipped, "partial": partial,
            "failed": failed, "complete": next_cursor is None, "next_cursor": next_cursor}
