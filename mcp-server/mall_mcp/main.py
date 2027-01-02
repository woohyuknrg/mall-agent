"""Streamable HTTP MCP server forwarding only explicitly registered mall operations."""

from typing import Annotated, Any

import httpx2
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.requests import Request
from starlette.responses import JSONResponse


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MCP_")

    mall_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8002")
    timeout_seconds: float = Field(default=5, gt=0, le=60)


OrderId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Sku = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def create_app(
    settings: Settings | None = None, *, transport: httpx2.AsyncBaseTransport | None = None
):
    settings = settings or Settings()
    server = MCPServer("mall-mcp", instructions="教学模拟商城，价格与库存均为 Mock 数据。")

    @server.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "mall-mcp"})

    async def request(
        path: str,
        *,
        ctx: Context | None = None,
        params: dict | None = None,
        draft: dict | None = None,
    ) -> Any:
        headers = {}
        if ctx is not None:
            user_id = (ctx.headers or {}).get("x-user-id")
            if not user_id:
                raise ValueError("需要 X-User-Id 请求头")
            headers["X-User-Id"] = user_id
        try:
            async with httpx2.AsyncClient(
                base_url=str(settings.mall_url),
                timeout=settings.timeout_seconds,
                trust_env=False,
                transport=transport,
            ) as client:
                response = await client.request(
                    "POST" if draft else "GET",
                    "/api/v1" + path,
                    headers=headers,
                    params=params,
                    json=draft,
                )
        except httpx2.HTTPError as exc:
            raise ValueError("无法连接 mall-service，请检查商城地址和运行状态") from exc
        if response.is_server_error:
            raise ValueError("mall-service 暂时不可用")
        if not response.is_success:
            detail = response.json().get("detail")
            raise ValueError(detail if isinstance(detail, str) else "请求参数无效")
        return response.json()

    @server.tool(annotations=READ_ONLY)
    async def search_products(
        max_price: int | None = None,
        min_memory_gb: int | None = None,
        max_weight_kg: float | None = None,
        min_price: int | None = None,
        keyword: str = "",
        tags: list[str] | None = None,
        use_case: str = "",
        brand: str = "",
        category: str = "",
        color: str = "",
        memory_size: str = "",
        in_stock_only: bool = False,
    ) -> list[dict[str, Any]]:
        """按预算（元）、关键词、用途和库存筛选模拟商品。"""
        filters = {
            "max_price": max_price,
            "min_memory_gb": min_memory_gb,
            "max_weight_kg": max_weight_kg,
            "min_price": min_price,
            "keyword": keyword,
            "tags": tags,
            "use_case": use_case,
            "brand": brand,
            "category": category,
            "color": color,
            "memory_size": memory_size,
            "in_stock_only": in_stock_only,
        }
        return await request(
            "/products", params={k: v for k, v in filters.items() if v is not None}
        )

    @server.tool(annotations=READ_ONLY)
    async def get_product_detail(sku: Sku) -> dict[str, Any]:
        """按 SKU 查看模拟商品详情、价格和卖点。"""
        return await request("/products/" + sku)

    @server.tool(annotations=READ_ONLY)
    async def get_product_inventory(sku: Sku) -> dict[str, Any]:
        """按 SKU 核对模拟库存。"""
        product = await get_product_detail(sku)
        return {key: product[key] for key in ("sku", "name", "price", "stock")}

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, open_world_hint=False))
    async def prepare_order(
        ctx: Context,
        conversation_id: str,
        sku: Sku,
        quantity: int = 1,
        ttl_seconds: int = 900,
    ) -> dict[str, Any]:
        """准备模拟订单草稿，会替换同会话旧草稿。不会创建订单或支付。需要 X-User-Id。"""
        return await request(
            "/order-drafts",
            ctx=ctx,
            draft={
                "conversation_id": conversation_id,
                "sku": sku,
                "quantity": quantity,
                "ttl_seconds": ttl_seconds,
            },
        )

    @server.tool(annotations=READ_ONLY)
    async def list_orders(ctx: Context) -> list[dict[str, Any]]:
        """列出 X-User-Id 对应用户的模拟订单。"""
        return await request("/orders", ctx=ctx)

    @server.tool(annotations=READ_ONLY)
    async def get_order(ctx: Context, order_id: OrderId) -> dict[str, Any]:
        """按订单号查询 X-User-Id 对应用户的模拟订单详情。"""
        return await request("/orders/" + order_id, ctx=ctx)

    return server.streamable_http_app(stateless_http=True, json_response=True)


app = create_app()
