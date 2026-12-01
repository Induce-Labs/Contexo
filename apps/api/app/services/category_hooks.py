"""Post-create hooks per category — keep create_item free of if/elif category trees."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg


def on_item_created(
    conn: psycopg.Connection,
    *,
    user_id: str,
    item_row: dict[str, Any],
) -> None:
    category_id = item_row.get("category_id")
    item_id = item_row["id"]
    if isinstance(item_id, str):
        item_id = UUID(item_id)

    if category_id == "texts":
        # Late import avoids folders <-> items circular dependency.
        from app.services.folders import add_text_item_to_general_folder

        add_text_item_to_general_folder(conn, user_id=user_id, item_id=item_id)
        return

    if category_id == "images":
        from app.services.folders import add_image_item_to_general_folder

        add_image_item_to_general_folder(conn, user_id=user_id, item_id=item_id)
        return

    if category_id == "pdfs":
        from app.services.folders import add_pdf_item_to_general_folder

        add_pdf_item_to_general_folder(conn, user_id=user_id, item_id=item_id)
