"""Direct Google Drive manual import endpoints."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
import re

import httpx
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.db import get_connection
from app.core.logging import get_logger
from app.api.routes.uploads import store_file
from app.services.upload_formats import MAX_UPLOAD_BYTES
from app.services.sync_schema import sync_schema_ready
from app.services import connections as connections_service, provider_oauth, provider_resources

router = APIRouter(prefix="/connections", tags=["connections"])
logger = get_logger(__name__)
import_cancel_check: ContextVar = ContextVar("drive_import_cancel_check", default=None)


def _direct_available(provider: str) -> bool:
    settings = get_settings()
    return provider == "google_drive" and bool(settings.google_oauth_client_id and settings.google_oauth_client_secret
                                               and settings.google_oauth_redirect_uri and settings.provider_token_encryption_key)


def _direct_account(user_id: str, provider: str) -> dict | None:
    if not _direct_available(provider):
        return None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT id,status FROM connected_accounts WHERE user_id=%s AND provider=%s
                       AND metadata->>'direct_connection'='true'
                       ORDER BY (status='connected') DESC,updated_at DESC LIMIT 1""", (user_id, provider))
        return cur.fetchone()


def _direct_headers(user_id: str, account: dict) -> dict[str, str]:
    with get_connection() as conn:
        _, token = provider_resources._account_and_token(conn, connection_id=account["id"], user_id=user_id)
        conn.commit()
    return {"Authorization": f"Bearer {token}"}


def _imported_folder(user_id: str, provider: str, external_id: str, name: str) -> str:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO provider_imported_folders (user_id,provider,external_id,name)
                       VALUES (%s,%s,%s,%s) ON CONFLICT (user_id,provider,external_id)
                       DO UPDATE SET name=EXCLUDED.name, updated_at=now() RETURNING id""", (user_id, provider, external_id, name))
        folder_id = str(cur.fetchone()["id"])
        conn.commit()
        return folder_id


def _attach_imported_item(user_id: str, folder_id: str, item_id: str, picked_individually: bool = False) -> None:
    """Put an item in an imported folder. Picked-on-its-own files still show as single cards in Recents."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO imported_folder_items(folder_id,item_id,picked_individually)
                       SELECT f.id,i.id,%s FROM provider_imported_folders f JOIN saved_items i ON i.user_id=f.user_id
                       WHERE f.id=%s AND i.id=%s AND f.user_id=%s ON CONFLICT DO NOTHING""", (picked_individually, folder_id, item_id, user_id))
        conn.commit()

@router.get("/google-drive/status")
def google_drive_status(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    account = _direct_account(user.user_id, "google_drive")
    response.headers["Cache-Control"] = "no-store"
    result = {"connected": bool(account and account["status"] == "connected"), "needs_reauthorization": bool(account and account["status"] == "error"), "direct": True}
    if account:
        result["connection_id"] = str(account["id"])
        if account["status"] == "connected":
            headers = _direct_headers(user.user_id, account)
            try:
                check = httpx.get("https://oauth2.googleapis.com/tokeninfo", headers=headers, timeout=10, trust_env=False)
                if check.status_code in (400, 401, 403):
                    result["connected"] = False
                    result["needs_reauthorization"] = True
                    return result
                check.raise_for_status()
            except httpx.HTTPError as exc:
                raise AppError("Could not verify Google Drive right now.", code="provider_unavailable", status_code=503) from exc
            with get_connection() as conn:
                credentials = connections_service.get_provider_credentials_for_user(conn, connection_id=account["id"], user_id=user.user_id)
            scopes = credentials.get("scope", "").split()
            result["folder_access"] = any(scope in scopes for scope in ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive"))
    return result


def _drive_headers(user_id: str) -> dict[str, str]:
    account = _direct_account(user_id, "google_drive")
    if not account:
        raise AppError("Connect Google Drive first.", code="drive_not_connected", status_code=409)
    return _direct_headers(user_id, account)


@router.post("/google-drive/picker-token")
def google_drive_picker_token(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    headers = _drive_headers(user.user_id)
    token = headers["Authorization"].removeprefix("Bearer ")
    try:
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
        response = httpx.get("https://www.googleapis.com/drive/v3/" + path, headers=headers, params=params, timeout=30, trust_env=False)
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
    # Files the user picked on their own (their folder was looked up), not a whole-folder import.
    picked_individually: bool = False


class ExpandDriveFolders(BaseModel):
    folder_ids: list[str] = Field(min_length=1, max_length=50)


@router.post("/google-drive/expand-folders")
def expand_drive_folders(payload: ExpandDriveFolders, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    account = _direct_account(user.user_id, "google_drive")
    if not account:
        raise AppError("Connect Google Drive first.", code="drive_not_connected", status_code=409)
    with get_connection() as conn:
        credentials = connections_service.get_provider_credentials_for_user(conn, connection_id=account["id"], user_id=user.user_id)
    scopes = credentials.get("scope", "").split()
    if not any(scope in scopes for scope in ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive")):
        raise AppError("Reconnect Google Drive and allow read access to import folder contents.", code="drive_folder_permission_required", status_code=403)
    headers = _drive_headers(user.user_id)
    pending = list(dict.fromkeys(payload.folder_ids))
    seen: set[str] = set()
    files: dict[str, dict] = {}
    while pending:
        check = import_cancel_check.get()
        if check:
            check()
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
            if check:
                check()
            params = {"pageSize": "100", "fields": "nextPageToken,files(id,name,mimeType,size)", "q": f"'{folder_id}' in parents and trashed = false", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
            if page_token:
                params["pageToken"] = page_token
            page = _drive_json("files", headers, params)
            for item in page.get("files", []):
                if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", item["id"]):
                    continue
                if item.get("mimeType") == "application/vnd.google-apps.folder":
                    pending.append(item["id"])
                else:
                    files[item["id"]] = {"id": item["id"], "name": item.get("name") or "Untitled", "mime_type": item.get("mimeType"), "size": int(item["size"]) if str(item.get("size") or "").isdigit() else None}
                    if len(files) > 2000:
                        raise AppError("This folder contains more than 2,000 accessible files. Choose a smaller folder.", code="too_many_files", status_code=413)
            page_token = page.get("nextPageToken")
            if not page_token:
                break
    return {"items": list(files.values())}


def drive_parent_folder(file_id: str, user: AuthenticatedUser) -> str | None:
    """The Drive folder a picked file lives in, so it lands in that imported folder. None for files at the
    top of My Drive / a shared drive, or when the folder can't be read (the file then stays standalone)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", file_id):
        return None
    try:
        headers = _drive_headers(user.user_id)
        parents = _drive_json("files/" + file_id, headers, {"fields": "parents", "supportsAllDrives": "true"}).get("parents") or []
        if not parents or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", str(parents[0])):
            return None
        folder = _drive_json("files/" + parents[0], headers, {"fields": "id,mimeType,parents", "supportsAllDrives": "true"})
    except AppError:
        return None
    # Drive roots have no parents of their own; only real folders become imported folders.
    if folder.get("mimeType") != "application/vnd.google-apps.folder" or not folder.get("parents"):
        return None
    return str(folder["id"])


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
    def import_one(file_id: str) -> tuple[str, dict | None]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", file_id):
            return ("failed", {"id": file_id, "reason": "Invalid file ID."})
        try:
            with get_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT id FROM saved_items WHERE user_id=%s AND metadata->>'google_drive_file_id'=%s LIMIT 1", (user.user_id,file_id))
                existing = cur.fetchone()
                if existing:
                    if folder_id: _attach_imported_item(user.user_id, folder_id, str(existing["id"]), payload.picked_individually)
                    return ("skipped", None)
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
            base = "https://www.googleapis.com/drive/v3/"
            with httpx.stream("GET", base + path, headers=headers, params=params, timeout=60, trust_env=False) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_UPLOAD_BYTES:
                        raise AppError("File exceeds the 25 MB limit.", code="file_too_large", status_code=413)
            saved = store_file(user.user_id, name, bytes(data), extra_metadata={"google_drive_file_id":file_id, "source_provider":"google_drive"})
            if folder_id: _attach_imported_item(user.user_id, folder_id, saved["item_id"], payload.picked_individually)
            try:  # Bookkeeping only: never fail an import that already succeeded.
                with get_connection() as conn, conn.cursor() as cur:
                    if sync_schema_ready(conn):
                        cur.execute("UPDATE import_suggestions SET status='imported',updated_at=now() WHERE user_id=%s AND provider='google_drive' AND external_id=%s AND status='pending'", (user.user_id, file_id))
                        conn.commit()
            except Exception:
                logger.warning("drive_suggestion_mark_failed", file_id=file_id)
            return ("imported", None)
        except AppError as exc:
            return ("failed", {"id":file_id,"reason":exc.message})
        except (httpx.HTTPError, ValueError):
            return ("failed", {"id":file_id,"reason":"Google Drive could not provide this file."})
        except Exception:
            logger.exception("google_drive_import_file_failed", file_id=file_id)
            return ("failed", {"id": file_id, "reason": "Could not save this file. Try importing it again."})

    file_ids = list(dict.fromkeys(payload.file_ids))
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(import_one, file_ids))
    failures = [failure for status, failure in results if status == "failed"]
    return {"imported": sum(status == "imported" for status, _ in results), "skipped": sum(status == "skipped" for status, _ in results), "failed": failures}


@router.post("/google-drive/connect-session")
def start_google_drive_connection(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    with get_connection() as conn:
        link = provider_oauth.begin_oauth(conn, provider="google_drive", user_id=user.user_id)
        conn.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"connect_link": link}
