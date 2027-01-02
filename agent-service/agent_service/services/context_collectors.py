from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from agent_service.core.config import Settings


@dataclass(frozen=True)
class ContextFetchResult:
    status: str
    payload: Any = None
    error: str | None = None


async def _get_list(
    settings: Settings,
    user_id: str,
    path: str,
    params: dict[str, Any],
) -> ContextFetchResult:
    try:
        async with httpx.AsyncClient(
            base_url=settings.mall.base_url,
            timeout=settings.mall.timeout_seconds,
            headers={"X-User-Id": user_id},
        ) as client:
            response = await client.get(path, params=params)
            if response.status_code >= 500:
                return ContextFetchResult(status="failed", error="商城上下文服务暂时不可用")
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        return ContextFetchResult(status="failed", error=f"查询失败：{type(exc).__name__}")
    if not isinstance(payload, list):
        return ContextFetchResult(status="failed", error="商城上下文返回格式不正确")
    return ContextFetchResult(status="ready" if payload else "empty", payload=payload)


async def fetch_order_history(
    settings: Settings, user_id: str, category: str | None
) -> ContextFetchResult:
    return await _get_list(
        settings,
        user_id,
        "/api/v1/order-history",
        {"category": category or "", "limit": 5},
    )


async def fetch_browsing_history(
    settings: Settings, user_id: str, category: str | None
) -> ContextFetchResult:
    return await _get_list(
        settings,
        user_id,
        "/api/v1/browsing-history",
        {"category": category or "", "limit": 10},
    )


async def fetch_cart(
    settings: Settings, user_id: str, category: str | None
) -> ContextFetchResult:
    return await _get_list(
        settings,
        user_id,
        "/api/v1/cart",
        {"category": category or ""},
    )
