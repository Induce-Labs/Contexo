"""Find new and updated files/pages in what the user already imported, and keep them as suggestions.

Nothing is imported here: the user picks suggestions to import or ignore. Rules:
- new files/pages are suggested; edited Notion pages are suggested as updates
- items the user removed in Contexo, or ignored, are never suggested again
- deleting something in Drive/Notion never deletes it from Contexo
"""
from __future__ import annotations

import threading
import time
from typing import Any
from uuid import UUID

from app.core.auth import AuthenticatedUser
from app.core.config import get_settings
from app.core.db import get_connection, get_worker_connection, reset_auth_subject, set_auth_subject
from app.core.errors import AppError
from app.core.logging import get_logger

logger = get_logger(__name__)

DRIVE_EVERY = 30 * 60  # background check intervals (seconds); also checked on open and by "Check now"
NOTION_EVERY = 60 * 60
MAX_PAGE_CHECKS = 120  # Notion requests per page-tree check (Notion allows ~3 per second)


# ---------- pure comparison ----------

GOOGLE_EXPORTS = {"application/vnd.google-apps.document", "application/vnd.google-apps.spreadsheet", "application/vnd.google-apps.presentation"}


def importable_drive_file(name: str, mime: str | None, size: int | None) -> bool:
    """Only suggest files Contexo can actually import, so impossible ones don't nag forever."""
    from pathlib import PurePath
    from app.services.upload_formats import FORMATS, MAX_UPLOAD_BYTES
    if mime in GOOGLE_EXPORTS:
        return True  # converted to Office files on import
    if mime and mime.startswith("application/vnd.google-apps."):
        return False
    if size is not None and size > MAX_UPLOAD_BYTES:
        return False
    return PurePath(name).suffix.lower() in FORMATS

def diff_entries(found: list[dict], known: dict[str, tuple[Any, str | None]]) -> list[tuple[str, dict, Any]]:
    """Compare what the source has with what Contexo holds.

    found: [{"id", "title", "version"}]; known: {external_id: (item_id, stored_version)}.
    Returns (change, entry, item_id): "new" for anything not in Contexo, "updated" when both
    versions are known and differ. A missing stored version is a baseline, not an update.
    """
    changes = []
    for entry in found:
        held = known.get(entry["id"])
        if held is None:
            changes.append(("new", entry, None))
            continue
        item_id, stored = held
        if stored and entry.get("version") and stored != entry["version"]:
            changes.append(("updated", entry, item_id))
    return changes


# ---------- storage ----------

def _record(cur, user_id: str, provider: str, change: str, entry: dict, kind: str, *,
            folder_id: UUID | None = None, parent_item_id: UUID | None = None, item_id: Any = None) -> None:
    cur.execute(
        """INSERT INTO import_suggestions(user_id,provider,change,external_id,kind,title,folder_id,parent_item_id,item_id,source_version)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (user_id,provider,external_id,change) DO UPDATE SET
             title=EXCLUDED.title,
             folder_id=COALESCE(EXCLUDED.folder_id, import_suggestions.folder_id),
             parent_item_id=COALESCE(EXCLUDED.parent_item_id, import_suggestions.parent_item_id),
             item_id=COALESCE(EXCLUDED.item_id, import_suggestions.item_id),
             -- Ignored / removed-by-user stays that way; an ignored update comes back only for a newer edit.
             status=CASE WHEN import_suggestions.status='ignored'
                              AND (EXCLUDED.change='new' OR import_suggestions.source_version IS NOT DISTINCT FROM EXCLUDED.source_version)
                         THEN 'ignored'
                         -- Already sent to import: stays done while it runs; a failed import is re-offered after the job.
                         WHEN import_suggestions.status='imported' AND EXCLUDED.change='new' THEN 'imported'
                         ELSE 'pending' END,
             source_version=EXCLUDED.source_version,
             updated_at=now()""",
        (user_id, provider, change, entry["id"], kind, (entry.get("title") or "")[:500],
         folder_id, parent_item_id, item_id, entry.get("version")))


def _skip_existing(cur, user_id: str, provider: str, kind: str, entries: list[dict], *, folder_id=None, parent_item_id=None) -> None:
    """Baseline: whatever was already there but not imported was skipped on purpose. Remember it as
    ignored (quietly) so only things added afterwards are ever suggested."""
    if not entries:
        return
    cur.executemany(
        """INSERT INTO import_suggestions(user_id,provider,change,external_id,kind,title,folder_id,parent_item_id,status)
           VALUES (%s,%s,'new',%s,%s,%s,%s,%s,'ignored')
           ON CONFLICT (user_id,provider,external_id,change) DO UPDATE SET status='ignored',updated_at=now()
           WHERE import_suggestions.status='pending'""",
        [(user_id, provider, entry["id"], kind, (entry.get("title") or "")[:500], folder_id, parent_item_id) for entry in entries])


def _apply_diff(cur, user_id: str, provider: str, kind: str, changes: list, *, baselined: bool, folder_id=None, parent_item_id=None) -> None:
    """Record suggestions; on the first (baseline) check, new items are skips, not suggestions."""
    if not baselined:
        _skip_existing(cur, user_id, provider, kind, [entry for change, entry, _ in changes if change == "new"],
                       folder_id=folder_id, parent_item_id=parent_item_id)
        changes = [change for change in changes if change[0] != "new"]
    for change, entry, item_id in changes:
        _record(cur, user_id, provider, change, entry, kind, folder_id=folder_id, parent_item_id=parent_item_id, item_id=item_id)


def _drop_vanished(cur, user_id: str, provider: str, found_ids: list[str], *, folder_id=None, parent_item_id=None) -> None:
    """Pending suggestions for things no longer in the source (deleted/unshared) disappear."""
    scope, value = ("folder_id", folder_id) if folder_id else ("parent_item_id", parent_item_id)
    cur.execute(f"DELETE FROM import_suggestions WHERE user_id=%s AND provider=%s AND status='pending' AND {scope}=%s AND NOT (external_id=ANY(%s::text[]))",
                (user_id, provider, value, found_ids))


def _notion_known(cur, user_id: str, ids: list[str]) -> dict[str, tuple[Any, str | None]]:
    cur.execute("SELECT notion_id,item_id,source_version FROM notion_imported_pages WHERE user_id=%s AND notion_id=ANY(%s::text[])", (user_id, ids))
    return {row["notion_id"]: (row["item_id"], row["source_version"]) for row in cur.fetchall()}


def _set_baselines(cur, user_id: str, found: list[dict], known: dict[str, tuple[Any, str | None]]) -> None:
    """First time a saved page is checked, remember its current version so later edits are noticed."""
    rows = [(entry["version"], user_id, entry["id"]) for entry in found
            if entry.get("version") and entry["id"] in known and not known[entry["id"]][1]]
    if rows:
        cur.executemany("UPDATE notion_imported_pages SET source_version=%s WHERE user_id=%s AND notion_id=%s AND source_version IS NULL", rows)


# ---------- Notion ----------

def check_notion_database(user_id: str, folder: dict) -> None:
    from app.api.routes import notion
    headers = notion._headers(user_id)
    _, rows = notion._database_rows(headers, notion._id(folder["external_id"]))
    found = [{"id": notion._id(row["id"]), "title": notion._title(row), "version": row.get("last_edited_time")} for row in rows]
    with get_connection() as conn, conn.cursor() as cur:
        known = _notion_known(cur, user_id, [entry["id"] for entry in found])
        _set_baselines(cur, user_id, found, known)
        _apply_diff(cur, user_id, "notion", "page", diff_entries(found, known), baselined=bool(folder.get("sync_baselined")), folder_id=folder["id"])
        _drop_vanished(cur, user_id, "notion", [entry["id"] for entry in found], folder_id=folder["id"])
        cur.execute("UPDATE provider_imported_folders SET sync_baselined=true WHERE id=%s", (folder["id"],))
        conn.commit()


def check_notion_page(user_id: str, item_id: UUID) -> None:
    """A saved page and everything under it: new subpages, and edits to pages already saved."""
    from app.api.routes import notion
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT notion_id,sync_baselined FROM notion_imported_pages WHERE user_id=%s AND item_id=%s", (user_id, item_id))
        row = cur.fetchone()
    if not row:
        return
    headers = notion._headers(user_id)
    root = row["notion_id"]
    tree: list[dict] = []
    frontier, seen, budget = [root], {root}, MAX_PAGE_CHECKS
    while frontier and budget > 0:
        page_id = frontier.pop(0)
        budget -= 1
        try:
            children = notion.child_pages(headers, page_id)
        except AppError:
            continue
        for child in children:
            if child["type"] == "page" and child["id"] not in seen:
                seen.add(child["id"])
                tree.append({"id": child["id"], "title": child["title"], "version": None})
                frontier.append(child["id"])
    # The page itself plus everything found under it. Versions come from page records, which only
    # exist for pages already saved (one request each); new subpages need none.
    entries = [{"id": root, "title": "", "version": None}] + tree
    with get_connection() as conn, conn.cursor() as cur:
        known = _notion_known(cur, user_id, [entry["id"] for entry in entries])
    for entry in entries:
        if entry["id"] in known and budget > 0:
            budget -= 1
            try:
                page = notion._request(headers, "GET", f"pages/{entry['id']}")
                entry["version"] = page.get("last_edited_time")
                entry["title"] = entry["title"] or notion._title(page)
            except AppError:
                pass
    with get_connection() as conn, conn.cursor() as cur:
        _set_baselines(cur, user_id, entries, known)
        _apply_diff(cur, user_id, "notion", "page", diff_entries(entries, known), baselined=bool(row["sync_baselined"]), parent_item_id=item_id)
        _drop_vanished(cur, user_id, "notion", [entry["id"] for entry in entries], parent_item_id=item_id)
        cur.execute("UPDATE notion_imported_pages SET sync_baselined=true WHERE user_id=%s AND item_id=%s", (user_id, item_id))
        conn.commit()


# ---------- Google Drive ----------

def _drive_changed(user_id: str, account: dict, headers: dict) -> bool:
    """Ask Drive's change feed whether anything changed since last time (one request when quiet).
    The resume marker is Google's token, stored on the connection; it is not a timestamp."""
    from app.api.routes import cloud_imports
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT metadata->>'drive_changes_token' AS token FROM connected_accounts WHERE id=%s", (account["id"],))
        token = (cur.fetchone() or {}).get("token")
    changed = token is None  # first run: no marker yet, so do a full comparison once
    if token is None:
        token = cloud_imports._drive_json("changes/startPageToken", headers, {"supportsAllDrives": "true"}).get("startPageToken")
    else:
        page_token = token
        while page_token:
            page = cloud_imports._drive_json("changes", headers, {"pageToken": page_token, "pageSize": "1000", "fields": "nextPageToken,newStartPageToken,changes(fileId)",
                                                                  "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"})
            changed = changed or bool(page.get("changes"))
            token = page.get("newStartPageToken") or token
            page_token = page.get("nextPageToken")
    if token:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("UPDATE connected_accounts SET metadata = metadata || jsonb_build_object('drive_changes_token', %s::text) WHERE id=%s", (token, account["id"]))
            conn.commit()
    return changed


def check_drive(user_id: str, folder_id: UUID | None = None) -> None:
    """New files in imported Drive folders. With no folder given, the change feed skips the work when nothing changed."""
    from app.api.routes import cloud_imports
    account = cloud_imports._direct_account(user_id, "google_drive")
    if not account or account["status"] != "connected":
        return
    headers = cloud_imports._drive_headers(user_id)
    if folder_id is None and not _drive_changed(user_id, account, headers):
        return
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,external_id,sync_baselined FROM provider_imported_folders WHERE user_id=%s AND provider='google_drive'" + (" AND id=%s" if folder_id else ""),
                    (user_id, folder_id) if folder_id else (user_id,))
        folders = cur.fetchall()
    user = AuthenticatedUser(user_id=user_id, email=None, name=None, claims={})
    for folder in folders:
        try:
            files = cloud_imports.expand_drive_folders(cloud_imports.ExpandDriveFolders(folder_ids=[folder["external_id"]]), user)["items"]
        except AppError as exc:
            logger.warning("drive_sync_folder_skipped", code=exc.code)
            continue
        found = [{"id": item["id"], "title": item.get("name") or "Untitled", "version": None} for item in files
                 if importable_drive_file(item.get("name") or "", item.get("mime_type"), item.get("size"))]
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT metadata->>'google_drive_file_id' AS fid, id FROM saved_items WHERE user_id=%s AND metadata->>'google_drive_file_id'=ANY(%s::text[])",
                        (user_id, [entry["id"] for entry in found]))
            known = {row["fid"]: (row["id"], None) for row in cur.fetchall()}
            _apply_diff(cur, user_id, "google_drive", "file", diff_entries(found, known), baselined=bool(folder["sync_baselined"]), folder_id=folder["id"])
            _drop_vanished(cur, user_id, "google_drive", [entry["id"] for entry in found], folder_id=folder["id"])
            cur.execute("UPDATE provider_imported_folders SET sync_baselined=true WHERE id=%s", (folder["id"],))
            conn.commit()


# ---------- entry points ----------

def check(user_id: str, *, folder_id: UUID | None = None, item_id: UUID | None = None, include_pages: bool = False) -> None:
    """One folder/database, one page tree, or everything (databases always; page trees only when asked)."""
    with get_connection() as conn, conn.cursor() as cur:
        if folder_id:
            cur.execute("SELECT id,provider,external_id,sync_baselined FROM provider_imported_folders WHERE user_id=%s AND id=%s", (user_id, folder_id))
        else:
            cur.execute("SELECT id,provider,external_id,sync_baselined FROM provider_imported_folders WHERE user_id=%s AND provider='notion'", (user_id,))
        folders = cur.fetchall()
        pages = []
        if include_pages and not folder_id and not item_id:
            cur.execute("""SELECT n.item_id FROM notion_imported_pages n WHERE n.user_id=%s AND n.parent_item_id IS NULL
                           AND NOT EXISTS (SELECT 1 FROM imported_folder_items fi WHERE fi.item_id=n.item_id)""", (user_id,))
            pages = [row["item_id"] for row in cur.fetchall()]
    if item_id:
        pages = [item_id]
    for folder in folders:
        try:
            if folder["provider"] == "notion":
                check_notion_database(user_id, folder)
            elif folder_id:
                check_drive(user_id, folder["id"])
        except AppError as exc:
            logger.warning("sync_check_folder_failed", provider=folder["provider"], code=exc.code)
    for page in pages:
        try:
            check_notion_page(user_id, page)
        except AppError as exc:
            logger.warning("sync_check_page_failed", code=exc.code)
    if not folder_id and not item_id:
        try:
            check_drive(user_id)
        except AppError as exc:
            logger.warning("sync_check_drive_failed", code=exc.code)


def list_updates(user_id: str) -> list[dict]:
    """Pending suggestions grouped by where they belong, for the bell and the Connections cards.
    Notion: only edited pages (new ones are offered in the Notion picker). Drive: new files too."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT s.provider, s.folder_id, s.parent_item_id, COALESCE(f.name, i.title, 'Untitled') AS name,
                              count(*) FILTER (WHERE s.change='new')::int AS new_count,
                              count(*) FILTER (WHERE s.change='updated')::int AS updated_count, max(s.updated_at) AS latest
                       FROM import_suggestions s
                       LEFT JOIN provider_imported_folders f ON f.id=s.folder_id AND f.user_id=s.user_id
                       LEFT JOIN saved_items i ON i.id=s.parent_item_id AND i.user_id=s.user_id
                       WHERE s.user_id=%s AND s.status='pending' AND (s.folder_id IS NOT NULL OR s.parent_item_id IS NOT NULL)
                         -- New Notion pages already show in the Notion picker ("N new"); notify only when text changed.
                         AND NOT (s.provider='notion' AND s.change='new')
                       GROUP BY s.provider, s.folder_id, s.parent_item_id, f.name, i.title ORDER BY latest DESC""", (user_id,))
        return [{"provider": row["provider"], "target": "folder" if row["folder_id"] else "page",
                 "id": str(row["folder_id"] or row["parent_item_id"]), "name": row["name"],
                 "new_count": row["new_count"], "updated_count": row["updated_count"]} for row in cur.fetchall()]


def suggestions_for(user_id: str, *, folder_id: UUID | None = None, item_id: UUID | None = None) -> dict:
    """Pending suggestions in one folder/page, plus what is already in Contexo there (shown ticked)."""
    with get_connection() as conn, conn.cursor() as cur:
        scope, value = ("folder_id", folder_id) if folder_id else ("parent_item_id", item_id)
        cur.execute(f"SELECT id,provider,change,title,kind FROM import_suggestions WHERE user_id=%s AND status='pending' AND {scope}=%s ORDER BY change, title",
                    (user_id, value))
        pending = [{**row, "id": str(row["id"])} for row in cur.fetchall()]
        if folder_id:
            cur.execute("""SELECT i.title FROM imported_folder_items fi JOIN saved_items i ON i.id=fi.item_id
                           WHERE fi.folder_id=%s AND i.user_id=%s ORDER BY i.title""", (folder_id, user_id))
        else:
            cur.execute("""WITH RECURSIVE tree AS (SELECT item_id FROM notion_imported_pages WHERE parent_item_id=%s AND user_id=%s
                             UNION SELECT n.item_id FROM notion_imported_pages n JOIN tree t ON n.parent_item_id=t.item_id WHERE n.user_id=%s)
                           SELECT i.title FROM tree t JOIN saved_items i ON i.id=t.item_id ORDER BY i.title""", (item_id, user_id, user_id))
        in_contexo = [row["title"] or "Untitled" for row in cur.fetchall()]
    return {"pending": pending, "in_contexo": in_contexo}


def apply(user_id: str, import_ids: list[UUID], ignore_ids: list[UUID]) -> dict:
    """Queue imports/refreshes for the chosen suggestions and remember the ignored ones."""
    from app.api.routes import import_jobs
    jobs: dict[str, list[dict]] = {}
    with get_connection() as conn, conn.cursor() as cur:
        if ignore_ids:
            cur.execute("UPDATE import_suggestions SET status='ignored',updated_at=now() WHERE user_id=%s AND status='pending' AND id=ANY(%s)", (user_id, ignore_ids))
        if import_ids:
            cur.execute("""SELECT s.id,s.provider,s.change,s.external_id,s.title,f.external_id AS folder_external_id
                           FROM import_suggestions s LEFT JOIN provider_imported_folders f ON f.id=s.folder_id
                           WHERE s.user_id=%s AND s.status='pending' AND s.id=ANY(%s)""", (user_id, import_ids))
            for row in cur.fetchall():
                if row["provider"] == "notion":
                    # New pages come with their subpages; an update refreshes just that page.
                    jobs.setdefault("notion", []).append({"id": row["external_id"], "type": "page", "name": row["title"], "include_children": row["change"] == "new"})
                else:
                    # Picked from the panel: lands in its folder but still shows singly in Recents.
                    jobs.setdefault("google_drive", []).append({"id": row["external_id"], "type": "file", "name": row["title"], "folder_id": row["folder_external_id"], "picked": True})
            # Marked now so the bell clears; a failed import is suggested again on the next check.
            cur.execute("UPDATE import_suggestions SET status='imported',updated_at=now() WHERE user_id=%s AND status='pending' AND id=ANY(%s)", (user_id, import_ids))
        conn.commit()
    queued = 0
    for provider, items in jobs.items():
        for start in range(0, len(items), 50):
            import_jobs.enqueue(user_id, provider, items[start:start + 50])
            queued += len(items[start:start + 50])
    return {"queued": queued, "ignored": len(ignore_ids)}


def baseline_after_import(user_id: str, provider: str, items: list[dict]) -> None:
    """Right after an import, record its starting point, so only things added later are suggested."""
    with get_connection() as conn, conn.cursor() as cur:
        folders, pages = [], []
        for item in items:
            if provider == "google_drive" and item.get("type") == "folder" or provider == "notion" and item.get("type") == "database":
                cur.execute("SELECT id FROM provider_imported_folders WHERE user_id=%s AND provider=%s AND external_id=%s", (user_id, provider, item["id"]))
                folders += [row["id"] for row in cur.fetchall()]
            elif provider == "google_drive" and item.get("type") == "file" and item.get("folder_id"):
                # Files picked from a folder: the rest of that folder becomes the skipped starting point.
                cur.execute("SELECT id FROM provider_imported_folders WHERE user_id=%s AND provider='google_drive' AND external_id=%s AND NOT sync_baselined", (user_id, item["folder_id"]))
                folders += [row["id"] for row in cur.fetchall() if row["id"] not in folders]
            elif provider == "notion" and item.get("type") == "page":
                cur.execute("SELECT item_id FROM notion_imported_pages WHERE user_id=%s AND notion_id=%s", (user_id, item["id"]))
                pages += [row["item_id"] for row in cur.fetchall()]
    for folder_id in folders:
        check(user_id, folder_id=folder_id)
    for item_id in pages:
        check(user_id, item_id=item_id)
    # Things the user picked are never "skipped". Any that didn't make it into Contexo (e.g. storage was
    # down) are offered again so they can be retried, instead of staying marked done or ignored.
    picked = [item["id"] for item in items if item.get("type") in ("file", "page")]
    if picked:
        with get_connection() as conn, conn.cursor() as cur:
            if provider == "google_drive":
                cur.execute("SELECT metadata->>'google_drive_file_id' AS id FROM saved_items WHERE user_id=%s AND metadata->>'google_drive_file_id'=ANY(%s::text[])", (user_id, picked))
            else:
                cur.execute("SELECT notion_id AS id FROM notion_imported_pages WHERE user_id=%s AND notion_id=ANY(%s::text[])", (user_id, picked))
            arrived = {row["id"] for row in cur.fetchall()}
            missing = [external_id for external_id in picked if external_id not in arrived]
            if missing:
                cur.execute("""UPDATE import_suggestions SET status='pending',updated_at=now() WHERE user_id=%s AND provider=%s
                               AND change='new' AND status IN ('imported','ignored') AND external_id=ANY(%s::text[])""", (user_id, provider, missing))
            conn.commit()


# ---------- background ----------

_last_run: dict[tuple[str, str], float] = {}  # in memory only: when this process last checked each user/provider


def _tick() -> None:
    settings = get_settings()
    if settings.rls_enabled and settings.is_staging and settings.hosted_new_accounts:
        with get_worker_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT user_id, provider FROM connected_accounts WHERE status='connected' AND provider IN ('notion','google_drive')")
            accounts = cur.fetchall()
    elif settings.rls_enabled and settings.is_staging:
        accounts = []
        for subject in settings.staging_subjects:
            token = set_auth_subject(subject)
            try:
                with get_connection() as conn, conn.cursor() as cur:
                    cur.execute("SELECT DISTINCT user_id, provider FROM connected_accounts WHERE status='connected' AND provider IN ('notion','google_drive')")
                    accounts.extend(cur.fetchall())
            finally:
                reset_auth_subject(token)
    else:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT user_id, provider FROM connected_accounts WHERE status='connected' AND provider IN ('notion','google_drive')")
            accounts = cur.fetchall()
    now = time.monotonic()
    if settings.worker_dispatch_mode == "event":
        # A disconnected account must not look overdue forever to seconds_until_next_check.
        for key in set(_last_run) - {(account["user_id"], account["provider"]) for account in accounts}:
            del _last_run[key]
    for account in accounts:
        key = (account["user_id"], account["provider"])
        every = NOTION_EVERY if account["provider"] == "notion" else DRIVE_EVERY
        if now - _last_run.get(key, -every) < every:
            continue
        _last_run[key] = now
        token = set_auth_subject(account["user_id"])
        try:
            if account["provider"] == "notion":
                check(account["user_id"])  # databases only; page trees are checked when opened
            else:
                check_drive(account["user_id"])
        except Exception:
            logger.exception("sync_background_check_failed", provider=account["provider"])
        finally:
            reset_auth_subject(token)


def tick_and_wait() -> bool:
    """Event mode: one scheduled pass. The per-account intervals above are unchanged."""
    _tick()
    return False


def seconds_until_next_check() -> float | None:
    now = time.monotonic()
    waits = [at + (NOTION_EVERY if provider == "notion" else DRIVE_EVERY) - now
             for (_, provider), at in list(_last_run.items())]
    return max(min(waits), 60) if waits else None


def start_background_sync() -> threading.Event:
    stop = threading.Event()
    def loop() -> None:
        while not stop.wait(60):
            try:
                _tick()
            except Exception:
                logger.warning("sync_background_tick_failed")
    threading.Thread(target=loop, name="sync-suggestions", daemon=True).start()
    return stop
