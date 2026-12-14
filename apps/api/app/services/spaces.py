from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

from app.core.authorization import require_owned_row
from app.core.errors import AppError


def _space(conn: psycopg.Connection, space_id: UUID, user_id: str) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("SELECT id,user_id,name,description,created_at,updated_at FROM spaces WHERE id=%s", (space_id,))
        return require_owned_row(cur.fetchone(), requester_user_id=user_id, resource_label="space")


def list_spaces(conn: psycopg.Connection, user_id: str) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute("""SELECT s.id,s.name,s.description,s.created_at,s.updated_at,count(si.item_id)::int item_count
                       FROM spaces s LEFT JOIN space_items si ON si.space_id=s.id
                       WHERE s.user_id=%s GROUP BY s.id ORDER BY s.updated_at DESC""", (user_id,))
        return list(cur.fetchall())


def get_space(conn: psycopg.Connection, space_id: UUID, user_id: str) -> dict[str, Any]:
    row = _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*)::int AS item_count FROM space_items WHERE space_id=%s", (space_id,))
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
        cur.execute("DELETE FROM spaces WHERE id=%s AND user_id=%s", (space_id,user_id))


def list_items(conn: psycopg.Connection, space_id: UUID, user_id: str, *, limit: int, offset: int, q: str | None, content_type: str | None, source_section: str | None, sort: str) -> list[dict[str, Any]]:
    _space(conn, space_id, user_id)
    order = {"added": "si.added_at DESC", "updated": "i.updated_at DESC", "name_asc": "i.title ASC NULLS LAST", "name_desc": "i.title DESC NULLS LAST"}.get(sort, "si.added_at DESC")
    clauses = ["si.space_id=%s", "i.user_id=%s"]
    params: list[Any] = [space_id,user_id]
    if q:
        clauses.append("(i.search_vector @@ websearch_to_tsquery('english', %s) OR to_tsvector('english', coalesce(e.extracted_text,'')) @@ websearch_to_tsquery('english', %s) OR to_tsvector('english', d.data::text) @@ websearch_to_tsquery('english', %s))"); params.extend([q,q,q])
    if content_type:
        clauses.append("i.content_type=%s"); params.append(content_type)
    if source_section:
        clauses.append("i.source_section=%s"); params.append(source_section)
    params.extend([limit, offset])
    with conn.cursor() as cur:
        cur.execute(f"""SELECT EXISTS (SELECT 1 FROM notion_imported_pages np WHERE np.item_id=i.id AND np.parent_item_id IS NOT NULL) AS notion_subpage,i.id,i.category_id,i.content_type,i.title,i.source_url,i.source_domain,i.source_section,
                              coalesce(sx.extracted_text,e.extracted_text,i.extracted_text) AS extracted_text,
                              i.created_at,i.updated_at,si.added_at
                       FROM space_items si JOIN saved_items i ON i.id=si.item_id
                       LEFT JOIN space_item_extractions sx ON sx.space_id=si.space_id AND sx.item_id=si.item_id
                       LEFT JOIN item_extractions e ON e.id=sx.extraction_id
                       LEFT JOIN document_extraction_results d ON d.extraction_id=e.id
                       WHERE {' AND '.join(clauses)} ORDER BY {order}, i.id LIMIT %s OFFSET %s""", tuple(params))
        return list(cur.fetchall())


def add_items(conn: psycopg.Connection, space_id: UUID, user_id: str, item_ids: list[UUID]) -> None:
    _space(conn, space_id, user_id)
    if not item_ids:
        raise AppError("At least one item is required", code="validation_error", status_code=422)
    with conn.cursor() as cur:
        cur.execute("SELECT count(DISTINCT id)::int AS n FROM saved_items WHERE user_id=%s AND id=ANY(%s)", (user_id,item_ids))
        if cur.fetchone()["n"] != len(set(item_ids)):
            raise AppError("One or more items were not found", code="item_not_found", status_code=404)
        cur.execute("INSERT INTO space_items(space_id,item_id) SELECT %s, unnest(%s::uuid[]) ON CONFLICT DO NOTHING", (space_id,item_ids))
        cur.execute("""INSERT INTO item_extractions(user_id,source_key,source_url,extraction_type)
                       SELECT i.user_id, CASE WHEN i.content_type='image' THEN 'image:'||i.id::text ELSE lower(trim(trailing '/' from i.source_url)) END,
                         CASE WHEN i.content_type='image' AND i.extracted_text ~* '^https?://' THEN i.extracted_text ELSE i.source_url END,
                         CASE WHEN i.content_type='image' THEN 'image'
                              WHEN i.source_url ~* '^https?://(www\\.)?instagram\\.com/(p|reel|reels|tv)/'
                                    OR i.source_url ~* '^https?://(www\\.)?linkedin\\.com/posts/'
                                    OR i.source_url ~* '^https?://(www\\.)?(twitter\\.com|x\\.com)/[^/]+/status/' THEN 'social_post'
                              WHEN i.source_url ~* '^https?://(www\\.)?instagram\\.com/'
                                    OR i.source_url ~* '^https?://(www\\.)?linkedin\\.com/in/'
                                    OR i.source_url ~* '^https?://(www\\.)?(twitter\\.com|x\\.com)/[^/]+/?$' THEN 'social_profile'
                              ELSE 'webpage' END
                       FROM saved_items i WHERE i.user_id=%s AND i.id=ANY(%s::uuid[]) AND i.source_url IS NOT NULL
                       ON CONFLICT(user_id,source_key,extraction_type) DO NOTHING""", (user_id,item_ids))
        # Uploaded assets are extracted only after they enter a Space. The stable
        # item key shares one parsed result if the item is added to more Spaces.
        cur.execute("""INSERT INTO item_extractions(user_id,source_key,source_url,extraction_type)
                       SELECT i.user_id,'file:'||i.id::text,NULL,'document'
                       FROM saved_items i JOIN uploaded_assets a ON a.item_id=i.id AND a.user_id=i.user_id
                       WHERE i.user_id=%s AND i.id=ANY(%s::uuid[]) AND i.source_url IS NULL
                       ON CONFLICT(user_id,source_key,extraction_type) DO NOTHING""", (user_id,item_ids))
        cur.execute("""INSERT INTO item_extraction_items(extraction_id,item_id)
                       SELECT e.id,i.id FROM saved_items i JOIN item_extractions e ON e.user_id=i.user_id
                       AND e.source_key=CASE WHEN i.content_type='image' THEN 'image:'||i.id::text ELSE lower(trim(trailing '/' from i.source_url)) END
                       WHERE i.user_id=%s AND i.id=ANY(%s::uuid[]) AND i.source_url IS NOT NULL
                       ON CONFLICT DO NOTHING""", (user_id,item_ids))
        cur.execute("""INSERT INTO item_extraction_items(extraction_id,item_id)
                       SELECT e.id,i.id FROM saved_items i JOIN item_extractions e ON e.user_id=i.user_id
                       AND e.source_key='file:'||i.id::text AND e.extraction_type='document'
                       JOIN uploaded_assets a ON a.item_id=i.id AND a.user_id=i.user_id
                       WHERE i.user_id=%s AND i.id=ANY(%s::uuid[]) AND i.source_url IS NULL
                       ON CONFLICT DO NOTHING""", (user_id,item_ids))
        cur.execute("""INSERT INTO item_extraction_jobs(extraction_id)
                       SELECT e.id FROM item_extractions e JOIN item_extraction_items x ON x.extraction_id=e.id
                       WHERE x.item_id=ANY(%s::uuid[]) AND e.status IN ('pending','failed')
                       AND NOT EXISTS(SELECT 1 FROM item_extraction_jobs j WHERE j.extraction_id=e.id AND j.status IN ('pending','running'))
                       ON CONFLICT DO NOTHING""", (item_ids,))
        cur.execute("""INSERT INTO space_item_extractions(space_id,item_id,extraction_id,status,data,extracted_text,last_error,extracted_at,stage,posts_total,posts_completed,reels_total,reels_completed,pages_total,pages_completed)
                       SELECT %s,i.id,e.id,e.status,e.data,e.extracted_text,e.last_error,e.refreshed_at,e.stage,e.posts_total,e.posts_completed,e.reels_total,e.reels_completed,e.pages_total,e.pages_completed
                       FROM saved_items i JOIN item_extraction_items x ON x.item_id=i.id
                       JOIN item_extractions e ON e.id=x.extraction_id
                       WHERE i.user_id=%s AND i.id=ANY(%s::uuid[])
                       ON CONFLICT(space_id,item_id) DO NOTHING""", (space_id,user_id,item_ids))
        cur.execute("""INSERT INTO space_item_extractions(space_id,item_id,extraction_id,status,data,extracted_text,last_error,extracted_at,stage,pages_total,pages_completed)
                       SELECT %s,i.id,e.id,e.status,NULL,e.extracted_text,e.last_error,e.refreshed_at,e.stage,e.pages_total,e.pages_completed
                       FROM saved_items i JOIN item_extractions e ON e.user_id=i.user_id
                         AND e.source_key='file:'||i.id::text AND e.extraction_type='document'
                       WHERE i.user_id=%s AND i.id=ANY(%s::uuid[])
                       ON CONFLICT(space_id,item_id) DO NOTHING""", (space_id,user_id,item_ids))


def remove_item(conn: psycopg.Connection, space_id: UUID, item_id: UUID, user_id: str) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM space_item_extractions WHERE space_id=%s AND item_id=%s", (space_id,item_id))
        cur.execute("DELETE FROM space_items si USING saved_items i WHERE si.space_id=%s AND si.item_id=%s AND i.id=si.item_id AND i.user_id=%s", (space_id,item_id,user_id))


def list_folders(conn: psycopg.Connection, space_id: UUID, user_id: str) -> list[dict[str, Any]]:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("""SELECT f.id,f.name,f.provider,count(fi.item_id)::int AS item_count,sf.added_at
                       FROM space_folders sf JOIN imported_folders f ON f.id=sf.folder_id AND f.user_id=%s
                       LEFT JOIN imported_folder_items fi ON fi.folder_id=f.id
                       WHERE sf.space_id=%s GROUP BY f.id,sf.added_at ORDER BY sf.added_at DESC""", (user_id, space_id))
        return cur.fetchall()


def add_folder(conn: psycopg.Connection, space_id: UUID, user_id: str, folder_id: UUID) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM imported_folders WHERE id=%s AND user_id=%s", (folder_id, user_id))
        if not cur.fetchone():
            raise AppError("Folder not found", code="folder_not_found", status_code=404)
        cur.execute("INSERT INTO space_folders(space_id,folder_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (space_id, folder_id))


def remove_folder(conn: psycopg.Connection, space_id: UUID, folder_id: UUID, user_id: str) -> None:
    _space(conn, space_id, user_id)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM space_folders WHERE space_id=%s AND folder_id=%s", (space_id, folder_id))
