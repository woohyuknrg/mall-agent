from typing import Literal

from pydantic import BaseModel, Field


class CategorySummary(BaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)


class CategoryAttributeDefinition(BaseModel):
    key: str
    label: str
    value_type: Literal["enum", "number", "text"] = "enum"
    options: list[str] = Field(default_factory=list)
    required: bool = False
    unit: str | None = None


class CategoryAttributesResponse(BaseModel):
    category: str
    attributes: list[str]
    definitions: list[CategoryAttributeDefinition]
