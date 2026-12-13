"""Staged direct Notion OAuth endpoints; existing imports remain available."""

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import RedirectResponse

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.db import get_connection
from app.core.errors import AppError
from app.services import notion_oauth

router = APIRouter(prefix="/connections/notion-direct", tags=["connections"])


@router.post("/start")
def start(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict[str, str]:
    with get_connection() as conn:
        url = notion_oauth.begin(conn, user_id=user.user_id)
        conn.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"authorization_url": url}


@router.get("/callback")
def callback(state: str | None = Query(default=None), code: str | None = Query(default=None),
             error: str | None = Query(default=None)) -> RedirectResponse:
    base = get_settings().web_app_origin.rstrip("/") + "/connections"
    popup = "&notion_popup=1" if state and state.startswith("popup.") else ""
    if error or not state or not code:
        return RedirectResponse(base + "?provider_result=error&reason=authorization_denied" + popup, status_code=303)
    try:
        with get_connection() as conn:
            notion_oauth.finish(conn, state=state, code=code)
            conn.commit()
    except AppError:
        return RedirectResponse(base + "?provider_result=error&reason=authorization_failed" + popup, status_code=303)
    return RedirectResponse(base + "?provider_result=connected" + popup, status_code=303)
