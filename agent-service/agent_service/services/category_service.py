from __future__ import annotations

import httpx

from agent_service.core.config import Settings
from agent_service.models.category import CategoryAttributesResponse, CategorySummary


async def _get(settings: Settings, path: str) -> object:
    async with httpx.AsyncClient(
        base_url=settings.mall.base_url,
        timeout=settings.mall.timeout_seconds,
    ) as client:
        response = await client.get(path)
        response.raise_for_status()
        return response.json()


async def list_categories(settings: Settings) -> list[CategorySummary]:
    payload = await _get(settings, "/api/v1/categories")
    if not isinstance(payload, list):
        raise TypeError("商城类目接口返回格式不正确")
    return [CategorySummary.model_validate(item) for item in payload]


async def get_category_attributes(
    category: str, settings: Settings
) -> CategoryAttributesResponse:
    payload = await _get(settings, f"/api/v1/categories/{category}/attributes")
    return CategoryAttributesResponse.model_validate(payload)
