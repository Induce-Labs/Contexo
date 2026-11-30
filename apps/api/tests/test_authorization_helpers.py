from __future__ import annotations

from app.core.authorization import assert_owner, provider_scopes
from app.core.errors import ForbiddenError, NotFoundError
import pytest


def test_assert_owner_allows_matching_user() -> None:
    assert_owner(resource_user_id="user-a", requester_user_id="user-a", resource_label="item")


def test_assert_owner_forbids_other_user() -> None:
    with pytest.raises(ForbiddenError):
        assert_owner(resource_user_id="user-b", requester_user_id="user-a", resource_label="item")


def test_assert_owner_missing_is_not_found() -> None:
    with pytest.raises(NotFoundError):
        assert_owner(resource_user_id=None, requester_user_id="user-a", resource_label="item")


def test_provider_scopes_are_least_privilege() -> None:
    scopes = provider_scopes("google_drive")
    assert scopes == ("https://www.googleapis.com/auth/drive.readonly",)
