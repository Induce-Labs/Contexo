from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.db import get_connection
from app.services import retrieval

router = APIRouter(prefix="/retrieval",tags=["retrieval"])


def _config():
    return retrieval.RetrievalConfig.from_settings(get_settings())


@router.post("/search")
def search(payload: retrieval.SearchRequest,user: AuthenticatedUser=Depends(get_current_user)):
    with get_connection() as conn:
        return retrieval.search(conn,user.user_id,payload,get_settings(),_config())


@router.get("/evidence/{evidence_id}/context")
def context(evidence_id: UUID,space_ids: list[UUID]=Query(min_length=1,max_length=10),
            mode: Literal["parent","neighbors"]="parent",user: AuthenticatedUser=Depends(get_current_user)):
    with get_connection() as conn:
        return retrieval.expand(conn,user.user_id,space_ids,evidence_id,_config(),mode)


@router.get("/sources/{item_id}")
def source(item_id: UUID,space_ids: list[UUID]=Query(min_length=1,max_length=10),
           user: AuthenticatedUser=Depends(get_current_user)):
    with get_connection() as conn:
        return retrieval.source_details(conn,user.user_id,space_ids,item_id)
