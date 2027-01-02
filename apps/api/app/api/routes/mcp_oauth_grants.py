from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.db import get_connection
from app.core.errors import NotFoundError
from app.services import mcp_oauth_grants

router = APIRouter(prefix="/mcp-oauth-grants", tags=["MCP OAuth grants"])


class GrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_id: str = Field(min_length=1, max_length=2048)
    space_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=50)
    all_spaces: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def require_one_scope(self):
        if self.all_spaces == (self.space_ids is not None):
            raise ValueError("Provide either all_spaces=true or a list of Space IDs")
        return self


class RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_id: str = Field(min_length=1, max_length=2048)


def require_enabled():
    if not get_settings().mcp_oauth_enabled:
        raise NotFoundError("MCP OAuth is unavailable")


@router.get("")
def list_grants(client_id: str | None = Query(default=None, max_length=2048),
                user: AuthenticatedUser = Depends(get_current_user)):
    require_enabled()
    with get_connection() as conn:
        # client_id finds one app's grant however many the account has.
        return {"items": conn.execute("""SELECT client_id,space_ids,all_spaces,updated_at,revoked_at
            FROM mcp_oauth_space_grants WHERE %(client_id)s::text IS NULL OR client_id=%(client_id)s
            ORDER BY updated_at DESC LIMIT 100""", {"client_id": client_id}).fetchall()}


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
