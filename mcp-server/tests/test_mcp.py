import asyncio
import json

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from mall_mcp.main import Settings, create_app

BASE = "http://127.0.0.1:8003"


def test_tools_forward_only_allowed_paths_and_user_header():
    received = []
    product = {"sku": "NB-B26", "name": "极光", "price": 9199, "stock": 12}
    order_id = "a" * 32

    def upstream(request):
        received.append(request)
        assert request.url.host == "upstream.test"
        assert "authorization" not in request.headers
        if request.url.path == "/api/v1/products":
            assert request.url.params["use_case"] == "游戏"
            assert request.url.params["brand"] == "极光"
            assert request.url.params["min_memory_gb"] == "16"
            assert request.url.params["max_weight_kg"] == "2.0"
            assert "min_price" not in request.url.params
            return httpx2.Response(200, json=[product])
        if request.url.path == "/api/v1/products/NB-B26":
            return httpx2.Response(200, json=product)
        if request.url.path == "/api/v1/products/OFFLINE":
            raise httpx2.ConnectError("offline")
        if request.url.path == "/api/v1/order-drafts":
            assert request.method == "POST"
            assert request.headers["x-user-id"] == "test-user-A"
            assert json.loads(request.content) == {
                "sku": "NB-B26",
                "quantity": 2,
                "conversation_id": "test-chat",
                "ttl_seconds": 900,
            }
            return httpx2.Response(200, json={"draft_id": "b" * 32})
        if request.url.path == "/api/v1/orders/" + order_id:
            return httpx2.Response(200, json={"order_id": order_id})
        if request.url.path == "/api/v1/orders":
            assert request.headers["x-user-id"] == "test-user-B"
            return httpx2.Response(200, json=[])
        return httpx2.Response(404, json={"detail": "商品不存在"})

    app = create_app(
        Settings(mall_url="http://upstream.test"), transport=httpx2.MockTransport(upstream)
    )

    async def scenario():
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url=BASE,
                headers={"Authorization": "test"},
            ) as http,
            Client(streamable_http_client(BASE + "/mcp", http_client=http)) as client,
        ):
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert names == {
                "search_products",
                "get_product_detail",
                "get_product_inventory",
                "list_orders",
                "get_order",
                "prepare_order",
            }
            assert (await client.call_tool("list_orders")).is_error
            assert not received
            result = await client.call_tool(
                "search_products",
                {
                    "use_case": "游戏",
                    "brand": "极光",
                    "min_memory_gb": 16,
                    "max_weight_kg": 2.0,
                },
            )
            assert result.structured_content["result"] == [product]
            for tool in ("get_product_detail", "get_product_inventory"):
                detail = await client.call_tool(tool, {"sku": "NB-B26"})
                assert detail.structured_content == product
            for sku in ("UNKNOWN", "OFFLINE"):
                assert (await client.call_tool("get_product_detail", {"sku": sku})).is_error
            http.headers["X-User-Id"] = "test-user-A"
            draft = await client.call_tool(
                "prepare_order", {"sku": "NB-B26", "conversation_id": "test-chat", "quantity": 2}
            )
            assert draft.structured_content["draft_id"] == "b" * 32
            order = await client.call_tool("get_order", {"order_id": order_id})
            assert order.structured_content["order_id"] == order_id
            http.headers["X-User-Id"] = "test-user-B"
            assert (await client.call_tool("list_orders")).structured_content["result"] == []

    asyncio.run(scenario())
