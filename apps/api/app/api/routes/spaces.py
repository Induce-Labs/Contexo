from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.schemas.items import ItemResponse, ListItemsResponse
from app.schemas.spaces import AddSpaceItemsRequest, CreateSpaceRequest, ListSpacesResponse, SpaceResponse, UpdateSpaceRequest
from app.services import spaces as service

router = APIRouter(prefix="/spaces", tags=["spaces"])

def _space(row: dict) -> SpaceResponse:
    return SpaceResponse(id=str(row["id"]), name=row["name"], description=row.get("description"), item_count=int(row.get("item_count") or 0), created_at=row["created_at"].isoformat(), updated_at=row["updated_at"].isoformat())

@router.get("", response_model=ListSpacesResponse)
def list_spaces(user: AuthenticatedUser = Depends(get_current_user)) -> ListSpacesResponse:
    with get_connection() as conn:
        return ListSpacesResponse(items=[_space(x) for x in service.list_spaces(conn,user.user_id)])

@router.post("", response_model=SpaceResponse, status_code=201)
def create_space(payload: CreateSpaceRequest, user: AuthenticatedUser = Depends(get_current_user)) -> SpaceResponse:
    with get_connection() as conn:
        row=service.create_space(conn,user.user_id,payload.name,payload.description); conn.commit()
        return _space(row)

@router.get("/{space_id}", response_model=SpaceResponse)
def get_space(space_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> SpaceResponse:
    with get_connection() as conn: return _space(service.get_space(conn,space_id,user.user_id))

@router.patch("/{space_id}", response_model=SpaceResponse)
def update_space(space_id: UUID, payload: UpdateSpaceRequest, user: AuthenticatedUser = Depends(get_current_user)) -> SpaceResponse:
    with get_connection() as conn:
        row=service.update_space(conn,space_id,user.user_id,payload.name,payload.description,payload.model_fields_set); conn.commit()
        return _space(row)

@router.delete("/{space_id}", status_code=204)
def delete_space(space_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> Response:
    with get_connection() as conn: service.delete_space(conn,space_id,user.user_id); conn.commit()
    return Response(status_code=204)

@router.get("/{space_id}/items", response_model=ListItemsResponse)
def list_items(space_id: UUID, user: AuthenticatedUser = Depends(get_current_user), limit: int = Query(50,ge=1,le=200), offset: int = Query(0,ge=0), q: str | None = None, content_type: str | None = None, source_section: str | None = None, sort: str = "added") -> ListItemsResponse:
    with get_connection() as conn: rows=service.list_items(conn,space_id,user.user_id,limit=limit,offset=offset,q=q,content_type=content_type,source_section=source_section,sort=sort)
    return ListItemsResponse(items=[ItemResponse(id=str(r["id"]),category_id=r["category_id"],content_type=r["content_type"],title=r.get("title"),source_url=r.get("source_url"),source_domain=r.get("source_domain"),source_section=r.get("source_section"),extracted_text=r.get("extracted_text"),created_at=r["created_at"].isoformat(),updated_at=r["updated_at"].isoformat()) for r in rows])

@router.post("/{space_id}/items", status_code=204)
def add_items(space_id: UUID,payload: AddSpaceItemsRequest,user: AuthenticatedUser=Depends(get_current_user)) -> Response:
    with get_connection() as conn: service.add_items(conn,space_id,user.user_id,payload.item_ids); conn.commit()
    return Response(status_code=204)

@router.delete("/{space_id}/items/{item_id}",status_code=204)
def remove_item(space_id: UUID,item_id: UUID,user: AuthenticatedUser=Depends(get_current_user)) -> Response:
    with get_connection() as conn: service.remove_item(conn,space_id,item_id,user.user_id); conn.commit()
    return Response(status_code=204)
