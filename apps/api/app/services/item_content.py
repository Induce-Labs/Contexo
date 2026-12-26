"""Text read from saved files and pages, for the owner's keyword search and item view.

Visibility follows the rule retrieval uses (``space_indexed_children``): extracted text belongs to an item
only through a Space that holds it, and only the result that Space selected or pinned. Nothing here calls a
provider, computes an embedding or starts a job.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

DETAIL_CHARS = 20_000
# PostgreSQL refuses to build a tsvector above 1 MB, so whole-result matching is bounded.
_MATCH_CHARS = 200_000

# The results the user's Spaces currently show, one row per Space membership. Takes %(user)s.
SELECTED_RESULTS = """
    SELECT m.item_id, s.id AS space_id, s.name AS space_name, r.owner_id, r.id AS result_id
    FROM spaces s
    JOIN space_saved_items m ON (m.owner_id,m.space_id)=(s.owner_id,s.id)
    JOIN saved_items owned ON (owned.owner_id,owned.id)=(m.owner_id,m.item_id) AND owned.user_id=s.user_id
    JOIN space_item_extraction_states sx
      ON (sx.owner_id,sx.space_id,sx.item_id)=(m.owner_id,m.space_id,m.item_id)
    JOIN extraction_identities x ON (x.owner_id,x.id)=(sx.owner_id,sx.extraction_id)
    JOIN extraction_results r ON (r.owner_id,r.extraction_id)=(sx.owner_id,sx.extraction_id)
      AND r.id=COALESCE(sx.pinned_result_id,x.current_result_id)
    WHERE s.user_id=%(user)s
"""

# A result's readable text, wherever its extractor put it. ``r`` is an extraction_results row.
_RESULT_TEXT = """COALESCE(
    NULLIF(r.extracted_text,''),
    NULLIF(r.data#>>'{data,markdown}',''),
    NULLIF(r.data->>'markdown',''),
    (SELECT string_agg(concat_ws(' ', b->>'text', b#>>'{transcript,value}'), chr(10) ORDER BY n)
     FROM jsonb_array_elements(r.normalized_content->'blocks') WITH ORDINALITY AS blocks(b,n))
)"""

# Text shapes at least one of which any match contains: each query word as typed, and its stem without the
# final letter stemming may change (hoping/hope, happy/happi). Comparing text is far cheaper than building a
# tsvector, and row security keeps the passage index from being used, so this decides what is worth parsing.
_POSSIBLE = r"""ARRAY(
    SELECT '%%' || regexp_replace(term, '([\\%%_])', '\\\1', 'g') || '%%'
    FROM (SELECT unnest(tsvector_to_array(to_tsvector('simple',%(query)s))) AS term
          UNION SELECT regexp_replace(stem, '[ei]$', '')
          FROM unnest(tsvector_to_array(to_tsvector('english',%(query)s))) AS stems(stem)) words
    WHERE term <> '')"""


def _matches(text: str) -> str:
    return f"""({text} ILIKE ANY({_POSSIBLE})
        AND (to_tsvector('simple',{text}) @@ plainto_tsquery('simple',%(query)s)
          OR to_tsvector('english',{text}) @@ websearch_to_tsquery('english',%(query)s)))"""


# Items whose content matches: by its derived passages, stopping at the first that does, or by the result's
# own text when it has no passages yet. Takes %(user)s and %(query)s.
MATCHING_ITEMS = f"""
    WITH selected AS MATERIALIZED (
        SELECT DISTINCT item_id, owner_id, result_id FROM ({SELECTED_RESULTS}) every_space)
    SELECT selected.item_id
    FROM selected CROSS JOIN LATERAL (
        SELECT 1 FROM content_chunk_sets cs
        JOIN content_chunks c ON (c.owner_id,c.chunk_set_id)=(cs.owner_id,cs.id) AND c.kind='child'
        WHERE (cs.owner_id,cs.result_id)=(selected.owner_id,selected.result_id) AND {_matches("c.content")}
        LIMIT 1) passage
    UNION
    SELECT selected.item_id
    FROM selected
    JOIN extraction_results r ON (r.owner_id,r.id)=(selected.owner_id,selected.result_id)
    CROSS JOIN LATERAL (SELECT left({_RESULT_TEXT},{_MATCH_CHARS}) AS body) t
    WHERE NOT EXISTS (SELECT 1 FROM content_chunk_sets cs
                      WHERE (cs.owner_id,cs.result_id)=(r.owner_id,r.id))
      AND {_matches("t.body")}
"""


def _bounded(text: str | None) -> dict[str, Any] | None:
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    return {"text": cleaned[:DETAIL_CHARS], "truncated": len(cleaned) > DETAIL_CHARS}


def item_detail(conn: psycopg.Connection, *, item_id: UUID, user_id: str) -> dict[str, Any]:
    """Everything the item view shows. The caller has already checked that the item is the user's."""
    params = {"user": user_id, "item": item_id}
    with conn.cursor() as cur:
        cur.execute(
            """SELECT CASE WHEN extracted_text ~* '^https?://' THEN NULL ELSE left(extracted_text,%(limit)s) END
                        AS saved_text,
                      CASE WHEN extracted_text ~* '^https://' THEN extracted_text END AS preview_url,
                      left(indexed_text,%(limit)s) AS page_text,
                      EXISTS(SELECT 1 FROM uploaded_assets a WHERE a.item_id=i.id AND a.user_id=i.user_id) AS has_file
               FROM saved_items i WHERE i.id=%(item)s AND i.user_id=%(user)s""",
            {**params, "limit": DETAIL_CHARS + 1},
        )
        item = cur.fetchone()
        cur.execute(
            """SELECT s.id, s.name FROM space_saved_items m
               JOIN spaces s ON (s.owner_id,s.id)=(m.owner_id,m.space_id)
               WHERE m.item_id=%(item)s AND s.user_id=%(user)s ORDER BY s.name, s.id""",
            params,
        )
        memberships = cur.fetchall()
        cur.execute(
            f"""SELECT selected.space_names, left({_RESULT_TEXT},%(limit)s) AS body
                FROM (SELECT owner_id, result_id, array_agg(space_name ORDER BY space_name) AS space_names
                      FROM ({SELECTED_RESULTS}) every_space WHERE item_id=%(item)s
                      GROUP BY owner_id, result_id) selected
                JOIN extraction_results r ON (r.owner_id,r.id)=(selected.owner_id,selected.result_id)
                ORDER BY selected.space_names, selected.result_id""",
            {**params, "limit": DETAIL_CHARS + 1},
        )
        results = cur.fetchall()
    documents = []
    for row in results:
        body = _bounded(row["body"])
        if body:
            documents.append({"space_names": list(row["space_names"]), **body})
    saved = _bounded(item["saved_text"])
    # Text captured from the page itself matters only when nothing better was saved or read.
    if not saved and not documents:
        saved = _bounded(item["page_text"])
    return {
        "has_file": item["has_file"],
        "preview_url": item["preview_url"],
        "spaces": [{"id": str(row["id"]), "name": row["name"]} for row in memberships],
        "saved_text": saved,
        "documents": documents,
    }
