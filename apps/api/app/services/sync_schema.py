"""Whether migration 029 (sync suggestions) is applied, so imports and deletes keep working before it is."""
from __future__ import annotations

import psycopg

_ready = False


def sync_schema_ready(conn: psycopg.Connection) -> bool:
    global _ready
    if _ready:
        return True
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.import_suggestions') IS NOT NULL AS ok", ())
        row = cur.fetchone()
    _ready = bool(row and (row["ok"] if isinstance(row, dict) else row[0]))
    return _ready
