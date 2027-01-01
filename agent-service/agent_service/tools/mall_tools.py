import json
from dataclasses import dataclass
from typing import Any

import httpx
from agents import RunContextWrapper, function_tool
from agents.mcp import MCPServer

from agent_service.core.config import MallServiceConfig
from agent_service.models.chat import OrderPreview
from agent_service.models.spec import ProcurementSpec
from agent_service.services.spec_evaluator import budget_query_bounds, filter_and_rank_products


@dataclass(frozen=True)
class ShoppingContext:
    user_id: str
    conversation_id: str
    mall: MallServiceConfig
    server: MCPServer | None = None
    spec: ProcurementSpec | None = None


async def _get(shopping: ShoppingContext, path: str, params: dict[str, Any] | None = None) -> Any:
    async with httpx.AsyncClient(
        base_url=shopping.mall.base_url,
        timeout=shopping.mall.timeout_seconds,
    ) as client:
        response = await client.get(path, params=params)
        response.raise_for_status()
        return response.json()


def _mcp_result_list(result: Any) -> list[dict[str, Any]]:
    if result.is_error:
        raise ValueError(result.content[0].text)
    data = result.structured_content
    if isinstance(data, dict) and isinstance(data.get("result"), list):
        data = data["result"]
    if not isinstance(data, list):
        raise TypeError("商城搜索返回格式不正确")
    return data


@function_tool
async def search_products(
    ctx: RunContextWrapper[ShoppingContext],
    keyword: str = "",
    use_case: str = "",
) -> str:
    """按当前已保存的采购 SPEC 自动过滤和排序商品；keyword 只用于进一步缩小范围。"""
    shopping = ctx.context
    spec = shopping.spec
    if spec is not None and not spec.category:
        return json.dumps([], ensure_ascii=False)
    lower, upper = budget_query_bounds(spec)
    if lower is not None and upper is not None and lower > upper:
        return json.dumps([], ensure_ascii=False)

    arguments: dict[str, Any] = {}
    if lower is not None:
        arguments["min_price"] = lower
    if upper is not None:
        arguments["max_price"] = upper
    if spec and spec.category:
        arguments["category"] = spec.category
    if keyword.strip():
        arguments["keyword"] = keyword.strip()

    if shopping.server:
        try:
            result = await shopping.server.call_tool("search_products", arguments)
            products = _mcp_result_list(result)
        except Exception:  # noqa: BLE001 - MCP transports raise SDK-specific error groups
            return json.dumps({"error": "商城搜索暂时不可用"}, ensure_ascii=False)
    else:
        products = await _get(shopping, "/api/v1/products", arguments)
        if not isinstance(products, list):
            return json.dumps({"error": "商城搜索返回格式不正确"}, ensure_ascii=False)

    ranked = filter_and_rank_products(
        products,
        spec,
        fallback_use_case=use_case,
    )
    return json.dumps(ranked, ensure_ascii=False)


@function_tool
async def get_product_detail(ctx: RunContextWrapper[ShoppingContext], sku: str) -> str:
    """Get the full mock product detail for a SKU, including price, stock, brand, and specs."""
    product = await _get(ctx.context, f"/api/v1/products/{sku}")
    return json.dumps(product, ensure_ascii=False)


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
async def get_product_inventory(ctx: RunContextWrapper[ShoppingContext], sku: str) -> str:
    """Get the current mock inventory for a product SKU."""
    product = await _get(ctx.context, f"/api/v1/products/{sku}")
    return json.dumps(
        {
            "sku": product["sku"],
            "name": product["name"],
            "price": product["price"],
            "stock": product["stock"],
        },
        ensure_ascii=False,
    )
