"""Manual, user-scoped Notion imports."""
from __future__ import annotations

import json
import time
from contextvars import ContextVar, copy_context
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from uuid import UUID

import httpx
import psycopg
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import AppError
from app.services import connections as connections_service, notion_oauth
from app.services.sync_schema import sync_schema_ready

router = APIRouter(tags=["notion"])
import_cancel_check: ContextVar = ContextVar("notion_import_cancel_check", default=None)
import_progress: ContextVar = ContextVar("notion_import_progress", default=None)
_http_client = httpx.Client(timeout=30, trust_env=False)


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
    check = import_cancel_check.get()
    if check:
        check()
    try:
        refreshed = False
        for attempt in range(5):
            response = _http_client.request(method, "https://api.notion.com/v1/" + path, headers=dict(headers), json=body, params=params)
            if isinstance(headers, _DirectHeaders) and response.status_code == 401 and not refreshed:
                rejected_token = headers["Authorization"].removeprefix("Bearer ")
                with get_connection() as conn:
                    token = notion_oauth.refresh(conn, connection_id=headers.connection_id, user_id=headers.user_id, rejected_token=rejected_token)
                    conn.commit()
                headers["Authorization"] = f"Bearer {token}"
                refreshed = True
                continue
            if response.status_code not in (429, 502, 503, 529) or attempt == 4:
                break
            try:
                delay = max(0.5, float(response.headers.get("Retry-After", "1")))
            except ValueError:
                delay = 1
            # Sleep in slices so a cancelled import stops while rate-limited.
            deadline = time.monotonic() + min(delay, 30)
            while time.monotonic() < deadline:
                if check:
                    check()
                time.sleep(min(0.5, max(0, deadline - time.monotonic())))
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


def _snapshot(headers: dict, page_id: str, parent: str | None, seen: set[str], *, include_children: bool = True) -> tuple[list[dict], list[str]]:
    return _walk(headers, [(_id(page_id), parent, None)], seen, strict_roots=True, include_children=include_children)


def _walk(headers: dict, roots: list[tuple[str, str | None, dict | None]], seen: set[str], *, strict_roots: bool, include_children: bool = True) -> tuple[list[dict], list[str]]:
    """Fetch pages in bounded parallel waves, preserving parent-before-child order.

    Each root/child may carry its page object already (database rows, child_page blocks),
    which saves one Notion request per page.
    """
    def fetch_page(page_id: str, parent: str | None, page: dict | None):
        if page is None:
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
                    # A child page's only property is its title, which the block already carries.
                    children.append((child_id, {"title": [{"plain_text": str(data.get("title") or "")}],
                                                "url": "https://www.notion.so/" + child_id.replace("-", "")}))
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

        snapshot = {"id": page_id, "parent": parent, "title": _title(page), "url": url, "blocks": blocks, "properties": _properties(page),
                    "version": page.get("last_edited_time") if isinstance(page.get("last_edited_time"), str) else None}
        source = page.get("parent") if isinstance(page.get("parent"), dict) else {}
        if parent is None and source.get("database_id"):
            snapshot["database_id"] = source["database_id"]
        if parent is None and source.get("page_id"):
            snapshot["parent_page_id"] = str(source["page_id"])
        return snapshot, children, warnings

    frontier = roots
    snapshots, warnings = [], []
    with ThreadPoolExecutor(max_workers=3) as executor:
        while frontier:
            current = []
            for child_id, parent_id, page in frontier:
                if child_id in seen:
                    continue
                if len(seen) >= 500:
                    raise AppError("This import contains more than 500 pages. Select a smaller page or database.", code="notion_import_too_large", status_code=400)
                seen.add(child_id)
                current.append((child_id, parent_id, page))
            futures = [executor.submit(copy_context().run, fetch_page, *entry) for entry in current]
            frontier = []
            for (child_id, parent_id, _), future in zip(current, futures):
                try:
                    snapshot, children, child_warnings = future.result()
                except AppError as exc:
                    if exc.code == "notion_import_too_large" or (parent_id is None and strict_roots):
                        raise
                    warnings.append("A child page could not be refreshed; any saved copy was kept." if parent_id
                                    else "A database entry could not be refreshed; any saved copy was kept.")
                    continue
                snapshots.append(snapshot)
                warnings.extend(child_warnings)
                if include_children:
                    frontier.extend((child, child_id, page) for child, page in children)
                notify = import_progress.get()
                if notify:
                    notify(len(snapshots))
    return snapshots, warnings


def _block_text(blocks: list[dict]) -> str:
    parts = []
    for block in blocks:
        parts.append("".join(part["text"] for part in block.get("rich_text", [])))
        parts.append(_block_text(block.get("children", [])))
    return "\n".join(part for part in parts if part)


def _save(user_id: str, snapshots: list[dict], warnings: list[str], database: dict | None = None, *, include_children: bool = True) -> tuple[int, int]:
    """Save snapshots; returns (pages saved, of which already in Contexo and only refreshed)."""
    with get_connection() as conn, conn.cursor() as cur:
        # Overlapping parent/child selections write the same rows; transaction-scoped so it is safe behind a pooler.
        # New key: older session locks on "notion-import:" may still be leaked on pooler backends.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("notion-save:" + user_id,))
        folder_id = None
        if database:
            cur.execute("""INSERT INTO provider_imported_folders(user_id,provider,external_id,name) VALUES (%s,'notion',%s,%s)
                        ON CONFLICT(user_id,provider,external_id) DO UPDATE SET name=EXCLUDED.name,updated_at=now() RETURNING id""", (user_id, database["id"], database["title"]))
            folder_id = cur.fetchone()["id"]
        # Parents too, so a page can be linked under a parent saved in an earlier import.
        lookup = [page["id"] for page in snapshots] + [page["parent"] for page in snapshots if page.get("parent")]
        cur.execute("SELECT notion_id,item_id FROM notion_imported_pages WHERE user_id=%s AND notion_id=ANY(%s::text[])", (user_id, lookup))
        existing = {row["notion_id"]: row["item_id"] for row in cur.fetchall()}
        # Batched statements: one pipelined round trip per statement instead of several per page.
        texts = {}
        for page in snapshots:
            body = _block_text(page["blocks"])
            texts[page["id"]] = (body, (body + " " + " ".join(page["properties"].values()))[:20000])
        ids = {page["id"]: existing[page["id"]] for page in snapshots if page["id"] in existing}
        if ids:
            cur.executemany("""UPDATE saved_items SET title=%s,source_url=%s,extracted_text=%s,indexed_text=%s,updated_at=now(),activity_at=now() WHERE id=%s AND user_id=%s""",
                            [(page["title"], page["url"], *texts[page["id"]], ids[page["id"]], user_id) for page in snapshots if page["id"] in ids])
        new = [page for page in snapshots if page["id"] not in ids]
        if new:
            cur.executemany("""INSERT INTO saved_items(user_id,category_id,content_type,title,source_url,source_domain,source_section,extracted_text,indexed_text,metadata,activity_at)
                            VALUES (%s,'texts','text',%s,%s,'notion.so','others',%s,%s,'{}'::jsonb,now()) RETURNING id""",
                            [(user_id, page["title"], page["url"], *texts[page["id"]]) for page in new], returning=True)
            for page in new:
                ids[page["id"]] = cur.fetchone()["id"]
                cur.nextset()
        note = " ".join(dict.fromkeys(warnings)) or None
        cur.executemany("""INSERT INTO notion_imported_pages(item_id,user_id,notion_id,parent_item_id,blocks,properties,warning)
                        VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s) ON CONFLICT(user_id,notion_id) DO UPDATE SET
                        parent_item_id=COALESCE(EXCLUDED.parent_item_id, notion_imported_pages.parent_item_id),blocks=EXCLUDED.blocks,properties=EXCLUDED.properties,warning=EXCLUDED.warning""",
                        [(ids[page["id"]], user_id, page["id"], ids.get(page["parent"]) or existing.get(page["parent"]), json.dumps(page["blocks"]), json.dumps(page["properties"]), note) for page in snapshots])
        if sync_schema_ready(conn):
            try:
                with conn.transaction():  # savepoint: bookkeeping must never block the import
                    # Remember Notion's edit marker so later edits can be offered as updates; clear any update now applied.
                    cur.executemany("UPDATE notion_imported_pages SET source_version=%s WHERE user_id=%s AND notion_id=%s",
                                    [(page.get("version"), user_id, page["id"]) for page in snapshots])
                    cur.execute("""UPDATE import_suggestions SET status='imported',updated_at=now() WHERE user_id=%s AND provider='notion'
                                   AND status='pending' AND external_id=ANY(%s::text[])""", (user_id, [page["id"] for page in snapshots]))
            except psycopg.Error:
                pass
        if folder_id:
            cur.executemany("INSERT INTO imported_folder_items(folder_id,item_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                            [(folder_id, ids[page["id"]]) for page in snapshots if page["parent"] is None])
        # Never delete previously imported children or database entries when they
        # disappear from Notion's accessible results; tell the reader instead.
        # A page-only import did not look at children, so it must not flag them.
        if ids and include_children:
            cur.execute("""UPDATE notion_imported_pages SET warning=%s WHERE user_id=%s
                        AND (parent_item_id=ANY(%s) OR item_id=ANY(%s)) AND NOT (item_id=ANY(%s))""",
                        ("This page was unavailable during the latest refresh; the saved copy was kept.", user_id, list(ids.values()), list(ids.values()), list(ids.values())))
        # Only a whole-database import knows which entries vanished; a single entry must not flag its siblings.
        if folder_id and not database.get("partial"):
            cur.execute("""UPDATE notion_imported_pages SET warning=%s WHERE user_id=%s
                        AND item_id IN (SELECT item_id FROM imported_folder_items WHERE folder_id=%s)
                        AND NOT (item_id=ANY(%s::uuid[]))""",
                        ("This page was unavailable during the latest refresh; the saved copy was kept.", user_id, folder_id, list(ids.values())))
        conn.commit()
    return len(snapshots), sum(1 for page in snapshots if page["id"] in existing)


@router.get("/connections/notion/status")
def notion_status(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    account = _direct_account(user.user_id)
    response.headers["Cache-Control"] = "no-store"
    result = {"connected": bool(account and account["status"] == "connected"), "needs_reauthorization": bool(account and account["status"] == "error"), "direct": True}
    if account:
        result["connection_id"] = str(account["id"])
        if account["status"] == "connected":
            try:
                _request(_headers(user.user_id), "POST", "search", body={"page_size": 1})
            except AppError as exc:
                if exc.status_code in (401, 403):
                    result["connected"] = False
                    result["needs_reauthorization"] = True
                else:
                    raise
    return result


@router.post("/connections/notion/connect-session")
def notion_connect(response: Response, popup: bool = False, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn:
        link = notion_oauth.begin(conn, user_id=user.user_id, popup=popup)
        conn.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"connect_link": link}


def _is_imported(user_id: str, notion_id: str) -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM notion_imported_pages WHERE user_id=%s AND notion_id=%s", (user_id, notion_id))
        return cur.fetchone() is not None


def _place_under_parent(headers: dict, user_id: str, snapshots: list[dict]) -> None:
    """Keep a single subpage in its place: link it under its parent page, first saving any
    ancestors not yet in Contexo (each page only, not their other subpages)."""
    if not snapshots or snapshots[0].get("parent"):
        return
    parent_id = snapshots[0].get("parent_page_id")
    chain: list[dict] = []
    for _ in range(10):
        if not parent_id or _is_imported(user_id, parent_id):
            break
        try:
            ancestor = _snapshot(headers, parent_id, None, set(), include_children=False)[0][0]
        except AppError:
            parent_id = None  # parent not shared with Contexo: the page stays standalone
            break
        chain.append(ancestor)
        parent_id = ancestor.get("parent_page_id")
    chain.reverse()  # top-down, so each parent is saved before its child
    for index, page in enumerate(chain):
        page["parent"] = chain[index - 1]["id"] if index else parent_id
    if chain:
        _save(user_id, chain, [], include_children=False)
    snapshots[0]["parent"] = chain[-1]["id"] if chain else parent_id


def _mark_imported(user_id: str, items: list[dict]) -> list[dict]:
    """Flag pages/databases already in Contexo so the picker can show them as "In Contexo"."""
    ids = [item["id"] for item in items]
    if not ids:
        return items
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT notion_id AS id FROM notion_imported_pages WHERE user_id=%s AND notion_id=ANY(%s::text[])
                       UNION SELECT external_id FROM provider_imported_folders WHERE user_id=%s AND provider='notion' AND external_id=ANY(%s::text[])""",
                    (user_id, ids, user_id, ids))
        imported = {row["id"] for row in cur.fetchall()}
    return [{**item, "imported": item["id"] in imported} for item in items]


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
            parent_id = (parent.get("page_id") or parent.get("database_id")) if row["object"] == "page" and isinstance(parent, dict) else None
            items.append({"id": item_id, "type": "database" if row["object"] in ("data_source", "database") else "page", "title": _title(row), "parent_id": _id(parent_id) if parent_id else None})
        except AppError:
            continue
    unique = list({(i["type"], i["id"]): i for i in items}.values())
    return {"items": _mark_imported(user.user_id, unique), "next_cursor": result.get("next_cursor") if result.get("has_more") else None}


def _database_rows(headers: dict, database_id: str) -> tuple[dict, list[dict]]:
    db = _request(headers, "GET", f"databases/{database_id}")
    sources = db.get("data_sources")
    if sources is None:
        query_paths = [f"databases/{database_id}/query"]
    elif isinstance(sources, list):
        query_paths = [f"data_sources/{_id(source.get('id'))}/query" for source in sources]
    else:
        raise AppError("Notion did not return this database's data sources.", code="notion_invalid_response", status_code=502)
    return db, [row for path in query_paths for row in _pages(headers, path, "POST") if row.get("object") == "page"]


def child_pages(headers: dict, page_id: str) -> list[dict]:
    """Subpages and child databases directly under a page. They can sit inside columns or toggles,
    so those are searched too, but a subpage itself is never descended into."""
    items: list[dict] = []
    def scan(block_id: str, depth: int) -> None:
        for block in _pages(headers, f"blocks/{_id(block_id)}/children"):
            kind = block.get("type")
            data = block.get(kind) if isinstance(block.get(kind), dict) else {}
            if kind in ("child_page", "child_database"):
                items.append({"id": _id(block["id"]), "type": "page" if kind == "child_page" else "database",
                              "title": str(data.get("title") or "Untitled")[:500], "parent_id": page_id})
            elif block.get("has_children") and depth < 3:
                scan(block["id"], depth + 1)
    scan(page_id, 0)
    return items


@router.get("/connections/notion/children")
def notion_children(id: str = Query(max_length=64), type: str = Query(pattern="^(page|database)$"), user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    """List what sits directly inside a page or database so single entries can be picked."""
    headers = _headers(user.user_id)
    parent_id = _id(id)
    if type == "database":
        _, rows = _database_rows(headers, parent_id)
        items = [{"id": _id(row["id"]), "type": "page", "title": _title(row), "parent_id": parent_id} for row in rows]
    else:
        items = child_pages(headers, parent_id)
    return {"items": _mark_imported(user.user_id, items)}


class Selection(BaseModel):
    id: str
    type: str = Field(pattern="^(page|database)$")
    include_children: bool = True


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
                db, raw_rows = _database_rows(headers, external_id)
                database = {"id": external_id, "title": _title(db)}
                rows = []
                for row in raw_rows:
                    try:
                        rows.append((_id(row.get("id")), None, row))
                    except AppError:
                        warnings.append("A database entry could not be refreshed; any saved copy was kept.")
                # Query rows are full page objects, so all entries are fetched in parallel without re-reading each page.
                snapshots, row_warnings = _walk(headers, rows, seen, strict_roots=False)
                warnings.extend(row_warnings)
            else:
                snapshots, warnings = _snapshot(headers, external_id, None, seen, include_children=selection.include_children)
                # An entry picked from inside a database is saved into that database's folder, not on its own.
                parent_db = snapshots[0].get("database_id") if snapshots else None
                if parent_db:
                    try:
                        database = {"id": _id(parent_db), "title": _title(_request(headers, "GET", f"databases/{_id(parent_db)}")), "partial": True}
                    except AppError as exc:
                        if exc.code in ("notion_import_too_large",):
                            raise
                        database = None  # Database not shared with Contexo: keep the entry standalone.
                else:
                    _place_under_parent(headers, user.user_id, snapshots)
            count, refreshed = _save(user.user_id, snapshots, warnings, database, include_children=selection.include_children)
            results.append({"id": selection.id, "ok": True, "count": count - refreshed, "refreshed": refreshed, "warnings": list(dict.fromkeys(warnings))})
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
        cur.execute("""SELECT i.id,i.title,i.source_url,n.blocks,n.properties,n.warning,p.id AS parent_id,p.title AS parent_title
                       FROM notion_imported_pages n JOIN saved_items i ON i.id=n.item_id
                       LEFT JOIN saved_items p ON p.id=n.parent_item_id AND p.user_id=n.user_id
                       WHERE n.item_id=%s AND n.user_id=%s AND i.user_id=%s""", (_id(item_id), user.user_id, user.user_id))
        row = cur.fetchone()
        if not row:
            raise AppError("Notion page not found.", code="not_found", status_code=404)
        cur.execute("""SELECT i.id,i.title,n.notion_id,left(i.extracted_text, 240) AS snippet,i.created_at FROM notion_imported_pages n JOIN saved_items i ON i.id=n.item_id
                       WHERE n.parent_item_id=%s AND n.user_id=%s AND i.user_id=%s ORDER BY i.title""", (row["id"], user.user_id, user.user_id))
        children = [{"id": str(child["id"]), "title": child["title"], "notion_id": str(child["notion_id"]), "snippet": child["snippet"] or "", "created_at": child["created_at"].isoformat()} for child in cur.fetchall()]
        parent = {"id": str(row["parent_id"]), "title": row["parent_title"] or "Untitled"} if row["parent_id"] else None
        # Full chain of parent pages, top-level first, for the breadcrumb (Texts > SHEEMA > RUQ).
        cur.execute("""WITH RECURSIVE chain AS (
                           SELECT n.parent_item_id AS id, 1 AS depth FROM notion_imported_pages n WHERE n.item_id=%s AND n.user_id=%s
                           UNION ALL
                           SELECT n.parent_item_id, c.depth + 1 FROM chain c JOIN notion_imported_pages n ON n.item_id=c.id AND n.user_id=%s
                           WHERE c.depth < 20)
                       SELECT i.id, i.title FROM chain c JOIN saved_items i ON i.id=c.id AND i.user_id=%s ORDER BY c.depth DESC""",
                    (row["id"], user.user_id, user.user_id, user.user_id))
        ancestors = [{"id": str(item["id"]), "title": item["title"] or "Untitled"} for item in cur.fetchall()]
        page = {key: value for key, value in row.items() if key not in ("parent_id", "parent_title")}
        return {**page, "id": str(row["id"]), "children": children, "parent": parent, "ancestors": ancestors}
