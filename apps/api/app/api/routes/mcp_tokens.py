from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.services import mcp_tokens

router=APIRouter(prefix="/mcp-tokens",tags=["MCP credentials"])


class TokenRequest(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    label: str = Field(min_length=1,max_length=100)
    space_ids: list[UUID] = Field(min_length=1,max_length=50)
    lifetime_minutes: int = Field(default=60,ge=1,le=1440)


@router.post("",status_code=201)
def create_token(payload: TokenRequest,response: Response,user: AuthenticatedUser=Depends(get_current_user)):
    mcp_tokens.require_enabled()
    response.headers["Cache-Control"]="no-store"
    with get_connection() as conn:
        return mcp_tokens.issue(conn,user.user_id,payload.label,payload.space_ids,payload.lifetime_minutes)


@router.get("")
def list_tokens(user: AuthenticatedUser=Depends(get_current_user)):
    mcp_tokens.require_enabled()
    with get_connection() as conn:
        return {"items":conn.execute("""SELECT id,label,space_ids,created_at,expires_at,revoked_at
            FROM mcp_access_tokens ORDER BY created_at DESC,id LIMIT 50""").fetchall()}


@router.delete("/{token_id}",status_code=204)
def revoke_token(token_id: UUID,user: AuthenticatedUser=Depends(get_current_user)):
    mcp_tokens.require_enabled()
    with get_connection() as conn:
        mcp_tokens.revoke(conn,token_id)
