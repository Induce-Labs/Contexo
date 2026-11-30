"""Server-side ownership and authorization helpers.

FastAPI is the authoritative authorization layer. Never trust client-supplied
user IDs; always compare resource.user_id to the verified JWT subject.
"""

from __future__ import annotations

from typing import Any

from app.core.errors import ForbiddenError, NotFoundError

# Provider OAuth scopes for Phase 1 connected apps (identity-only scopes are
# for Neon Auth login; Drive/sync scopes are requested only during connection).
PROVIDER_SCOPES: dict[str, tuple[str, ...]] = {
    "google_drive": ("https://www.googleapis.com/auth/drive.readonly",),
    "notion": ("read_content",),
    "dropbox": ("files.metadata.read", "files.content.read"),
    "onedrive": ("Files.Read",),
}


def assert_owner(
    *,
    resource_user_id: str | None,
    requester_user_id: str,
    resource_label: str = "resource",
) -> None:
    """Raise NotFound when missing, Forbidden when owned by another user."""
    if resource_user_id is None:
        raise NotFoundError(f"{resource_label} not found")
    if resource_user_id != requester_user_id:
        raise ForbiddenError(f"You do not have access to this {resource_label}")


def require_owned_row(
    row: dict[str, Any] | None,
    *,
    requester_user_id: str,
    resource_label: str = "resource",
) -> dict[str, Any]:
    if row is None:
        raise NotFoundError(f"{resource_label} not found")
    assert_owner(
        resource_user_id=str(row.get("user_id")) if row.get("user_id") is not None else None,
        requester_user_id=requester_user_id,
        resource_label=resource_label,
    )
    return row


def provider_scopes(provider: str) -> tuple[str, ...]:
    scopes = PROVIDER_SCOPES.get(provider)
    if scopes is None:
        raise ForbiddenError(f"Unsupported provider: {provider}")
    return scopes
