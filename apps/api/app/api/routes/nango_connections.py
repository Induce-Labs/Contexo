"""Start a user-scoped Nango Connect session for Google Drive."""

from urllib.parse import parse_qs, quote, urlparse
import re

import httpx
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.db import get_connection
from app.api.routes.uploads import store_file
from app.services.upload_formats import MAX_UPLOAD_BYTES

router = APIRouter(prefix="/connections", tags=["connections"])


def _imported_folder(user_id: str, provider: str, external_id: str, name: str) -> str:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO imported_folders (user_id,provider,external_id,name)
                       VALUES (%s,%s,%s,%s) ON CONFLICT (user_id,provider,external_id)
                       DO UPDATE SET name=EXCLUDED.name, updated_at=now() RETURNING id""", (user_id, provider, external_id, name))
        folder_id = str(cur.fetchone()["id"])
        conn.commit()
        return folder_id


def _attach_imported_item(user_id: str, folder_id: str, item_id: str) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO imported_folder_items(folder_id,item_id)
                       SELECT f.id,i.id FROM imported_folders f JOIN saved_items i ON i.user_id=f.user_id
                       WHERE f.id=%s AND i.id=%s AND f.user_id=%s ON CONFLICT DO NOTHING""", (folder_id, item_id, user_id))
        conn.commit()


@router.get("/imported-folders")
def list_imported_folders(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT f.id,f.name,f.provider,f.created_at,f.updated_at,count(fi.item_id)::int AS item_count
                       FROM imported_folders f LEFT JOIN imported_folder_items fi ON fi.folder_id=f.id
                       WHERE f.user_id=%s GROUP BY f.id ORDER BY f.updated_at DESC""", (user.user_id,))
        return {"items": [{**row, "id": str(row["id"]), "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()} for row in cur.fetchall()]}


@router.get("/imported-folders/{folder_id}")
def get_imported_folder(folder_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    from uuid import UUID
    try:
        folder_uuid = UUID(folder_id)
    except ValueError as exc:
        raise AppError("Folder not found.", code="folder_not_found", status_code=404) from exc
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,name,provider FROM imported_folders WHERE id=%s AND user_id=%s", (folder_uuid, user.user_id))
        folder = cur.fetchone()
        if not folder:
            raise AppError("Folder not found.", code="folder_not_found", status_code=404)
        cur.execute("""SELECT i.id,i.category_id,i.content_type,i.title,i.source_url,i.source_domain,i.source_section,i.created_at,i.updated_at
                       FROM imported_folder_items fi JOIN saved_items i ON i.id=fi.item_id
                       WHERE fi.folder_id=%s AND i.user_id=%s ORDER BY i.created_at DESC""", (folder_uuid, user.user_id))
        rows = cur.fetchall()
        return {"id": str(folder["id"]), "name": folder["name"], "provider": folder["provider"], "items": [{**row, "id": str(row["id"]), "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()} for row in rows]}


def get_user_drive_connection(user_id: str, integration_id: str | None = None) -> dict | None:
    settings = get_settings()
    integration_id = integration_id or settings.nango_google_drive_integration_id
    if settings.environment != "development" or not settings.nango_secret_key_dev:
        raise AppError("Cloud connections are not configured for this environment.", code="nango_not_configured", status_code=503)
    matches = []
    try:
        for field in ("tags[end_user_id]", "endUserId"):
            for page in range(100):
                response = httpx.get("https://api.nango.dev/connections", headers={"Authorization": f"Bearer {settings.nango_secret_key_dev}"}, params={field: user_id, "limit": 100, "page": page}, timeout=20, trust_env=False)
                response.raise_for_status()
                rows = response.json()["connections"]
                if not isinstance(rows, list):
                    raise ValueError("Invalid response")
                matches.extend(row for row in rows if isinstance(row, dict) and row.get("provider_config_key") == integration_id and ((row.get("tags") or {}).get("end_user_id") or (row.get("end_user") or {}).get("id")) == user_id and isinstance(row.get("connection_id"), str))
                if len(rows) < 100:
                    break
            else:
                raise ValueError("Too many connection pages")
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise AppError("Could not check your cloud connection.", code="nango_connection_lookup_failed", status_code=502) from exc
    return max(matches, key=lambda row: row.get("created") or "", default=None)


@router.get("/google-drive/status")
def google_drive_status(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    connection = get_user_drive_connection(user.user_id)
    response.headers["Cache-Control"] = "no-store"
    errors = (connection or {}).get("errors") or []
    return {"connected": connection is not None, "needs_reauthorization": any(error.get("type") == "auth" for error in errors if isinstance(error, dict))}


@router.get("/onedrive/status")
def onedrive_status(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    connection = get_user_drive_connection(user.user_id, get_settings().nango_onedrive_integration_id)
    response.headers["Cache-Control"] = "no-store"
    errors = (connection or {}).get("errors") or []
    return {"connected": connection is not None, "needs_reauthorization": any(error.get("type") == "auth" for error in errors if isinstance(error, dict))}


@router.post("/onedrive/connect-session")
def start_onedrive_connection(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    settings = get_settings()
    if settings.environment != "development" or not settings.nango_secret_key_dev:
        raise AppError("OneDrive is not configured for this environment.", code="nango_not_configured", status_code=503)
    try:
        result = httpx.post("https://api.nango.dev/connect/sessions", headers={"Authorization": f"Bearer {settings.nango_secret_key_dev}"}, json={"allowed_integrations": [settings.nango_onedrive_integration_id], "tags": {"end_user_id": user.user_id}}, timeout=20, trust_env=False)
        result.raise_for_status()
        link = result.json()["data"]["connect_link"]
        parsed = urlparse(link)
        if parsed.scheme != "https" or parsed.hostname != "connect.nango.dev" or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError("Invalid Connect URL")
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise AppError("Could not start OneDrive authorization. Check that the OneDrive integration is configured in Nango.", code="nango_connect_failed", status_code=502) from exc
    response.headers["Cache-Control"] = "no-store"
    return {"connect_link": link}


def _onedrive_headers(user_id: str) -> dict[str, str]:
    settings = get_settings()
    connection = get_user_drive_connection(user_id, settings.nango_onedrive_integration_id)
    if not connection:
        raise AppError("Connect OneDrive first.", code="onedrive_not_connected", status_code=409)
    if any(e.get("type") == "auth" for e in (connection.get("errors") or []) if isinstance(e, dict)):
        raise AppError("Reconnect OneDrive to continue.", code="onedrive_reauthorization_required", status_code=401)
    return {"Authorization": f"Bearer {settings.nango_secret_key_dev}", "Provider-Config-Key": settings.nango_onedrive_integration_id, "Connection-Id": connection["connection_id"]}


def _onedrive_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9!._-]{1,256}", value) or value in (".", ".."):
        raise AppError("Invalid OneDrive item ID.", code="invalid_onedrive_id", status_code=400)
    return quote(value, safe="")


def _onedrive_proxy_base() -> str:
    account_type = get_settings().nango_onedrive_account_type
    if account_type == "personal":
        return "https://api.nango.dev/proxy/v1.0/drive/"
    if account_type == "business":
        return "https://api.nango.dev/proxy/v1.0/me/drive/"
    raise AppError("OneDrive account type must be personal or business.", code="onedrive_not_configured", status_code=503)


def _onedrive_json(path: str, headers: dict, params: dict | None = None) -> dict:
    try:
        result = httpx.get(_onedrive_proxy_base() + path, headers=headers, params=params, timeout=30, trust_env=False)
        result.raise_for_status()
        value = result.json()
        if not isinstance(value, dict):
            raise ValueError("Invalid response")
        return value
    except (httpx.HTTPError, ValueError) as exc:
        raise AppError("Could not read OneDrive. Check your connection and permissions.", code="onedrive_request_failed", status_code=502) from exc


def _onedrive_children(headers: dict, folder_id: str | None, page_token: str | None = None) -> tuple[list[dict], str | None]:
    path = "root/children" if folder_id is None else "items/" + _onedrive_id(folder_id) + "/children"
    params = {"$top": "100", "$select": "id,name,folder,file,size"}
    if page_token:
        params["$skipToken"] = page_token
    page = _onedrive_json(path, headers, params)
    items = page.get("value")
    if not isinstance(items, list):
        raise AppError("OneDrive returned an invalid file list.", code="onedrive_request_failed", status_code=502)
    next_link = page.get("@odata.nextLink")
    next_token = None
    if next_link:
        parsed = urlparse(next_link)
        query = {key.lower().lstrip("$"): value for key, value in parse_qs(parsed.query).items()}
        if parsed.scheme != "https" or parsed.hostname not in ("graph.microsoft.com", "api.onedrive.com") or not query.get("skiptoken"):
            raise AppError("OneDrive returned an invalid page link.", code="onedrive_request_failed", status_code=502)
        next_token = query["skiptoken"][0]
    return [item for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)], next_token


@router.get("/onedrive/files")
def list_onedrive_files(folder_id: str | None = Query(default=None, max_length=256), page_token: str | None = Query(default=None, max_length=4096), user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    items, token = _onedrive_children(_onedrive_headers(user.user_id), folder_id, page_token)
    return {"items": [{"id": item["id"], "name": item.get("name") or "Untitled", "is_folder": "folder" in item, "size": item.get("size")} for item in items], "next_page_token": token}


class ImportOneDrive(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=50)


@router.post("/onedrive/import")
def import_onedrive(payload: ImportOneDrive, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    headers = _onedrive_headers(user.user_id)
    pending = list(dict.fromkeys(payload.item_ids))
    seen: set[str] = set()
    files: list[dict] = []
    folder_count = 0
    imported_folder_id = None
    while pending:
        item_id = pending.pop()
        encoded = _onedrive_id(item_id)
        if item_id in seen:
            continue
        seen.add(item_id)
        if len(seen) > 150:
            raise AppError("Choose no more than 100 folders and 50 files at a time.", code="onedrive_selection_too_large", status_code=413)
        info = _onedrive_json("items/" + encoded, headers, {"$select": "id,name,size,file,folder"})
        if info.get("id") != item_id:
            raise AppError("A selected OneDrive item is unavailable.", code="onedrive_item_unavailable", status_code=404)
        if "folder" in info:
            folder_count += 1
            if len(payload.item_ids) == 1 and item_id == payload.item_ids[0]:
                imported_folder_id = _imported_folder(user.user_id, "onedrive", item_id, str(info.get("name") or "Untitled folder"))
            if folder_count > 100:
                raise AppError("Choose at most 100 folders at a time.", code="onedrive_selection_too_large", status_code=413)
            token = None
            page_count = 0
            while True:
                children, token = _onedrive_children(headers, item_id, token)
                pending.extend(child["id"] for child in children)
                page_count += 1
                if len(pending) + len(seen) > 150 or page_count > 100:
                    raise AppError("This folder has too many items. Choose a smaller folder.", code="onedrive_selection_too_large", status_code=413)
                if not token:
                    break
        elif "file" in info:
            files.append(info)
            if len(files) > 50:
                raise AppError("Choose at most 50 files at a time.", code="onedrive_selection_too_large", status_code=413)
        else:
            raise AppError("A selected item cannot be imported.", code="onedrive_unsupported_item", status_code=415)
    imported = skipped = 0
    failed = []
    for info in files:
        item_id = info["id"]
        try:
            if isinstance(info.get("size"), int) and info["size"] > MAX_UPLOAD_BYTES:
                raise AppError("File exceeds the 25 MB limit.", code="file_too_large", status_code=413)
            with get_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT id FROM saved_items WHERE user_id=%s AND metadata->>'nango_onedrive_file_id'=%s LIMIT 1", (user.user_id, item_id))
                existing = cur.fetchone()
                if existing:
                    if imported_folder_id: _attach_imported_item(user.user_id, imported_folder_id, str(existing["id"]))
                    skipped += 1
                    continue
            data = bytearray()
            with httpx.stream("GET", _onedrive_proxy_base() + "items/" + _onedrive_id(item_id) + "/content", headers=headers, timeout=60, trust_env=False, follow_redirects=False) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    parsed = urlparse(response.headers.get("location", ""))
                    host = parsed.hostname or ""
                    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443) or not any(host.endswith("." + suffix) for suffix in ("1drv.com", "sharepoint.com", "onedrive.com")):
                        raise AppError("OneDrive returned an unsafe download location.", code="onedrive_invalid_download", status_code=502)
                    with httpx.stream("GET", response.headers["location"], timeout=60, trust_env=False, follow_redirects=False) as download:
                        download.raise_for_status()
                        for chunk in download.iter_bytes():
                            data.extend(chunk)
                            if len(data) > MAX_UPLOAD_BYTES:
                                raise AppError("File exceeds the 25 MB limit.", code="file_too_large", status_code=413)
                else:
                    response.raise_for_status()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data) > MAX_UPLOAD_BYTES:
                            raise AppError("File exceeds the 25 MB limit.", code="file_too_large", status_code=413)
            name = str(info.get("name") or "Untitled").replace("/", "_").replace("\\", "_")[:240]
            saved = store_file(user.user_id, name, bytes(data), extra_metadata={"nango_onedrive_file_id": item_id, "source_provider": "onedrive"})
            if imported_folder_id: _attach_imported_item(user.user_id, imported_folder_id, saved["item_id"])
            imported += 1
        except AppError as exc:
            failed.append({"id": item_id, "reason": exc.message})
        except (httpx.HTTPError, ValueError):
            failed.append({"id": item_id, "reason": "OneDrive could not provide this file."})
    return {"imported": imported, "skipped": skipped, "failed": failed}


def _drive_headers(user_id: str) -> dict[str, str]:
    connection = get_user_drive_connection(user_id)
    if not connection:
        raise AppError("Connect Google Drive first.", code="drive_not_connected", status_code=409)
    if any(e.get("type") == "auth" for e in (connection.get("errors") or []) if isinstance(e, dict)):
        raise AppError("Reconnect Google Drive to continue.", code="drive_reauthorization_required", status_code=401)
    settings = get_settings()
    return {"Authorization": f"Bearer {settings.nango_secret_key_dev}", "Provider-Config-Key": settings.nango_google_drive_integration_id, "Connection-Id": connection["connection_id"]}


@router.post("/google-drive/picker-token")
def google_drive_picker_token(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    headers = _drive_headers(user.user_id)
    try:
        result = httpx.get(
            "https://api.nango.dev/connections/" + quote(headers["Connection-Id"], safe=""),
            headers={"Authorization": headers["Authorization"]},
            params={"provider_config_key": headers["Provider-Config-Key"]},
            timeout=20, trust_env=False,
        )
        result.raise_for_status()
        token = result.json()["credentials"]["access_token"]
        if not isinstance(token, str) or not token:
            raise ValueError("Missing access token")
        token_info = httpx.get("https://oauth2.googleapis.com/tokeninfo", headers={"Authorization": f"Bearer {token}"}, timeout=20, trust_env=False)
        token_info.raise_for_status()
        audience = token_info.json().get("aud", "")
        match = re.fullmatch(r"(\d+)-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", audience)
        if not match:
            raise ValueError("Google token has no usable OAuth client")
        project_number = match.group(1)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise AppError("Could not open Google Drive Picker. Reconnect your account and try again.", code="drive_picker_token_failed", status_code=502) from exc
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"access_token": token, "project_number": project_number}


def _drive_json(path: str, headers: dict[str, str], params: dict[str, str]) -> dict:
    try:
        response = httpx.get("https://api.nango.dev/proxy/drive/v3/" + path, headers=headers, params=params, timeout=30, trust_env=False)
        response.raise_for_status()
        value = response.json()
        if not isinstance(value, dict):
            raise ValueError("Invalid Drive response")
        return value
    except (httpx.HTTPError, ValueError) as exc:
        raise AppError("Google Drive could not return these files. Check your connection and access permissions.", code="drive_request_failed", status_code=502) from exc


@router.get("/google-drive/files")
def list_drive_files(page_token: str | None = Query(default=None, max_length=4096), user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    params = {"pageSize":"50", "fields":"nextPageToken,files(id,name,mimeType,size,modifiedTime,webViewLink)", "q":"trashed = false", "supportsAllDrives":"true", "includeItemsFromAllDrives":"true"}
    if page_token: params["pageToken"] = page_token
    value = _drive_json("files", _drive_headers(user.user_id), params)
    return {"items": [{"id": item.get("id"), "name": item.get("name") or "Untitled", "mime_type": item.get("mimeType"), "modified_at": item.get("modifiedTime"), "size": item.get("size")} for item in value.get("files", []) if isinstance(item, dict) and item.get("id")], "next_page_token": value.get("nextPageToken")}


class ImportDriveFiles(BaseModel):
    file_ids: list[str] = Field(max_length=50)
    folder_id: str | None = Field(default=None, max_length=256)


class ExpandDriveFolders(BaseModel):
    folder_ids: list[str] = Field(min_length=1, max_length=50)


@router.post("/google-drive/expand-folders")
def expand_drive_folders(payload: ExpandDriveFolders, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    headers = _drive_headers(user.user_id)
    pending = list(dict.fromkeys(payload.folder_ids))
    seen: set[str] = set()
    files: dict[str, dict] = {}
    while pending:
        folder_id = pending.pop()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", folder_id):
            raise AppError("Invalid folder ID.", code="invalid_folder_id", status_code=400)
        if folder_id in seen:
            continue
        seen.add(folder_id)
        if len(seen) > 100:
            raise AppError("Choose a folder with at most 100 subfolders.", code="too_many_folders", status_code=413)
        folder = _drive_json("files/" + folder_id, headers, {"fields": "id,mimeType", "supportsAllDrives": "true"})
        if folder.get("id") != folder_id or folder.get("mimeType") != "application/vnd.google-apps.folder":
            raise AppError("The selected folder is unavailable.", code="drive_folder_unavailable", status_code=404)
        page_token = None
        while True:
            params = {"pageSize": "100", "fields": "nextPageToken,files(id,name,mimeType)", "q": f"'{folder_id}' in parents and trashed = false", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
            if page_token:
                params["pageToken"] = page_token
            page = _drive_json("files", headers, params)
            for item in page.get("files", []):
                if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", item["id"]):
                    continue
                if item.get("mimeType") == "application/vnd.google-apps.folder":
                    pending.append(item["id"])
                else:
                    files[item["id"]] = {"id": item["id"], "name": item.get("name") or "Untitled"}
                    if len(files) > 50:
                        raise AppError("This selection has more than 50 accessible files. Choose a smaller folder.", code="too_many_files", status_code=413)
            page_token = page.get("nextPageToken")
            if not page_token:
                break
    return {"items": list(files.values())}


@router.post("/google-drive/import")
def import_drive_files(payload: ImportDriveFiles, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    headers = _drive_headers(user.user_id)
    folder_id = None
    if payload.folder_id:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", payload.folder_id):
            raise AppError("Invalid folder ID.", code="invalid_folder_id", status_code=400)
        info = _drive_json("files/" + payload.folder_id, headers, {"fields": "id,name,mimeType", "supportsAllDrives": "true"})
        if info.get("id") != payload.folder_id or info.get("mimeType") != "application/vnd.google-apps.folder":
            raise AppError("Folder unavailable.", code="drive_folder_unavailable", status_code=404)
        folder_id = _imported_folder(user.user_id, "google_drive", payload.folder_id, str(info.get("name") or "Untitled folder"))
    if not payload.file_ids and not folder_id:
        raise AppError("Choose a file or folder.", code="empty_selection", status_code=400)
    imported = 0
    skipped = 0
    failures = []
    for file_id in dict.fromkeys(payload.file_ids):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", file_id):
            failures.append({"id": file_id, "reason": "Invalid file ID."})
            continue
        try:
            with get_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT id FROM saved_items WHERE user_id=%s AND metadata->>'nango_drive_file_id'=%s LIMIT 1", (user.user_id,file_id))
                existing = cur.fetchone()
                if existing:
                    if folder_id: _attach_imported_item(user.user_id, folder_id, str(existing["id"]))
                    skipped += 1
                    continue
            info = _drive_json("files/" + file_id, headers, {"fields":"id,name,mimeType,size", "supportsAllDrives":"true"})
            if info.get("id") != file_id:
                raise AppError("File not available.", code="drive_file_unavailable", status_code=404)
            name = str(info.get("name") or "Untitled").replace("/", "_").replace("\\", "_")[:240]
            mime = str(info.get("mimeType") or "")
            exports = {"application/vnd.google-apps.document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"), "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"), "application/vnd.google-apps.presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx")}
            if mime in exports:
                export_mime, extension = exports[mime]
                if not name.lower().endswith(extension): name += extension
                path = f"files/{file_id}/export"
                params = {"mimeType": export_mime}
            elif mime.startswith("application/vnd.google-apps."):
                raise AppError("This Google file type cannot be imported yet.", code="unsupported_file", status_code=415)
            else:
                path = f"files/{file_id}"
                params = {"alt":"media", "supportsAllDrives":"true"}
            data = bytearray()
            with httpx.stream("GET", "https://api.nango.dev/proxy/drive/v3/" + path, headers=headers, params=params, timeout=60, trust_env=False) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_UPLOAD_BYTES:
                        raise AppError("File exceeds the 25 MB limit.", code="file_too_large", status_code=413)
            saved = store_file(user.user_id, name, bytes(data), extra_metadata={"nango_drive_file_id":file_id, "source_provider":"google_drive"})
            if folder_id: _attach_imported_item(user.user_id, folder_id, saved["item_id"])
            imported += 1
        except AppError as exc:
            failures.append({"id":file_id,"reason":exc.message})
        except (httpx.HTTPError, ValueError):
            failures.append({"id":file_id,"reason":"Google Drive could not provide this file."})
    return {"imported":imported,"skipped":skipped,"failed":failures}


@router.post("/google-drive/connect-session")
def start_google_drive_connection(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    settings = get_settings()
    if settings.environment != "development" or not settings.nango_secret_key_dev:
        raise AppError("Google Drive is not configured for this environment.", code="nango_not_configured", status_code=503)
    # Nango creates a short-lived Connect session scoped to this integration and user.
    # https://nango.dev/blog/how-to-build-ai-agent-integrations-using-the-nango-management-mcp
    try:
        result = httpx.post(
            "https://api.nango.dev/connect/sessions",
            headers={"Authorization": f"Bearer {settings.nango_secret_key_dev}"},
            json={"allowed_integrations": [settings.nango_google_drive_integration_id], "tags": {"end_user_id": user.user_id}},
            timeout=20,
            trust_env=False,
        )
        result.raise_for_status()
        link = result.json()["data"]["connect_link"]
        parsed = urlparse(link)
        if parsed.scheme != "https" or parsed.hostname != "connect.nango.dev" or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError("Invalid Connect URL")
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise AppError("Could not start Google Drive authorization. Please try again.", code="nango_connect_failed", status_code=502) from exc
    response.headers["Cache-Control"] = "no-store"
    return {"connect_link": link}
