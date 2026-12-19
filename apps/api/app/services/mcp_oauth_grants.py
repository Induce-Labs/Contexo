"""Owner-bound authorization for OAuth clients, independent of provider scopes."""
from uuid import UUID

from app.core.db import get_connection, reset_auth_subject, set_auth_subject
from app.core.errors import NotFoundError


def resolve(subject: str, client_id: str) -> list[UUID] | None:
    context = set_auth_subject(subject)
    try:
        with get_connection() as conn:
            grant = conn.execute("""SELECT g.all_spaces, ARRAY(
                    SELECT s.id FROM spaces s WHERE s.owner_id=g.owner_id
                    AND (g.all_spaces OR s.id=ANY(g.space_ids)) ORDER BY s.id
                ) AS space_ids FROM mcp_oauth_space_grants g
                WHERE g.owner_id=public.app_current_owner_id() AND g.client_id=%s
                AND g.revoked_at IS NULL""", (client_id,)).fetchone()
            if grant and (grant["all_spaces"] or grant["space_ids"]):
                return grant["space_ids"]
            return None
    finally:
        reset_auth_subject(context)


def approve(conn, subject: str, client_id: str, space_ids: list[UUID] | None):
    all_spaces = space_ids is None
    ids = list(dict.fromkeys(space_ids or []))
    if not all_spaces:
        available = conn.execute("SELECT id FROM spaces WHERE user_id=%s AND id=ANY(%s::uuid[])",
                                 (subject, ids)).fetchall()
        if len(ids) != len(available):
            raise NotFoundError("One or more Spaces are unavailable")
    return conn.execute("""INSERT INTO mcp_oauth_space_grants(owner_id,client_id,space_ids,all_spaces)
        VALUES(public.app_current_owner_id(),%s,%s,%s)
        ON CONFLICT(owner_id,client_id) DO UPDATE SET space_ids=EXCLUDED.space_ids,
            all_spaces=EXCLUDED.all_spaces,
            revoked_at=NULL,updated_at=clock_timestamp()
        RETURNING client_id,space_ids,all_spaces,updated_at,revoked_at""", (client_id,ids,all_spaces)).fetchone()


def revoke(conn, client_id: str):
    row = conn.execute("""UPDATE mcp_oauth_space_grants SET revoked_at=clock_timestamp(),updated_at=clock_timestamp()
        WHERE client_id=%s AND owner_id=public.app_current_owner_id() RETURNING client_id""", (client_id,)).fetchone()
    if not row:
        raise NotFoundError("Client grant is unavailable")
