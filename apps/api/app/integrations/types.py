"""Provider-neutral representations and failures for sync adapters."""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class ProviderItem:
    provider: str
    external_id: str
    name: str
    type: Literal["file", "folder", "page"]
    mime_type: str | None = None
    parent_external_id: str | None = None
    size: int | None = None
    modified_at: str | None = None
    url: str | None = None


class ProviderError(Exception):
    pass


class CursorInvalid(ProviderError):
    pass


class RevokedAccess(ProviderError):
    pass


class TokenExpired(ProviderError):
    pass


class NotFound(ProviderError):
    pass


class RateLimited(ProviderError):
    def __init__(self, retry_after: int | None = None):
        self.retry_after = retry_after
        super().__init__("Provider rate limit reached")


class ProviderUnavailable(ProviderError):
    pass


class ChangeSource(Protocol):
    def get_changes(self, token: str, root_id: str, cursor: str | None) -> object: ...
