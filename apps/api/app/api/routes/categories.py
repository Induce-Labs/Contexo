"""Predefined categories and Links source-section summaries."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.schemas.categories import (
    CategoryResponse,
    ListCategoriesResponse,
    ListSourceSectionsResponse,
    SourceSectionResponse,
)
from app.services import items as items_service

router = APIRouter(prefix="/categories", tags=["categories"])

SOURCE_SECTION_LABELS = {
    "linkedin": "LinkedIn",
    "youtube": "YouTube",
    "x": "X",
    "instagram": "Instagram",
    "websites": "Websites",
    "others": "Others",
}


@router.get("", response_model=ListCategoriesResponse)
def list_categories(
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListCategoriesResponse:
    with get_connection() as conn:
        counts = items_service.count_items_by_category(conn, user_id=user.user_id)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, sort_order
                FROM categories
                ORDER BY sort_order ASC, id ASC
                """
            )
            rows = cur.fetchall()
    return ListCategoriesResponse(
        items=[
            CategoryResponse(
                id=row["id"],
                name=row["name"],
                sort_order=row["sort_order"],
                item_count=counts.get(row["id"], 0),
            )
            for row in rows
        ]
    )


@router.get("/links/source-sections", response_model=ListSourceSectionsResponse)
def list_link_source_sections(
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListSourceSectionsResponse:
    with get_connection() as conn:
        counts = items_service.count_link_source_sections(conn, user_id=user.user_id)
    return ListSourceSectionsResponse(
        category_id="links",
        items=[
            SourceSectionResponse(
                id=section_id,
                name=label,
                item_count=counts.get(section_id, 0),
            )
            for section_id, label in SOURCE_SECTION_LABELS.items()
        ],
    )
