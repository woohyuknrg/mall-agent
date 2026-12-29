import json
from typing import Any

import httpx
from agents import function_tool

from agent_service.core.config import get_settings


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.mall_service_url,
        timeout=settings.mall.timeout_seconds,
    ) as client:
        response = await client.get(path, params=params)
        response.raise_for_status()
        return response.json()


@function_tool
async def search_products(
    max_price: int | None = None,
    min_price: int | None = None,
    keyword: str = "",
    use_case: str = "",
) -> str:
    """Search mock products by CNY budget, keyword, and use case such as 开发 or 游戏."""
    params: dict[str, Any] = {}
    if max_price is not None:
        params["max_price"] = max_price
    if min_price is not None:
        params["min_price"] = min_price
    if keyword.strip():
        params["keyword"] = keyword.strip()
    if use_case.strip():
        params["use_case"] = use_case.strip()
    products = await _get("/api/v1/products", params)
    return json.dumps(products, ensure_ascii=False)


@function_tool
async def get_product_detail(sku: str) -> str:
    """Get the full mock product detail for a SKU, including price, stock, and highlights."""
    product = await _get(f"/api/v1/products/{sku}")
    return json.dumps(product, ensure_ascii=False)


@function_tool
async def get_product_inventory(sku: str) -> str:
    """Get the current mock inventory for a product SKU."""
    product = await _get(f"/api/v1/products/{sku}")
    return json.dumps(
        {
            "sku": product["sku"],
            "name": product["name"],
            "price": product["price"],
            "stock": product["stock"],
        },
        ensure_ascii=False,
    )
