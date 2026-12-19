"""Issue and verify read-only tokens bound to selected Spaces."""
import hashlib
import re
import secrets

from app.core.config import get_settings
from app.core.db import get_connection
from app.core.errors import AppError,NotFoundError

SCOPE = "knowledge:read"
_FORMAT = re.compile(r"ctx_mcp_[A-Za-z0-9_-]{43}\Z")


def require_enabled():
    settings=get_settings()
    if not settings.mcp_enabled:
        raise NotFoundError("MCP is unavailable")
    if not settings.rls_enabled or not settings.database_api_url:
        raise AppError("MCP requires the restricted database connection",status_code=503)


def issue(conn,user_id,label,space_ids,lifetime_minutes):
    ids=list(dict.fromkeys(space_ids))
    authorized=conn.execute("SELECT id FROM spaces WHERE user_id=%s AND id=ANY(%s::uuid[])",
                            (user_id,ids)).fetchall()
    if len(authorized)!=len(ids):
        raise NotFoundError("One or more Spaces are unavailable")
    token="ctx_mcp_"+secrets.token_urlsafe(32)
    digest=hashlib.sha256(token.encode()).digest()
    record=conn.execute("""INSERT INTO mcp_access_tokens(owner_id,label,token_digest,space_ids,expires_at)
        VALUES(public.app_current_owner_id(),%s,%s,%s,transaction_timestamp()+make_interval(mins=>%s))
        RETURNING id,label,space_ids,expires_at""",(label,digest,ids,lifetime_minutes)).fetchone()
    return {**record,"token":token}


def resolve(token):
    if not _FORMAT.fullmatch(token):
        return None
    require_enabled()
    with get_connection() as conn:
        return conn.execute("SELECT * FROM public.resolve_mcp_token(%s)",
                            (hashlib.sha256(token.encode()).digest(),)).fetchone()


def revoke(conn,token_id):
    row=conn.execute("""UPDATE mcp_access_tokens SET revoked_at=coalesce(revoked_at,clock_timestamp())
        WHERE id=%s RETURNING id""",(token_id,)).fetchone()
    if not row:
        raise NotFoundError("Token is unavailable")
