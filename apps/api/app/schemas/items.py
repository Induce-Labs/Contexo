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
    extraction_provenance_status: str | None = None
    extraction_provenance_warning: str | None = None
    created_at: str
    updated_at: str
    # A Notion page that lives inside another imported page (cards colour it differently).
    notion_subpage: bool = False


class ListItemsResponse(BaseModel):
    items: list[ItemResponse]


class RecentItemResponse(ItemResponse):
    activity_at: str


class ListRecentsResponse(BaseModel):
    items: list[RecentItemResponse]


class SearchResponse(BaseModel):
    query: str
    items: list[ItemResponse]


class ItemText(BaseModel):
    text: str
    truncated: bool


class ItemDocumentText(ItemText):
    space_names: list[str]


class ItemSpaceRef(BaseModel):
    id: str
    name: str


class ItemDetailResponse(BaseModel):
    item: ItemResponse
    has_file: bool
    preview_url: str | None = None
    spaces: list[ItemSpaceRef]
    saved_text: ItemText | None = None
    documents: list[ItemDocumentText]


class UpdateItemTitleRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Title cannot be empty.")
        return cleaned


class CreateItemRequest(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    # Instagram CDN file URLs are often longer than a normal page URL.
    source_url: str | None = Field(default=None, max_length=65536)
    extracted_text: str | None = None
    # Page, PDF, or file text for search. Preview image URLs stay in extracted_text.
    indexed_text: str | None = None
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

    @field_validator("indexed_text", mode="before")
    @classmethod
    def cap_indexed_text(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = " ".join(value.split()).replace("\x00", "")
        if not cleaned:
            return None
        return cleaned[:20000]
