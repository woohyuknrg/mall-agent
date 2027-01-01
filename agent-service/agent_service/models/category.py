from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CategorySummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)


class CategoryAttributeDefinition(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str
    label: str
    value_type: Literal["enum", "number", "text"] = "enum"
    options: list[str] = Field(default_factory=list)
    required: bool = False
    unit: str | None = None


class CategoryAttributesResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: str
    attributes: list[str] = Field(default_factory=list)
    definitions: list[CategoryAttributeDefinition] = Field(default_factory=list)


class CategoryDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str | None = None
    explicit: bool = False
