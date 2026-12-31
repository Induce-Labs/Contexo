from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID
from urllib.parse import urlparse

import psycopg

from app.core.authorization import require_owned_row
from app.core.errors import AppError
from app.services.extraction_identity import (
    FINGERPRINT_ALGORITHM,
    input_fingerprint,
    recipe_for_input,
    recipe_key,
    recipe_supports_safe_reuse,
)


def _space(conn: psycopg.Connection, space_id: UUID, user_id: str, *, lock: bool = False) -> dict[str, Any]:
    with conn.cursor() as cur:
        query = "SELECT id,user_id,name,description,created_at,updated_at FROM spaces WHERE id=%s"
        cur.execute(query + (" FOR UPDATE" if lock else ""), (space_id,))
        return require_owned_row(cur.fetchone(), requester_user_id=user_id, resource_label="space")


def list_spaces(conn: psycopg.Connection, user_id: str) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute("""SELECT s.id,s.name,s.description,s.created_at,s.updated_at,count(si.item_id)::int item_count
                       FROM spaces s LEFT JOIN space_saved_items si ON si.space_id=s.id
                       WHERE s.user_id=%s GROUP BY s.id ORDER BY s.updated_at DESC""", (user_id,))
        return list(cur.fetchall())


def get_space(conn: psycopg.Connection, space_id: UUID, user_id: str) -> dict[str, Any]:
    row = _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*)::int AS item_count FROM space_saved_items WHERE space_id=%s", (space_id,))
        row["item_count"] = cur.fetchone()["item_count"]
    return row


def create_space(conn: psycopg.Connection, user_id: str, name: str, description: str | None) -> dict[str, Any]:
    name = name.strip()
    if not name:
        raise AppError("Space name is required", code="validation_error", status_code=422)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO spaces(user_id,name,description) VALUES(%s,%s,%s) RETURNING id,name,description,created_at,updated_at", (user_id,name,description.strip() if description and description.strip() else None))
        return cur.fetchone() | {"item_count": 0}


def update_space(conn: psycopg.Connection, space_id: UUID, user_id: str, name: str | None, description: str | None, fields: set[str]) -> dict[str, Any]:
    _space(conn, space_id, user_id)
    if "name" in fields and (name is None or not name.strip()):
        raise AppError("Space name is required", code="validation_error", status_code=422)
    values: list[Any] = []
    sets = ["updated_at=now()"]
    if "name" in fields:
        sets.append("name=%s"); values.append(name.strip() if name else "")
    if "description" in fields:
        sets.append("description=%s"); values.append(description.strip() or None if description else None)
    values.extend([space_id, user_id])
    with conn.cursor() as cur:
        cur.execute(f"UPDATE spaces SET {','.join(sets)} WHERE id=%s AND user_id=%s", tuple(values))
    return get_space(conn, space_id, user_id)


def delete_space(conn: psycopg.Connection, space_id: UUID, user_id: str) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM spaces WHERE id=%s FOR UPDATE", (space_id,))
        cur.execute("SELECT item_id FROM space_saved_items WHERE space_id=%s ORDER BY item_id", (space_id,))
        _lock_extraction_memberships(cur, [row["item_id"] for row in cur.fetchall()])
        cur.execute("DELETE FROM spaces WHERE id=%s AND user_id=%s", (space_id,user_id))


def list_items(conn: psycopg.Connection, space_id: UUID, user_id: str, *, limit: int, offset: int, q: str | None, content_type: str | None, source_section: str | None, sort: str) -> list[dict[str, Any]]:
    _space(conn, space_id, user_id)
    order = {"added": "si.added_at DESC", "updated": "i.updated_at DESC", "name_asc": "i.title ASC NULLS LAST", "name_desc": "i.title DESC NULLS LAST"}.get(sort, "si.added_at DESC")
    clauses = ["si.space_id=%s", "i.user_id=%s"]
    params: list[Any] = [space_id,user_id]
    if q:
        clauses.append("(i.search_vector @@ websearch_to_tsquery('english', %s) OR to_tsvector('english', coalesce(r.extracted_text,'')) @@ websearch_to_tsquery('english', %s) OR to_tsvector('english', coalesce(r.data::text,'')) @@ websearch_to_tsquery('english', %s))"); params.extend([q,q,q])
    if content_type:
        clauses.append("i.content_type=%s"); params.append(content_type)
    if source_section:
        clauses.append("i.source_section=%s"); params.append(source_section)
    params.extend([limit, offset])
    with conn.cursor() as cur:
        cur.execute(f"""SELECT EXISTS (SELECT 1 FROM notion_imported_pages np WHERE np.item_id=i.id AND np.parent_item_id IS NOT NULL) AS notion_subpage,
                              i.id,i.category_id,i.content_type,i.title,i.source_url,i.source_domain,i.source_section,
                              left(i.extracted_text,500) AS extracted_text,
                              r.provenance_status AS extraction_provenance_status,
                              i.created_at,i.updated_at,si.added_at
                       FROM space_saved_items si JOIN saved_items i ON i.id=si.item_id
                       LEFT JOIN space_item_extraction_states sx ON sx.space_id=si.space_id AND sx.item_id=si.item_id
                       LEFT JOIN extraction_identities e ON e.id=sx.extraction_id
                       LEFT JOIN extraction_results r ON r.owner_id=e.owner_id AND r.extraction_id=e.id
                            AND r.id=COALESCE(sx.pinned_result_id,e.current_result_id)
                       WHERE {' AND '.join(clauses)} ORDER BY {order}, i.id LIMIT %s OFFSET %s""", tuple(params))
        return list(cur.fetchall())


def _lock_extraction_memberships(cur, item_ids: list[UUID]) -> None:
    # Acquire the same transaction locks as the membership trigger, in a
    # stable order for bulk requests. Lock jobs before touching their states.
    for item_id in sorted(set(item_ids), key=str):
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s::text,0))", (item_id,))
    cur.execute("""SELECT j.id FROM extraction_jobs j
                   WHERE j.status IN ('pending','running') AND EXISTS (
                       SELECT 1 FROM extraction_input_bindings b
                       WHERE b.owner_id=j.owner_id AND b.extraction_id=j.extraction_id
                         AND b.item_id=ANY(%s::uuid[]))
                   ORDER BY j.id FOR UPDATE""", (item_ids,))


def add_items(conn: psycopg.Connection, space_id: UUID, user_id: str, item_ids: list[UUID]) -> None:
    _space(conn, space_id, user_id, lock=True)
    if not item_ids:
        raise AppError("At least one item is required", code="validation_error", status_code=422)
    with conn.cursor() as cur:
        cur.execute("SELECT count(DISTINCT id)::int AS n FROM saved_items WHERE user_id=%s AND id=ANY(%s)", (user_id,item_ids))
        if cur.fetchone()["n"] != len(set(item_ids)):
            raise AppError("One or more items were not found", code="item_not_found", status_code=404)
        with conn.pipeline():
            _lock_extraction_memberships(cur, item_ids)
            cur.execute("INSERT INTO space_saved_items(space_id,item_id) SELECT %s, unnest(%s::uuid[]) ON CONFLICT DO NOTHING", (space_id,item_ids))
        cur.execute("""SELECT i.id,i.owner_id,i.user_id,i.content_type,i.source_url,
                              CASE WHEN i.content_type='image' AND i.extracted_text ~* '^https?://'
                                   THEN i.extracted_text ELSE NULL END AS extracted_text,
                              EXISTS(SELECT 1 FROM uploaded_assets a
                              WHERE a.owner_id=i.owner_id AND a.item_id=i.id) AS has_asset,
                              v.id AS content_version_id,v.provenance_status AS version_provenance_status,
                              (v.capture_metadata->>'text' IS NOT NULL AND btrim(v.capture_metadata->>'text')<>'') AS has_saved_text,
                              v.provider,v.provider_version,v.content_type AS version_content_type,
                              m.fingerprint_algorithm AS manifest_fingerprint_algorithm,
                              m.input_fingerprint AS manifest_input_fingerprint,m.finalized_at,
                              COALESCE((SELECT jsonb_agg(jsonb_build_object(
                                  'ordinal',o.ordinal,'object_key',o.object_key,'object_version',o.object_version,
                                  'mime_type',o.mime_type,'byte_size',o.byte_size,'hash_algorithm',o.hash_algorithm,
                                  'content_hash',o.content_hash,'content_addressed',
                                    (o.object_version IS NULL AND position('/sha256/'||o.content_hash IN o.object_key)>0)
                                  ) ORDER BY o.ordinal) FROM input_objects o
                                  WHERE o.owner_id=v.owner_id AND o.manifest_id=v.input_manifest_id),'[]'::jsonb) AS input_objects
                       FROM saved_items i
                        LEFT JOIN LATERAL (SELECT v.id,v.owner_id,v.item_id,v.input_manifest_id,v.capture_metadata,
                                                  v.provenance_status,v.provider,v.provider_version,v.content_type
                                           FROM content_versions v WHERE v.owner_id=i.owner_id AND v.item_id=i.id
                                          ORDER BY v.version_no DESC LIMIT 1) v ON true
                       LEFT JOIN input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
                       WHERE i.user_id=%s AND i.id=ANY(%s::uuid[])""", (user_id,item_ids))
        items = cur.fetchall()
        for item in items:
            effective_url = item["source_url"]
            if item["content_type"] == "image" and isinstance(item["extracted_text"], str) and re.match(r"^https?://", item["extracted_text"], re.I):
                effective_url = item["extracted_text"]
            kind = _extraction_type(item["content_type"], effective_url)
            if kind == "text" and not item.get("has_saved_text"):
                continue
            if kind != "text" and not effective_url and not item["has_asset"]:
                continue
            manifest = recipe_for_input(kind, effective_url)
            key = recipe_key(manifest)
            reusable_fingerprint = None
            if (item.get("version_provenance_status") == "verified" and item.get("finalized_at")
                    and item.get("manifest_fingerprint_algorithm") == FINGERPRINT_ALGORITHM):
                candidate = input_fingerprint(
                    provenance_status=item["version_provenance_status"],
                    source_url=item.get("source_url"),
                    provider=item.get("provider"),
                    provider_version=item.get("provider_version"),
                    content_type=item.get("version_content_type") or item["content_type"],
                    objects=item.get("input_objects") or [],
                )
                if candidate == item.get("manifest_input_fingerprint"):
                    reusable_fingerprint = candidate
            has_verified_input = reusable_fingerprint is not None
            reuse_eligible = has_verified_input and recipe_supports_safe_reuse(manifest)
            source_key = (f"version:{item['id']}:{item['content_version_id']}" if not reuse_eligible else
                          (f"image:{item['id']}" if kind == "image" else
                           f"file:{item['id']}" if not effective_url else effective_url.rstrip("/").lower()))
            if not reuse_eligible:
                # Earlier Space membership code used an unprefixed version
                # key. Keep existing identities and align new ones with the
                # database's content-version refresh trigger.
                old_source_key = f"{item['id']}:{item['content_version_id']}"
                cur.execute("""SELECT source_key FROM extraction_identities WHERE owner_id=%s AND source_item_id=%s
                    AND extraction_type=%s AND recipe_key=%s AND source_key IN (%s,%s)
                    ORDER BY current_result_id IS NOT NULL DESC LIMIT 1""",
                    (item["owner_id"],item["id"],kind,key,source_key,old_source_key))
                identity = cur.fetchone()
                if identity:
                    source_key = identity["source_key"]
            stored_url = effective_url
            with conn.pipeline():
                cur.execute("""INSERT INTO extraction_identities
                               (user_id,source_item_id,source_key,source_url,extraction_type,recipe_key,
                                recipe_manifest,fingerprint_algorithm,input_fingerprint,provenance_status,reuse_eligible)
                               VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s)
                               ON CONFLICT DO NOTHING""",
                            (item["user_id"],item["id"],source_key,stored_url,kind,key,json.dumps(manifest),
                             FINGERPRINT_ALGORITHM if has_verified_input else None,reusable_fingerprint if has_verified_input else None,
                             "verified" if has_verified_input else "legacy_unverified",reuse_eligible))
                cur.execute("""SELECT id,last_error,refreshed_at,
                                      posts_total,posts_completed,reels_total,reels_completed,pages_total,pages_completed,
                                      current_result_id,reuse_eligible
                               FROM extraction_identities WHERE owner_id=%s AND extraction_type=%s AND recipe_key=%s
                                 AND ((reuse_eligible AND %s AND fingerprint_algorithm=%s AND input_fingerprint=%s)
                                   OR (NOT reuse_eligible AND source_item_id=%s AND source_key=%s))
                               ORDER BY reuse_eligible DESC LIMIT 1
                               -- A worker updates this row before the Space states, so it waits for this
                               -- transaction and then sees the state row added below.
                               FOR NO KEY UPDATE""",
                            (item["owner_id"],kind,key,reuse_eligible,FINGERPRINT_ALGORITHM if reuse_eligible else None,
                             reusable_fingerprint,item["id"],source_key))
            extraction = cur.fetchone()
            if not extraction:
                continue
            extraction_id = extraction["id"]
            with conn.pipeline():
                cur.execute("""INSERT INTO extraction_input_bindings(owner_id,extraction_id,item_id,content_version_id)
                               VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                            (item["owner_id"],extraction_id,item["id"],item["content_version_id"]))
                cur.execute("""SELECT id FROM extraction_input_bindings WHERE owner_id=%s AND extraction_id=%s
                               AND item_id=%s AND content_version_id=%s""",
                            (item["owner_id"],extraction_id,item["id"],item["content_version_id"]))
            binding_id = cur.fetchone()["id"]
            current_result = None
            if extraction.get("current_result_id"):
                cur.execute("""SELECT id,input_binding_id,provenance_status,outcome
                               FROM extraction_results WHERE owner_id=%s AND extraction_id=%s AND id=%s""",
                            (item["owner_id"],extraction_id,extraction["current_result_id"]))
                current_result = cur.fetchone()
            result_is_current_input = bool(current_result and current_result["input_binding_id"] == binding_id)
            result_is_safe_reuse = bool(reuse_eligible and current_result and current_result["provenance_status"] == "verified")
            selected_result_id = current_result["id"] if result_is_current_input or result_is_safe_reuse else None
            with conn.pipeline():
                cur.execute("""INSERT INTO item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,
                               desired_binding_id,successful_extraction_id,successful_binding_id,successful_result_id)
                               VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                               ON CONFLICT(owner_id,item_id,extraction_type,recipe_family)
                               DO UPDATE SET desired_binding_id=EXCLUDED.desired_binding_id,
                                 successful_extraction_id=COALESCE(EXCLUDED.successful_extraction_id,item_extraction_heads.successful_extraction_id),
                                 successful_binding_id=COALESCE(EXCLUDED.successful_binding_id,item_extraction_heads.successful_binding_id),
                                 successful_result_id=COALESCE(EXCLUDED.successful_result_id,item_extraction_heads.successful_result_id),
                                 updated_at=now()""",
                            (item["owner_id"],item["id"],kind,kind,binding_id,
                             extraction_id if selected_result_id else None,binding_id if selected_result_id else None,selected_result_id))
                cur.execute("""SELECT 1 FROM extraction_jobs WHERE owner_id=%s AND extraction_id=%s
                               AND status IN ('pending','running')""", (item["owner_id"],extraction_id))
            has_active_job = cur.fetchone() is not None
            with conn.pipeline():
                if not selected_result_id and not has_active_job:
                    cur.execute("UPDATE extraction_identities SET status='pending',last_error=NULL,stage='queued',updated_at=now() WHERE id=%s", (extraction_id,))
                    cur.execute("""INSERT INTO extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,processing_mode)
                                   VALUES(%s,%s,%s,%s,COALESCE((SELECT processing_mode FROM extraction_jobs
                                       WHERE extraction_id=%s ORDER BY created_at DESC,id DESC LIMIT 1),
                                       (SELECT processing_mode FROM extraction_jobs WHERE owner_id=%s AND item_id=%s
                                       ORDER BY created_at DESC,id DESC LIMIT 1),'legacy'))
                                   ON CONFLICT DO NOTHING""",
                                (extraction_id,binding_id,item["id"],item["content_version_id"],extraction_id,item["owner_id"],item["id"]))
                space_status = ("partially_completed" if current_result and current_result.get("outcome") == "partial" else
                                "completed" if selected_result_id else "pending")
                cur.execute("""INSERT INTO space_item_extraction_states
                               (space_id,item_id,extraction_id,status,data,extracted_text,last_error,extracted_at,stage,
                                posts_total,posts_completed,reels_total,reels_completed,pages_total,pages_completed)
                               VALUES(%s,%s,%s,%s,NULL,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                               ON CONFLICT(space_id,item_id) DO UPDATE SET extraction_id=EXCLUDED.extraction_id,
                                 status=EXCLUDED.status,data=NULL,extracted_text=NULL,last_error=EXCLUDED.last_error,
                                 extracted_at=EXCLUDED.extracted_at,stage=EXCLUDED.stage,
                                 posts_total=EXCLUDED.posts_total,posts_completed=EXCLUDED.posts_completed,
                                 reels_total=EXCLUDED.reels_total,reels_completed=EXCLUDED.reels_completed,
                                 pages_total=EXCLUDED.pages_total,pages_completed=EXCLUDED.pages_completed,updated_at=now()
                               WHERE space_item_extraction_states.selection_mode='follow_latest'""",
                            (space_id,item["id"],extraction_id,space_status,extraction["last_error"],
                             extraction["refreshed_at"] if selected_result_id else None,
                             "completed" if selected_result_id else "queued",
                             extraction["posts_total"] if selected_result_id else 0,
                             extraction["posts_completed"] if selected_result_id else 0,
                             extraction["reels_total"] if selected_result_id else 0,
                             extraction["reels_completed"] if selected_result_id else 0,
                             extraction["pages_total"] if selected_result_id else 0,
                             extraction["pages_completed"] if selected_result_id else 0))



def _extraction_type(content_type: str, source_url: str | None) -> str:
    if content_type == "text":
        return "text"
    if content_type == "image":
        return "image"
    if not source_url:
        return "document"
    host = (urlparse(source_url).hostname or "").lower().removeprefix("www.")
    path = urlparse(source_url).path.lower()
    if host.endswith("instagram.com") and re.search(r"/(p|reel|reels|tv)/", path):
        return "social_post"
    if host.endswith("linkedin.com") and ("/posts/" in path or "/feed/update/" in path):
        return "social_post"
    if host in {"twitter.com","x.com"} and re.search(r"/[^/]+/status/", path):
        return "social_post"
    if host.endswith("instagram.com") or (host.endswith("linkedin.com") and "/in/" in path):
        return "social_profile"
    if host in {"twitter.com","x.com"} and len([p for p in path.split("/") if p]) == 1:
        return "social_profile"
    return "webpage"


def remove_item(conn: psycopg.Connection, space_id: UUID, item_id: UUID, user_id: str) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM spaces WHERE id=%s FOR UPDATE", (space_id,))
        _lock_extraction_memberships(cur, [item_id])
        cur.execute("DELETE FROM space_item_extraction_states WHERE space_id=%s AND item_id=%s", (space_id,item_id))
        cur.execute("DELETE FROM space_saved_items si USING saved_items i WHERE si.space_id=%s AND si.item_id=%s AND i.id=si.item_id AND i.user_id=%s", (space_id,item_id,user_id))


def list_folders(conn: psycopg.Connection, space_id: UUID, user_id: str) -> list[dict[str, Any]]:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("""SELECT f.id,f.name,f.provider,count(fi.item_id)::int AS item_count,sf.added_at
                       FROM space_imported_folders sf JOIN provider_imported_folders f ON f.id=sf.folder_id AND f.user_id=%s
                       LEFT JOIN imported_folder_items fi ON fi.folder_id=f.id
                       WHERE sf.space_id=%s GROUP BY f.id,sf.added_at ORDER BY sf.added_at DESC""", (user_id, space_id))
        return cur.fetchall()


def add_folder(conn: psycopg.Connection, space_id: UUID, user_id: str, folder_id: UUID) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM provider_imported_folders WHERE id=%s AND user_id=%s", (folder_id, user_id))
        if not cur.fetchone():
            raise AppError("Folder not found", code="folder_not_found", status_code=404)
        cur.execute("INSERT INTO space_imported_folders(space_id,folder_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (space_id, folder_id))


def remove_folder(conn: psycopg.Connection, space_id: UUID, folder_id: UUID, user_id: str) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM space_imported_folders WHERE space_id=%s AND folder_id=%s", (space_id, folder_id))
