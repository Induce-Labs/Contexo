import asyncio
import json
import time
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Response
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import NotFoundError
from app.schemas.items import ItemResponse, ListItemsResponse
from app.schemas.spaces import AddSpaceFolderRequest, AddSpaceItemsRequest, CreateSpaceRequest, ListSpacesResponse, SpaceResponse, UpdateSpaceRequest
from app.services import spaces as service
from app.services import pipeline_status
from app.services import space_events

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
def list_items(space_id: UUID, response: Response, user: AuthenticatedUser = Depends(get_current_user), limit: int = Query(50,ge=1,le=200), offset: int = Query(0,ge=0), q: str | None = None, content_type: str | None = None, source_section: str | None = None, sort: str = "added") -> ListItemsResponse:
    started=time.perf_counter()
    with get_connection() as conn: rows=service.list_items(conn,space_id,user.user_id,limit=limit,offset=offset,q=q,content_type=content_type,source_section=source_section,sort=sort)
    response.headers["X-Response-Rows"]=str(len(rows))
    response.headers["X-Database-Work-Ms"]=str(max(0,int((time.perf_counter()-started)*1000)))
    response.headers["X-Large-Content-Fields"]="full_extracted_text,extraction_data excluded; text preview capped at 500 characters"
    return ListItemsResponse(items=[ItemResponse(id=str(r["id"]),category_id=r["category_id"],content_type=r["content_type"],title=r.get("title"),source_url=r.get("source_url"),source_domain=r.get("source_domain"),source_section=r.get("source_section"),extracted_text=r.get("extracted_text"),extraction_provenance_status=r.get("extraction_provenance_status"),extraction_provenance_warning=_provenance_warning(r.get("extraction_provenance_status")),created_at=r["created_at"].isoformat(),updated_at=r["updated_at"].isoformat(),notion_subpage=bool(r.get("notion_subpage"))) for r in rows])


def _provenance_warning(status: str | None) -> str | None:
    if status == "provider_unverified":
        return "The provider fetched the source URL directly. Exact source bytes were not independently captured, so this result cannot be reused as an exact-input match."
    if status == "legacy_unverified":
        return "This legacy extraction has no verified immutable source-input record."
    return None

@router.post("/{space_id}/items", status_code=204)
def add_items(space_id: UUID,payload: AddSpaceItemsRequest,user: AuthenticatedUser=Depends(get_current_user)) -> Response:
    # A worker finishing one of these items can deadlock with this request. A deadlocked transaction is
    # rolled back whole and adding is idempotent, so it is safe to run again.
    for attempt in range(3):
        try:
            with get_connection() as conn: service.add_items(conn,space_id,user.user_id,payload.item_ids); conn.commit()
            break
        except psycopg.errors.DeadlockDetected:
            if attempt == 2:
                raise
    space_events.publish(str(space_id))
    return Response(status_code=204)

@router.delete("/{space_id}/items/{item_id}",status_code=204)
def remove_item(space_id: UUID,item_id: UUID,user: AuthenticatedUser=Depends(get_current_user)) -> Response:
    with get_connection() as conn: service.remove_item(conn,space_id,item_id,user.user_id); conn.commit()
    space_events.publish(str(space_id))
    return Response(status_code=204)

@router.get("/{space_id}/folders")
def list_folders(space_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn: rows=service.list_folders(conn,space_id,user.user_id)
    return {"items":[{"id":str(r["id"]),"name":r["name"],"provider":r["provider"],"item_count":r["item_count"],"added_at":r["added_at"].isoformat()} for r in rows]}

@router.post("/{space_id}/folders", status_code=204)
def add_folder(space_id: UUID, payload: AddSpaceFolderRequest, user: AuthenticatedUser = Depends(get_current_user)) -> Response:
    with get_connection() as conn: service.add_folder(conn,space_id,user.user_id,payload.folder_id); conn.commit()
    return Response(status_code=204)

@router.delete("/{space_id}/folders/{folder_id}", status_code=204)
def remove_folder(space_id: UUID, folder_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> Response:
    with get_connection() as conn: service.remove_folder(conn,space_id,folder_id,user.user_id); conn.commit()
    return Response(status_code=204)

def _space_extraction_status(space_id: UUID, user_id: str) -> dict:
    with get_connection() as conn:
        service._space(conn,space_id,user_id)
        with conn.cursor() as cur:
            cur.execute("""SELECT si.item_id,i.title,e.id AS extraction_id,e.extraction_type,
                           sx.status,COALESCE(sx.stage,'queued') AS stage,i.content_type,i.source_url IS NOT NULL AS has_url,
                           EXISTS(SELECT 1 FROM content_versions v WHERE v.owner_id=i.owner_id AND v.item_id=i.id
                                  AND btrim(COALESCE(v.capture_metadata->>'text',''))<>'') AS has_saved_text,
                           EXISTS(SELECT 1 FROM uploaded_assets a WHERE a.owner_id=i.owner_id AND a.item_id=i.id) AS has_file,
                           EXISTS(SELECT 1 FROM extraction_jobs j WHERE j.extraction_id=sx.extraction_id
                                  AND j.status='pending' AND j.attempts>0) AS retry_scheduled,
                           d.attempts AS indexing_attempts,
                           sx.posts_total,sx.posts_completed,sx.reels_total,sx.reels_completed,
                           sx.pages_total,sx.pages_completed,r.data #>> '{extraction,message}' AS message,
                           r.id IS NOT NULL AS has_extracted_content,
                           d.status AS indexing_status,d.stage AS indexing_stage,d.last_error AS indexing_error,
                           sx.last_error,sx.extracted_at,COALESCE(sx.updated_at,si.added_at) AS updated_at
                           FROM space_saved_items si
                           LEFT JOIN space_item_extraction_states sx ON sx.space_id=si.space_id AND sx.item_id=si.item_id
                           JOIN saved_items i ON i.id=si.item_id
                           LEFT JOIN extraction_identities e ON e.id=sx.extraction_id
                           LEFT JOIN extraction_results r ON r.owner_id=e.owner_id AND r.extraction_id=e.id
                                AND r.id=COALESCE(sx.pinned_result_id,e.current_result_id)
                           LEFT JOIN content_derivation_jobs d ON (d.owner_id,d.result_id)=(r.owner_id,r.id)
                           WHERE si.space_id=%s ORDER BY COALESCE(sx.updated_at,si.added_at) DESC""", (space_id,))
            rows=cur.fetchall()
    for r in rows:
        r["status"]=pipeline_status.extraction_status(r["status"],retry_scheduled=r.pop("retry_scheduled"),
            no_text=r["indexing_status"]=="skipped",
            extractable=pipeline_status.extractable(r.pop("content_type"),has_url=r.pop("has_url"),
                has_saved_text=r.pop("has_saved_text"),has_file=r.pop("has_file")))
        r["indexing_status"]=pipeline_status.indexing_status(r["indexing_status"],r.pop("indexing_attempts"))
    return {"items":[{**r,"item_id":str(r["item_id"]),"extraction_id":str(r["extraction_id"]) if r["extraction_id"] else None,"extracted_at":r["extracted_at"].isoformat() if r["extracted_at"] else None,"updated_at":r["updated_at"].isoformat()} for r in rows]}


@router.get("/{space_id}/extractions")
def list_extractions(space_id: UUID, response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    started=time.perf_counter()
    result=_space_extraction_status(space_id,user.user_id)
    response.headers["X-Response-Rows"]=str(len(result["items"]))
    response.headers["X-Database-Work-Ms"]=str(max(0,int((time.perf_counter()-started)*1000)))
    response.headers["X-Large-Content-Fields"]="data,extracted_text excluded"
    response.headers["Cache-Control"]="no-store"
    return result


@router.get("/{space_id}/items/{item_id}/extraction/content")
def get_extraction_content(space_id: UUID, item_id: UUID, user: AuthenticatedUser = Depends(get_current_user), response: Response = None) -> dict:
    with get_connection() as conn:
        service._space(conn, space_id, user.user_id)
        row = conn.execute(
            """SELECT coalesce(nullif(r.extracted_text,''), r.data #>> '{data,markdown}', r.data->>'markdown') AS text,
                      e.source_url, r.provenance_status
               FROM space_item_extraction_states sx
               JOIN space_saved_items si ON (si.space_id,si.item_id)=(sx.space_id,sx.item_id)
               JOIN extraction_identities e ON (e.owner_id,e.id)=(sx.owner_id,sx.extraction_id)
               -- Identical files share a result, so it may have been produced by another copy.
               JOIN extraction_results r ON (r.owner_id,r.extraction_id)=(sx.owner_id,e.id)
                 AND r.id=coalesce(sx.pinned_result_id,e.current_result_id)
               WHERE sx.space_id=%s AND sx.item_id=%s""",
            (space_id, item_id),
        ).fetchone()
    if not row:
        raise NotFoundError("Extraction content is unavailable for this Space item.")
    if response is not None:
        response.headers["Cache-Control"]="no-store"
    return {"text": row["text"], "source_url": row["source_url"],
            "provenance_status": row["provenance_status"],
            "provenance_warning": _provenance_warning(row["provenance_status"])}


@router.get("/{space_id}/extractions/events")
async def stream_extraction_status(space_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> StreamingResponse:
    # Authorize before opening the stream so callers receive normal HTTP errors.
    with get_connection() as conn:
        service._space(conn,space_id,user.user_id)
    subscription=space_events.subscribe(str(space_id))

    async def events():
        try:
            initial=await run_in_threadpool(_space_extraction_status,space_id,user.user_id)
            yield f"event: status\ndata: {json.dumps(initial,separators=(',',':'))}\n\n"
            while True:
                try:
                    await asyncio.wait_for(subscription.queue.get(),timeout=15)
                except asyncio.TimeoutError:
                    # Keep proxies from closing idle streams without querying Neon.
                    yield ": keep-alive\n\n"
                    continue
                latest=await run_in_threadpool(_space_extraction_status,space_id,user.user_id)
                yield f"event: status\ndata: {json.dumps(latest,separators=(',',':'))}\n\n"
        finally:
            space_events.unsubscribe(subscription)

    return StreamingResponse(events(),media_type="text/event-stream",headers={
        "Cache-Control":"no-cache, no-transform",
        "X-Accel-Buffering":"no",
        "X-Large-Content-Fields":"data,extracted_text excluded",
    })

@router.post("/{space_id}/items/{item_id}/extraction/refresh", status_code=202)
def refresh_extraction(space_id: UUID, item_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    affected_space_ids: list[str] = []
    with get_connection() as conn:
        service._space(conn,space_id,user.user_id)
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM spaces WHERE id=%s FOR UPDATE", (space_id,))
            service._lock_extraction_memberships(cur, [item_id])
            cur.execute("""SELECT sx.extraction_id,e.extraction_type,x.id AS input_binding_id,
                                  x.item_id,x.content_version_id
                           FROM space_item_extraction_states sx JOIN saved_items i ON i.id=sx.item_id
                           JOIN extraction_identities e ON e.id=sx.extraction_id
                           JOIN extraction_input_bindings x ON x.extraction_id=e.id AND x.item_id=i.id
                           WHERE sx.space_id=%s AND sx.item_id=%s AND i.user_id=%s
                             AND x.content_version_id=(SELECT v.id FROM content_versions v WHERE v.owner_id=i.owner_id AND v.item_id=i.id ORDER BY v.version_no DESC LIMIT 1)
                           """, (space_id,item_id,user.user_id))
            row=cur.fetchone()
            if not row or not row["extraction_id"]:
                from app.core.errors import AppError
                raise AppError("Extraction not found",code="not_found",status_code=404)
            extraction_id=row["extraction_id"]
            # Coalesce repeated refresh requests with existing queued or running work.
            # Retain the processing mode of the previous job on a new refresh.
            cur.execute("""INSERT INTO extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,processing_mode)
                           VALUES(%s,%s,%s,%s,COALESCE((SELECT processing_mode FROM extraction_jobs
                               WHERE extraction_id=%s ORDER BY created_at DESC,id DESC LIMIT 1),'legacy'))
                           ON CONFLICT DO NOTHING RETURNING id""",
                        (extraction_id,row["input_binding_id"],row["item_id"],row["content_version_id"],extraction_id))
            if cur.fetchone() is None:
                return {"status":"pending"}
            cur.execute("UPDATE extraction_identities SET status='pending',last_error=NULL,stage='queued',posts_completed=0,reels_completed=0,pages_total=0,pages_completed=0,updated_at=now() WHERE id=%s", (extraction_id,))
            cur.execute("UPDATE space_item_extraction_states SET status='pending',last_error=NULL,stage='queued',posts_completed=0,reels_completed=0,pages_total=0,pages_completed=0,updated_at=now() WHERE extraction_id=%s RETURNING space_id", (extraction_id,))
            affected_space_ids = [str(state["space_id"]) for state in cur.fetchall()]
        conn.commit()
    space_events.publish_many(affected_space_ids)
    return {"status":"pending"}


@router.post("/{space_id}/items/{item_id}/indexing/retry", status_code=202)
def retry_indexing(space_id: UUID, item_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn:
        service._space(conn, space_id, user.user_id)
        with conn.cursor() as cur:
            service._lock_extraction_memberships(cur, [item_id])
            cur.execute("""SELECT d.result_id,d.status FROM space_item_extraction_states sx
                JOIN space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(sx.owner_id,sx.space_id,sx.item_id)
                JOIN extraction_identities e ON (e.owner_id,e.id)=(sx.owner_id,sx.extraction_id)
                JOIN content_derivation_jobs d ON (d.owner_id,d.result_id)=(sx.owner_id,coalesce(sx.pinned_result_id,e.current_result_id))
                WHERE sx.space_id=%s AND sx.item_id=%s""", (space_id,item_id))
            job=cur.fetchone()
            if not job:
                raise NotFoundError("Indexing is unavailable for this Space item.")
            if job["status"] == "dead":
                cur.execute("SELECT extraction_lease.requeue_hierarchical_derivation(%s) AS queued", (job["result_id"],))
                if cur.fetchone()["queued"]:
                    job["status"] = "pending"
        conn.commit()
    space_events.publish(str(space_id))
    return {"status":job["status"]}

@router.get('/{space_id}/brain')
def get_brain(space_id: UUID, user: AuthenticatedUser = Depends(get_current_user),
              limit: int | None = Query(None, ge=1), offset: int = Query(0, ge=0),
              q: str | None = Query(None, max_length=200), content_type: str | None = Query(None, max_length=40)):
    from app.core.config import get_settings
    from app.services import brain
    settings = get_settings()
    with get_connection() as conn:
        return brain.graph(conn, space_id, user.user_id,
                           limit=min(limit or settings.brain_page_size, settings.brain_max_page_size),
                           offset=offset, q=q, content_type=content_type)


@router.get('/{space_id}/brain/search')
def search_brain(space_id: UUID, q: str = Query(..., min_length=1, max_length=200),
                 content_type: str | None = Query(None, max_length=40),
                 user: AuthenticatedUser = Depends(get_current_user)):
    from app.core.config import get_settings
    from app.services import brain
    with get_connection() as conn:
        return brain.graph(conn, space_id, user.user_id, limit=get_settings().brain_search_size, q=q, content_type=content_type)


@router.get('/{space_id}/brain/nodes/{node_id}')
def get_brain_node(space_id: UUID, node_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    from app.services import brain
    with get_connection() as conn:
        return brain.details(conn, space_id, user.user_id, node_id)
