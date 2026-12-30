import json
from dataclasses import dataclass
from typing import Any

import httpx
from agents import RunContextWrapper, function_tool
from agents.mcp import MCPServer

from agent_service.core.config import MallServiceConfig, get_settings
from agent_service.models.chat import OrderPreview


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


@dataclass(frozen=True)
class ShoppingContext:
    user_id: str
    conversation_id: str
    mall: MallServiceConfig
    server: MCPServer | None = None


@function_tool
async def prepare_order(
    ctx: RunContextWrapper[ShoppingContext], sku: str, quantity: int = 1
) -> str:
    """Prepare one confirmation card. This never creates or pays for an order."""
    shopping = ctx.context
    arguments = {
        "conversation_id": shopping.conversation_id,
        "sku": sku,
        "quantity": quantity,
        "ttl_seconds": shopping.mall.draft_ttl_seconds,
    }
    if shopping.server:
        result = await shopping.server.call_tool("prepare_order", arguments)
        if result.is_error:
            return json.dumps({"error": result.content[0].text}, ensure_ascii=False)
        return OrderPreview.model_validate(result.structured_content).model_dump_json()

    async with httpx.AsyncClient(
        base_url=shopping.mall.base_url, timeout=shopping.mall.timeout_seconds
    ) as client:
        response = await client.post(
            "/api/v1/order-drafts",
            headers={"X-User-Id": shopping.user_id},
            json=arguments,
        )
        if response.status_code in (404, 409):
            return json.dumps({"error": response.json()["detail"]}, ensure_ascii=False)
        response.raise_for_status()
        return OrderPreview.model_validate(response.json()).model_dump_json()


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
