"""Manual, user-scoped Notion imports."""
from __future__ import annotations

import json
import time
from urllib.parse import urlparse
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import AppError
from app.services import connections as connections_service, notion_oauth

router = APIRouter(tags=["notion"])


class _DirectHeaders(dict):
    """Headers plus local-only ownership information for token rotation."""
    def __init__(self, token: str, *, user_id: str, connection_id: UUID):
        super().__init__({"Authorization": f"Bearer {token}", "Notion-Version": "2025-09-03"})
        self.user_id = user_id
        self.connection_id = connection_id


def _direct_account(user_id: str) -> dict | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT c.id,c.status FROM connected_accounts c WHERE c.user_id=%s AND c.provider='notion'
                       AND (c.metadata->>'direct_connection'='true' OR EXISTS
                           (SELECT 1 FROM connected_account_secrets s WHERE s.connected_account_id=c.id))
                       ORDER BY (c.status='connected') DESC,c.updated_at DESC LIMIT 1""", (user_id,))
        return cur.fetchone()


def _id(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise AppError("Invalid Notion item ID.", code="invalid_notion_id", status_code=400) from exc


def _headers(user_id: str) -> dict:
    direct = _direct_account(user_id)
    if not direct:
        raise AppError("Connect Notion first.", code="notion_not_connected", status_code=409)
    if direct["status"] != "connected":
        raise AppError("Reconnect Notion to continue.", code="notion_reauthorization_required", status_code=401)
    with get_connection() as conn:
        credentials = connections_service.get_provider_credentials_for_user(conn, connection_id=direct["id"], user_id=user_id)
    return _DirectHeaders(credentials["access_token"], user_id=user_id, connection_id=direct["id"])


def _request(headers: dict, method: str, path: str, *, body: dict | None = None, params: dict | None = None) -> dict:
    try:
        refreshed = False
        for attempt in range(3):
            response = httpx.request(method, "https://api.notion.com/v1/" + path, headers=dict(headers), json=body, params=params, timeout=30, trust_env=False)
            if isinstance(headers, _DirectHeaders) and response.status_code == 401 and not refreshed:
                rejected_token = headers["Authorization"].removeprefix("Bearer ")
                with get_connection() as conn:
                    token = notion_oauth.refresh(conn, connection_id=headers.connection_id, user_id=headers.user_id, rejected_token=rejected_token)
                    conn.commit()
                headers["Authorization"] = f"Bearer {token}"
                refreshed = True
                continue
            if response.status_code != 429 or attempt == 2:
                break
            try:
                delay = min(2, max(0, int(response.headers.get("Retry-After", "1"))))
            except ValueError:
                delay = 1
            time.sleep(delay)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Invalid response")
        return result
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise AppError("Could not read this Notion content. Check its permissions and try again.", code="notion_request_failed", status_code=502) from exc


def _pages(headers: dict, path: str, method: str = "GET", body: dict | None = None) -> list[dict]:
    output, cursor = [], None
    while True:
        args = {"page_size": 100}
        if cursor:
            args["start_cursor"] = cursor
        result = _request(headers, method, path, body={**(body or {}), **args} if method == "POST" else None, params=args if method == "GET" else None)
        rows = result.get("results")
        if not isinstance(rows, list):
            raise AppError("Notion returned an invalid result.", code="notion_invalid_response", status_code=502)
        output.extend(row for row in rows if isinstance(row, dict))
        if len(output) > 5000:
            raise AppError("This import is too large. Select a smaller page or database.", code="notion_import_too_large", status_code=400)
        if not result.get("has_more"):
            return output
        next_cursor = result.get("next_cursor")
        if not next_cursor or next_cursor == cursor:
            raise AppError("Notion returned an invalid page cursor.", code="notion_invalid_response", status_code=502)
        cursor = next_cursor


def _plain(rich: object) -> str:
    if not isinstance(rich, list):
        return ""
    return "".join(str(part.get("plain_text") or "") for part in rich if isinstance(part, dict)).replace("\x00", "")


def _title(obj: dict) -> str:
    if isinstance(obj.get("title"), list):
        return _plain(obj["title"])[:500] or "Untitled"
    for prop in (obj.get("properties") or {}).values():
        if isinstance(prop, dict) and prop.get("type") == "title":
            return _plain(prop.get("title"))[:500] or "Untitled"
    return "Untitled"


def _safe_rich(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    out = []
    for part in value:
        if not isinstance(part, dict):
            continue
        href = part.get("href")
        if not isinstance(href, str) or urlparse(href).scheme not in ("http", "https"):
            href = None
        annotations = part.get("annotations") if isinstance(part.get("annotations"), dict) else {}
        out.append({"text": str(part.get("plain_text") or "").replace("\x00", ""), "href": href,
                    "bold": bool(annotations.get("bold")), "italic": bool(annotations.get("italic")),
                    "strikethrough": bool(annotations.get("strikethrough")), "underline": bool(annotations.get("underline")), "code": bool(annotations.get("code"))})
    return out


def _properties(page: dict) -> dict:
    result = {}
    for name, prop in (page.get("properties") or {}).items():
        if not isinstance(prop, dict):
            continue
        kind = prop.get("type")
        value = prop.get(kind) if isinstance(kind, str) else None
        if kind in ("title", "rich_text"):
            text = _plain(value)
        elif kind == "multi_select" and isinstance(value, list):
            text = ", ".join(str(v.get("name", "")) for v in value if isinstance(v, dict))
        elif kind in ("select", "status") and isinstance(value, dict):
            text = str(value.get("name") or "")
        elif kind == "date" and isinstance(value, dict):
            text = " – ".join(str(v) for v in (value.get("start"), value.get("end")) if v)
        elif isinstance(value, (str, int, float, bool)):
            text = str(value)
        else:
            continue
        if text:
            result[str(name).replace("\x00", "")[:500]] = text.replace("\x00", "")[:10000]
    return result


def _snapshot(headers: dict, page_id: str, parent: str | None, seen: set[str]) -> tuple[list[dict], list[str]]:
    page_id = _id(page_id)
    if page_id in seen:
        return [], []
    if len(seen) >= 500:
        raise AppError("This import contains more than 500 pages. Select a smaller page or database.", code="notion_import_too_large", status_code=400)
    seen.add(page_id)
    page = _request(headers, "GET", f"pages/{page_id}")
    warnings = []
    children = []

    def blocks_for(block_id: str, depth: int = 0) -> list[dict]:
        if depth > 30:
            raise AppError("This page is nested too deeply to import.", code="notion_import_too_large", status_code=400)
        result = []
        for block in _pages(headers, f"blocks/{_id(block_id)}/children"):
            kind = block.get("type", "unsupported")
            data = block.get(kind) if isinstance(block.get(kind), dict) else {}
            if kind == "child_page":
                child_id = _id(block["id"])
                children.append(child_id)
                result.append({"type": "child_page", "notion_id": child_id, "rich_text": []})
                continue
            if kind == "child_database":
                warnings.append("A child database was not imported; select it separately from Connections.")
                continue
            rich = _safe_rich(data.get("rich_text") or data.get("caption"))
            entry = {"type": kind, "rich_text": rich}
            if kind == "to_do":
                entry["checked"] = bool(data.get("checked"))
            if kind in ("image", "file", "pdf", "video", "audio", "embed", "bookmark"):
                entry["attachment"] = True
            if block.get("has_children"):
                entry["children"] = blocks_for(block["id"], depth + 1)
            result.append(entry)
        return result

    blocks = blocks_for(page_id)
    url = page.get("url") if isinstance(page.get("url"), str) else None
    if url and urlparse(url).scheme != "https":
        url = None
    snapshots = [{"id": page_id, "parent": parent, "title": _title(page), "url": url, "blocks": blocks, "properties": _properties(page)}]
    for child in children:
        try:
            sub, child_warnings = _snapshot(headers, child, page_id, seen)
            snapshots.extend(sub)
            warnings.extend(child_warnings)
        except AppError as exc:
            if exc.code == "notion_import_too_large":
                raise
            warnings.append("A child page could not be refreshed; any saved copy was kept.")
    return snapshots, warnings


def _block_text(blocks: list[dict]) -> str:
    parts = []
    for block in blocks:
        parts.append("".join(part["text"] for part in block.get("rich_text", [])))
        parts.append(_block_text(block.get("children", [])))
    return "\n".join(part for part in parts if part)


def _save(user_id: str, snapshots: list[dict], warnings: list[str], database: dict | None = None) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        folder_id = None
        if database:
            cur.execute("""INSERT INTO imported_folders(user_id,provider,external_id,name) VALUES (%s,'notion',%s,%s)
                        ON CONFLICT(user_id,provider,external_id) DO UPDATE SET name=EXCLUDED.name,updated_at=now() RETURNING id""", (user_id, database["id"], database["title"]))
            folder_id = cur.fetchone()["id"]
        ids = {}
        for page in snapshots:
            cur.execute("SELECT item_id FROM notion_imported_pages WHERE user_id=%s AND notion_id=%s", (user_id, page["id"]))
            old = cur.fetchone()
            body = _block_text(page["blocks"])
            if old:
                item_id = old["item_id"]
                cur.execute("""UPDATE saved_items SET title=%s,source_url=%s,extracted_text=%s,indexed_text=%s,updated_at=now(),activity_at=now() WHERE id=%s AND user_id=%s""", (page["title"], page["url"], body, (body + " " + " ".join(page["properties"].values()))[:20000], item_id, user_id))
            else:
                cur.execute("""INSERT INTO saved_items(user_id,category_id,content_type,title,source_url,source_domain,source_section,extracted_text,indexed_text,metadata,activity_at)
                            VALUES (%s,'texts','text',%s,%s,'notion.so','others',%s,%s,'{}'::jsonb,now()) RETURNING id""", (user_id, page["title"], page["url"], body, (body + " " + " ".join(page["properties"].values()))[:20000]))
                item_id = cur.fetchone()["id"]
            ids[page["id"]] = item_id
            cur.execute("""INSERT INTO notion_imported_pages(item_id,user_id,notion_id,parent_item_id,blocks,properties,warning)
                        VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s) ON CONFLICT(user_id,notion_id) DO UPDATE SET
                        parent_item_id=COALESCE(EXCLUDED.parent_item_id, notion_imported_pages.parent_item_id),blocks=EXCLUDED.blocks,properties=EXCLUDED.properties,warning=EXCLUDED.warning""",
                        (item_id, user_id, page["id"], ids.get(page["parent"]), json.dumps(page["blocks"]), json.dumps(page["properties"]), " ".join(dict.fromkeys(warnings)) or None))
            if folder_id and page["parent"] is None:
                cur.execute("INSERT INTO imported_folder_items(folder_id,item_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (folder_id, item_id))
        # Never delete previously imported children or database entries when they
        # disappear from Notion's accessible results; tell the reader instead.
        if ids:
            cur.execute("""UPDATE notion_imported_pages SET warning=%s WHERE user_id=%s
                        AND (parent_item_id=ANY(%s) OR item_id=ANY(%s)) AND NOT (item_id=ANY(%s))""",
                        ("This page was unavailable during the latest refresh; the saved copy was kept.", user_id, list(ids.values()), list(ids.values()), list(ids.values())))
        if folder_id:
            cur.execute("""UPDATE notion_imported_pages SET warning=%s WHERE user_id=%s
                        AND item_id IN (SELECT item_id FROM imported_folder_items WHERE folder_id=%s)
                        AND NOT (item_id=ANY(%s::uuid[]))""",
                        ("This page was unavailable during the latest refresh; the saved copy was kept.", user_id, folder_id, list(ids.values())))
        conn.commit()
    return len(snapshots)


@router.get("/connections/notion/status")
def notion_status(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    account = _direct_account(user.user_id)
    response.headers["Cache-Control"] = "no-store"
    result = {"connected": bool(account and account["status"] == "connected"), "needs_reauthorization": bool(account and account["status"] == "error"), "direct": True}
    if account:
        result["connection_id"] = str(account["id"])
    return result


@router.post("/connections/notion/connect-session")
def notion_connect(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn:
        link = notion_oauth.begin(conn, user_id=user.user_id)
        conn.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"connect_link": link}


@router.get("/connections/notion/items")
def notion_items(query: str = Query(default="", max_length=200), cursor: str | None = Query(default=None, max_length=500), user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    body = {"page_size": 100, "query": query}
    if cursor:
        body["start_cursor"] = cursor
    result = _request(_headers(user.user_id), "POST", "search", body=body)
    items = []
    for row in result.get("results", []):
        if not isinstance(row, dict) or row.get("object") not in ("page", "database", "data_source"):
            continue
        try:
            item_id = _id(row.get("id"))
            if row["object"] == "data_source":
                item_id = _id((row.get("parent") or {}).get("database_id"))
            parent = row.get("parent") or {}
            parent_id = parent.get("page_id") if isinstance(parent, dict) else None
            items.append({"id": item_id, "type": "database" if row["object"] in ("data_source", "database") else "page", "title": _title(row), "parent_id": _id(parent_id) if parent_id else None})
        except AppError:
            continue
    return {"items": list({(i["type"], i["id"]): i for i in items}.values()), "next_cursor": result.get("next_cursor") if result.get("has_more") else None}


class Selection(BaseModel):
    id: str
    type: str = Field(pattern="^(page|database)$")


class ImportRequest(BaseModel):
    items: list[Selection] = Field(min_length=1, max_length=50)


@router.post("/connections/notion/import")
def notion_import(payload: ImportRequest, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    headers = _headers(user.user_id)
    results = []
    for selection in payload.items:
        try:
            external_id = _id(selection.id)
            seen: set[str] = set()
            snapshots, warnings = [], []
            database = None
            if selection.type == "database":
                db = _request(headers, "GET", f"databases/{external_id}")
                database = {"id": external_id, "title": _title(db)}
                sources = db.get("data_sources")
                if sources is None:
                    query_paths = [f"databases/{external_id}/query"]
                elif isinstance(sources, list):
                    query_paths = [f"data_sources/{_id(source.get('id'))}/query" for source in sources]
                else:
                    raise AppError("Notion did not return this database's data sources.", code="notion_invalid_response", status_code=502)
                for path in query_paths:
                    for row in _pages(headers, path, "POST"):
                        if row.get("object") != "page":
                            continue
                        try:
                            pages, page_warnings = _snapshot(headers, row["id"], None, seen)
                            snapshots.extend(pages)
                            warnings.extend(page_warnings)
                        except AppError as exc:
                            if exc.code == "notion_import_too_large":
                                raise
                            warnings.append("A database entry could not be refreshed; any saved copy was kept.")
            else:
                snapshots, warnings = _snapshot(headers, external_id, None, seen)
            count = _save(user.user_id, snapshots, warnings, database)
            results.append({"id": selection.id, "ok": True, "count": count, "warnings": list(dict.fromkeys(warnings))})
        except AppError as exc:
            # A failed refresh must leave the snapshot intact, but make its state visible.
            try:
                with get_connection() as conn, conn.cursor() as cur:
                    cur.execute("UPDATE notion_imported_pages SET warning=%s WHERE user_id=%s AND notion_id=%s", ("This page could not be refreshed; the saved copy was kept.", user.user_id, _id(selection.id)))
                    conn.commit()
            except AppError:
                pass
            results.append({"id": selection.id, "ok": False, "error": exc.message})
    return {"results": results}


@router.get("/notion/pages/{item_id}")
def notion_page(item_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT i.id,i.title,i.source_url,n.blocks,n.properties,n.warning FROM notion_imported_pages n
                       JOIN saved_items i ON i.id=n.item_id WHERE n.item_id=%s AND n.user_id=%s AND i.user_id=%s""", (_id(item_id), user.user_id, user.user_id))
        row = cur.fetchone()
        if not row:
            raise AppError("Notion page not found.", code="not_found", status_code=404)
        cur.execute("""SELECT i.id,i.title,n.notion_id FROM notion_imported_pages n JOIN saved_items i ON i.id=n.item_id
                       WHERE n.parent_item_id=%s AND n.user_id=%s AND i.user_id=%s ORDER BY i.title""", (row["id"], user.user_id, user.user_id))
        children = [{"id": str(child["id"]), "title": child["title"], "notion_id": str(child["notion_id"])} for child in cur.fetchall()]
        return {**row, "id": str(row["id"]), "children": children}
