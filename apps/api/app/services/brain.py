"""Read-only, Space-scoped membership graph."""
from uuid import UUID

from app.core.errors import NotFoundError
from app.services.spaces import _space


_SCOPE = """
    FROM spaces s
    JOIN space_saved_items m ON (m.owner_id,m.space_id)=(s.owner_id,s.id)
    JOIN saved_items i ON (i.owner_id,i.id)=(m.owner_id,m.item_id)
    LEFT JOIN space_item_extraction_states x
      ON (x.owner_id,x.space_id,x.item_id)=(m.owner_id,m.space_id,m.item_id)
    WHERE s.id=%s AND s.user_id=%s
"""
_FIELDS = """i.id, left(coalesce(nullif(i.title,''),i.source_domain,'Saved item'),350) AS label,
    i.content_type, i.source_domain, i.source_section, i.created_at,
    coalesce(x.status,'not_started') AS processing_status"""


def _node(row):
    return {**row, 'id': f"item:{row['id']}", 'item_id': str(row['id']), 'type': 'item'}


def graph(conn, space_id, user_id, *, limit, offset=0, q=None, content_type=None):
    space = _space(conn, space_id, user_id)
    scope = _SCOPE
    params = [space_id, user_id]
    if q:
        scope += " AND strpos(lower(concat_ws(' ',i.title,i.source_domain,i.source_section)),lower(%s))>0"
        params.append(q)
    if content_type:
        scope += ' AND i.content_type=%s'
        params.append(content_type)
    total = conn.execute('SELECT count(*) AS total ' + scope, params).fetchone()['total']
    rows = conn.execute('SELECT ' + _FIELDS + scope + ' ORDER BY m.added_at DESC,i.id LIMIT %s OFFSET %s',
                        (*params, limit, offset)).fetchall()
    return {'space': {'id': str(space_id), 'name': space['name']},
            'nodes': [_node(row) for row in rows], 'edges': [],
            'metadata': {'item_count': total, 'concept_count': 0,
                         'next_offset': offset + len(rows) if offset + len(rows) < total else None}}


def details(conn, space_id, user_id, node_id):
    _space(conn, space_id, user_id)
    try:
        kind, raw = node_id.split(':', 1)
        item_id = UUID(raw)
        if kind != 'item':
            raise ValueError
    except ValueError:
        raise NotFoundError('Brain node not found') from None
    row = conn.execute('SELECT ' + _FIELDS + ", i.source_url,left(i.extracted_text,500) AS description, "
                       'EXISTS(SELECT 1 FROM uploaded_assets a WHERE (a.owner_id,a.item_id)=(i.owner_id,i.id)) AS has_file '
                       + _SCOPE + ' AND i.id=%s', (space_id,user_id,item_id)).fetchone()
    if row is None:
        raise NotFoundError('Brain node not found')
    return {**_node(row), 'related_concepts': [], 'connected_items': []}
