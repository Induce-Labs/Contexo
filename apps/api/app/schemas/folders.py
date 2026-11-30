"""Schemas for folders."""

from pydantic import BaseModel, Field


class FolderResponse(BaseModel):
    id: str
    category_id: str
    parent_folder_id: str | None = None
    name: str
    item_count: int = 0
    created_at: str
    updated_at: str


class ListFoldersResponse(BaseModel):
    items: list[FolderResponse]


class CreateFolderRequest(BaseModel):
    category_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    parent_folder_id: str | None = None


class AddFolderItemRequest(BaseModel):
    item_id: str


class MoveFolderItemRequest(BaseModel):
    item_id: str
    from_folder_id: str | None = None


class UploadIntoFolderRequest(BaseModel):
    filename: str | None = Field(default=None, max_length=255)
    mime_type: str | None = Field(default=None, max_length=255)
    title: str | None = Field(default=None, max_length=500)
    source_url: str | None = Field(default=None, max_length=2048)
