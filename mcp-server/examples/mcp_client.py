"""Run against a running mall-service, without importing its implementation."""

import argparse
import asyncio
import json
from typing import Any

import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client


async def call(client: Client, name: str, **arguments: Any) -> Any:
    result = await client.call_tool(name, arguments)
    if result.is_error:
        raise RuntimeError(f"{name} 调用失败：{result.content[0].text}")
    data = result.structured_content
    print(name, json.dumps(data, ensure_ascii=False, indent=2))
    return data


async def demo(args: argparse.Namespace) -> None:
    headers = {"X-User-Id": args.user_id} if args.user_id else {}
    async with httpx2.AsyncClient(headers=headers, trust_env=False) as http:
        transport = streamable_http_client(args.url, http_client=http)
        async with Client(transport) as client:
            tools = await client.list_tools()
            print("模拟商城工具", ", ".join(tool.name for tool in tools.tools))
            if args.tool:
                await call(client, args.tool, **args.arguments)
                return
            matches = await call(
                client, "search_products", max_price=10000, use_case="游戏", in_stock_only=True
            )
            if matches["result"]:
                sku = matches["result"][0]["sku"]
                await call(client, "get_product_detail", sku=sku)
                await call(client, "get_product_inventory", sku=sku)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="模拟商城 MCP 客户端")
    parser.add_argument("--url", default="http://127.0.0.1:8003/mcp")
    parser.add_argument("--user-id", help="订单工具需要匿名用户标识")
    parser.add_argument("--tool", help="指定工具名，默认演示商品查询和库存核对")
    parser.add_argument("--arguments", type=json.loads, default={}, help="工具参数 JSON 对象")
    args = parser.parse_args()
    if not isinstance(args.arguments, dict):
        parser.error("--arguments 必须是 JSON 对象")
    try:
        asyncio.run(demo(args))
    except (MCPError, httpx2.HTTPError, RuntimeError, ValueError, ExceptionGroup) as exc:
        parser.exit(1, f"MCP 调用失败，请检查 {args.url} 和参数。{exc}\n")
