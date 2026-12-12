"""Owner-scoped connected account endpoints. Secrets are never returned."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import RedirectResponse
import httpx

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection as db_connection
from app.schemas.connections import (
    ConnectionResponse,
    ImportResourcesRequest,
    ImportResourcesResponse,
    ListProviderResourcesResponse,
    ListConnectionsResponse,
    ListSyncSelectionsResponse,
    ProviderResourceResponse,
    ReplaceSelectionsRequest,
    SyncSelectionResponse,
)
from app.services import connections as connections_service
from app.services import provider_oauth
from app.services import provider_resources
from app.core.config import get_settings
from app.core.errors import AppError

router = APIRouter(prefix="/connections", tags=["connections"])

PROVIDER_SLUGS = {"google-drive": "google_drive", "onedrive": "onedrive"}


@router.post("/oauth/{provider}/start")
def start_oauth(provider: str, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    provider_id = PROVIDER_SLUGS.get(provider)
    if not provider_id:
        raise AppError("Unsupported provider.", code="unsupported_provider", status_code=404)
    with db_connection() as conn:
        url = provider_oauth.begin_oauth(conn, provider=provider_id, user_id=user.user_id)
        conn.commit()
    return {"authorization_url": url}


@router.post("/{connection_id}/google-onepick/start")
def start_google_onepick(connection_id: UUID, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    with db_connection() as conn:
        url = provider_oauth.begin_google_onepick(conn, connection_id=str(connection_id), user_id=user.user_id)
        conn.commit()
    return {"authorization_url": url}


@router.post("/{connection_id}/picker-token")
def picker_token(connection_id: UUID, response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    with db_connection() as conn:
        account = connections_service.get_connection_for_user(conn, connection_id=connection_id, user_id=user.user_id)
        if account["provider"] != "google_drive":
            raise AppError("Picker requires Google Drive.", code="wrong_provider", status_code=403)
        _, token = provider_resources._account_and_token(conn, connection_id=connection_id, user_id=user.user_id)
        conn.commit()
    return {"access_token": token}


@router.get("/oauth/{provider}/callback")
def oauth_callback(
    provider: str,
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    picked_file_ids: str | None = Query(default=None),
) -> RedirectResponse:
    provider_id = PROVIDER_SLUGS.get(provider)
    settings = get_settings()
    base = settings.web_app_origin.rstrip("/") + "/connections"
    if not provider_id:
        return RedirectResponse(base + "?provider_result=error&reason=unsupported_provider", status_code=303)
    if error:
        return RedirectResponse(base + "?provider_result=error&reason=authorization_denied", status_code=303)
    if not state or not code:
        return RedirectResponse(base + "?provider_result=error&reason=invalid_callback", status_code=303)
    try:
        with db_connection() as conn:
            if provider_id == "google_drive" and picked_file_ids is not None:
                selected = provider_oauth.finish_google_onepick(conn, state=state, code=code, picked_file_ids=picked_file_ids)
            else:
                provider_oauth.finish_oauth(conn, provider=provider_id, state=state, code=code)
                selected = False
            conn.commit()
    except AppError as exc:
        reason = "account_conflict" if exc.code == "conflict" else "authorization_failed"
        return RedirectResponse(base + f"?provider_result=error&reason={reason}", status_code=303)
    result = "files_selected" if selected else "selection_empty" if picked_file_ids is not None else "connected"
    return RedirectResponse(base + f"?provider_result={result}", status_code=303)


def _to_connection(row: dict) -> ConnectionResponse:
    return ConnectionResponse(
        id=str(row["id"]),
        provider=row["provider"],
        provider_account_id=row.get("provider_account_id"),
        status=row["status"],
        display_name=row.get("display_name"),
        connected_at=row["connected_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
        disconnected_at=row["disconnected_at"].isoformat() if row.get("disconnected_at") else None,
        last_successful_sync_at=(row["last_successful_sync_at"].isoformat()
                                 if row.get("last_successful_sync_at") else None),
    )


@router.get("", response_model=ListConnectionsResponse)
def list_connections(
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListConnectionsResponse:
    with db_connection() as conn:
        rows = connections_service.list_connections_for_user(conn, user_id=user.user_id)
    return ListConnectionsResponse(items=[_to_connection(row) for row in rows])


@router.get("/{connection_id}", response_model=ConnectionResponse)
def get_connection(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ConnectionResponse:
    with db_connection() as conn:
        row = connections_service.get_connection_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
    return _to_connection(row)


@router.post("/{connection_id}/disconnect", response_model=ConnectionResponse)
def disconnect_connection(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ConnectionResponse:
    with db_connection() as conn:
        account = connections_service.get_connection_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
        if account["provider"] in ("google_drive", "notion"):
            try:
                credentials = connections_service.get_provider_credentials_for_user(
                    conn, connection_id=connection_id, user_id=user.user_id
                )
                token = (credentials.get("access_token") if account["provider"] == "notion"
                         else credentials.get("refresh_token") or credentials.get("access_token"))
                if token:
                    if account["provider"] == "google_drive":
                        httpx.post("https://oauth2.googleapis.com/revoke", data={"token": token}, timeout=5, trust_env=False)
                    else:
                        settings = get_settings()
                        if settings.notion_oauth_client_id and settings.notion_oauth_client_secret:
                            httpx.post("https://api.notion.com/v1/oauth/revoke", auth=(settings.notion_oauth_client_id, settings.notion_oauth_client_secret),
                                       json={"token": token}, headers={"Notion-Version": "2025-09-03"}, timeout=5, trust_env=False)
            except Exception:
                # Local disconnect must still complete if remote revocation is unavailable.
                pass
        row = connections_service.disconnect_connection_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
        conn.commit()
    return _to_connection(row)


@router.get("/{connection_id}/selections", response_model=ListSyncSelectionsResponse)
def list_selections(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListSyncSelectionsResponse:
    with db_connection() as conn:
        rows = connections_service.list_sync_selections_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
    return ListSyncSelectionsResponse(
        items=[
            SyncSelectionResponse(
                id=str(row["id"]),
                connected_account_id=str(row["connected_account_id"]),
                external_id=row["external_id"],
                external_path=row.get("external_path"),
                resource_type=row["resource_type"],
                created_at=row["created_at"].isoformat(),
                name=(row.get("metadata") or {}).get("name"),
                mime_type=(row.get("metadata") or {}).get("mime_type"),
            )
            for row in rows
        ]
    )


@router.get("/{connection_id}/resources", response_model=ListProviderResourcesResponse)
def list_provider_resources(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    parent_id: str | None = Query(default=None, max_length=512),
    page_token: str | None = Query(default=None, max_length=4096),
) -> ListProviderResourcesResponse:
    with db_connection() as conn:
        result = provider_resources.list_resources(
            conn, connection_id=connection_id, user_id=user.user_id,
            parent_id=parent_id, page_token=page_token,
        )
        conn.commit()
    return ListProviderResourcesResponse(
        items=[ProviderResourceResponse(**item) for item in result["items"]],
        next_page_token=result["next_page_token"],
    )


@router.put("/{connection_id}/selections", response_model=ListSyncSelectionsResponse)
def replace_connection_selections(
    connection_id: UUID,
    payload: ReplaceSelectionsRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListSyncSelectionsResponse:
    with db_connection() as conn:
        rows = provider_resources.replace_selections(
            conn, connection_id=connection_id, user_id=user.user_id,
            items=[item.model_dump() for item in payload.items],
        )
        conn.commit()
    return ListSyncSelectionsResponse(items=[
        SyncSelectionResponse(
            id=str(row["id"]), connected_account_id=str(row["connected_account_id"]),
            external_id=row["external_id"], external_path=row.get("external_path"),
            resource_type=row["resource_type"], created_at=row["created_at"].isoformat(),
            name=(row.get("metadata") or {}).get("name"),
            mime_type=(row.get("metadata") or {}).get("mime_type"),
        ) for row in rows
    ])


@router.post("/{connection_id}/import", response_model=ImportResourcesResponse)
def import_connection_resources(
    connection_id: UUID,
    payload: ImportResourcesRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ImportResourcesResponse:
    with db_connection() as conn:
        result = provider_resources.import_selected(
            conn, connection_id=connection_id, user_id=user.user_id,
            selection_ids=payload.selection_ids, cursor=payload.cursor,
        )
        conn.commit()
    return ImportResourcesResponse(**result)
