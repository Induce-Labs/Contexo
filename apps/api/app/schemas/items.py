"""Schemas for saved items and search."""

from pydantic import BaseModel, Field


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
    source_url: str | None = Field(default=None, max_length=2048)
    extracted_text: str | None = None
    mime_type: str | None = Field(default=None, max_length=255)
    content_type_hint: str | None = Field(default=None, max_length=32)
    has_selected_text: bool = False
