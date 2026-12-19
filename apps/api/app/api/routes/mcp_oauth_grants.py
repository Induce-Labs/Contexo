from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.db import get_connection
from app.core.errors import NotFoundError
from app.services import mcp_oauth_grants

router = APIRouter(prefix="/mcp-oauth-grants", tags=["MCP OAuth grants"])


class GrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_id: str = Field(min_length=1, max_length=2048)
    space_ids: list[UUID] = Field(min_length=1, max_length=50)


class RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_id: str = Field(min_length=1, max_length=2048)


def require_enabled():
    if not get_settings().mcp_oauth_enabled:
        raise NotFoundError("MCP OAuth is unavailable")


@router.get("")
def list_grants(user: AuthenticatedUser = Depends(get_current_user)):
    require_enabled()
    with get_connection() as conn:
        return {"items": conn.execute("""SELECT client_id,space_ids,updated_at,revoked_at
            FROM mcp_oauth_space_grants ORDER BY updated_at DESC LIMIT 100""").fetchall()}


@router.post("")
def approve_grant(payload: GrantRequest, user: AuthenticatedUser = Depends(get_current_user)):
    require_enabled()
    with get_connection() as conn:
        return mcp_oauth_grants.approve(conn,user.user_id,payload.client_id,payload.space_ids)


@router.post("/revoke", status_code=204)
def revoke_grant(payload: RevokeRequest, user: AuthenticatedUser = Depends(get_current_user)):
    require_enabled()
    with get_connection() as conn:
        mcp_oauth_grants.revoke(conn,payload.client_id)
    return Response(status_code=204)
