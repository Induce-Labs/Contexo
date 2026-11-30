"""Schemas for predefined categories and Links source sections."""

from pydantic import BaseModel


class CategoryResponse(BaseModel):
    id: str
    name: str
    sort_order: int
    item_count: int


class ListCategoriesResponse(BaseModel):
    items: list[CategoryResponse]


class SourceSectionResponse(BaseModel):
    id: str
    name: str
    item_count: int


class ListSourceSectionsResponse(BaseModel):
    category_id: str
    items: list[SourceSectionResponse]
