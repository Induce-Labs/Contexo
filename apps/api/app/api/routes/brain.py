"""Unified Brain graph, read only. Disabled unless BRAIN_UNIFIED_GRAPH is set."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.db import get_connection
from app.core.errors import NotFoundError
from app.services import brain_graph
from app.services.brain_graph_read import LazyGraph

KINDS = "^(item|concept|entity|topic)$"


def _enabled() -> None:
    if not get_settings().brain_unified_graph:
        raise NotFoundError("Not found")


router = APIRouter(prefix="/brain", tags=["brain"], dependencies=[Depends(_enabled)])


def _read(user, view, *args, **kwargs):
    with get_connection() as conn:
        # Both settings end with this transaction. The first refuses any write. The second stops PostgreSQL
        # moving brain_visible to a cached generic plan, about three times slower, from a connection's sixth call.
        conn.execute("SET LOCAL transaction_read_only = on; SET LOCAL plan_cache_mode = force_custom_plan")
        # The web app is authorized for all of the user's Spaces; request filters only narrow that.
        return view(LazyGraph(conn, user.user_id), *args, **kwargs)


@router.get("/overview")
def overview(space_id: list[UUID] | None = Query(None), content_type: str | None = Query(None, max_length=40),
             kind: str | None = Query(None, pattern=KINDS), cursor: str | None = Query(None, max_length=200),
             limit: int = Query(brain_graph.SPACE_PAGE, ge=1, le=500),
             user: AuthenticatedUser = Depends(get_current_user)):
    return _read(user, brain_graph.overview, space_ids=space_id, content_type=content_type, kind=kind,
                 cursor=cursor, limit=limit)


@router.get("/search")
def search(q: str = Query(..., min_length=1, max_length=200), space_id: list[UUID] | None = Query(None),
           content_type: str | None = Query(None, max_length=40), kind: str | None = Query(None, pattern=KINDS),
           user: AuthenticatedUser = Depends(get_current_user)):
    return _read(user, brain_graph.search, q=q, space_ids=space_id, content_type=content_type, kind=kind,
                 limit=get_settings().brain_search_size)


@router.get("/unfiled")
def unfiled(cursor: str | None = Query(None, max_length=200), q: str | None = Query(None, max_length=200),
            content_type: str | None = Query(None, max_length=40),
            limit: int = Query(brain_graph.ITEM_PAGE, ge=1, le=500),
            user: AuthenticatedUser = Depends(get_current_user)):
    return _read(user, brain_graph.unfiled, cursor=cursor, limit=limit, q=q, content_type=content_type)


@router.get("/nodes/{node_id}")
def node(node_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    return _read(user, brain_graph.details, node_id)


@router.get("/nodes/{node_id}/neighbors")
def neighbors(node_id: str, limit: int = Query(100, ge=1, le=500),
              user: AuthenticatedUser = Depends(get_current_user)):
    return _read(user, brain_graph.neighbors, node_id, limit=limit)


@router.get("/evidence/{item_id}/{node_id}")
def evidence(item_id: UUID, node_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    return _read(user, brain_graph.evidence, item_id, node_id)
