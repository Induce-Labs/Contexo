"""Schemas for saved items and search."""

from pydantic import BaseModel, Field, field_validator


class ItemResponse(BaseModel):
    id: str
    category_id: str
    content_type: str
    title: str | None = None
    source_url: str | None = None
    source_domain: str | None = None
    source_section: str | None = None
    extracted_text: str | None = None
    created_at: str
    updated_at: str


class ListItemsResponse(BaseModel):
    items: list[ItemResponse]


class SearchResponse(BaseModel):
    query: str
    items: list[ItemResponse]


class CreateItemRequest(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    # Instagram CDN file URLs are often longer than a normal page URL.
    source_url: str | None = Field(default=None, max_length=65536)
    extracted_text: str | None = None
    mime_type: str | None = Field(default=None, max_length=255)
    content_type_hint: str | None = Field(default=None, max_length=32)
    has_selected_text: bool = False

    @field_validator("title", mode="before")
    @classmethod
    def truncate_title(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = " ".join(value.split())
            if len(cleaned) > 500:
                return f"{cleaned[:497]}..."
            return cleaned
        return value
