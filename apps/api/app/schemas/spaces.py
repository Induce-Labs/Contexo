from uuid import UUID

from pydantic import BaseModel, Field


class SpaceResponse(BaseModel):
    id: str
    name: str
    description: str | None
    item_count: int = 0
    created_at: str
    updated_at: str


class ListSpacesResponse(BaseModel):
    items: list[SpaceResponse]


class CreateSpaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)


class UpdateSpaceRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)


class AddSpaceItemsRequest(BaseModel):
    item_ids: list[UUID] = Field(min_length=1, max_length=100)


class AddSpaceFolderRequest(BaseModel):
    folder_id: UUID
