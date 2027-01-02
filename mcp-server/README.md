# 商城 MCP Server

客户端通过 Streamable HTTP 访问 `http://127.0.0.1:8003/mcp`，独立的 MCP Server 将工具请求转换为 HTTP 请求，发往 `http://127.0.0.1:8002/api/v1/*`。商城负责商品、库存、订单校验与存储。MCP Server 不导入商城代码，也不访问 SQLite。

在根目录执行以下命令。无需启动 Agent、前端或配置模型密钥。

```bash
# 终端一，安装两个独立包并启动两个进程
python -m pip install -e 'mall-service[dev]' -e 'mcp-server[dev]'
make mall-mcp
```

若商城已经启动，使用 `make mcp-server` 单独启动转发进程。完整的 `make dev` 已包含两者。修改端口可用 `make mall-mcp MALL_PORT=18002 MCP_PORT=18003`，客户端对应使用 `make mcp-demo MCP_PORT=18003`。

也可在独立环境仅安装转发服务，通过环境变量指定远端商城地址和超时时间。

```bash
cd mcp-server
python -m pip install -e .
MCP_MALL_URL=http://127.0.0.1:8002 MCP_TIMEOUT_SECONDS=5 python -m uvicorn mall_mcp.main:app --host 127.0.0.1 --port 8003
```

`GET /health` 只检查转发进程。用以下客户端命令验证从 MCP 到商城的完整调用链。

```bash
# 终端二，自动发现工具，筛选万元以内的游戏本，查询第一款的详情和库存
make mcp-demo

# 也可单独调用一个工具
python mcp-server/examples/mcp_client.py --tool get_product_inventory --arguments '{"sku":"NB-B26"}'

# 写入模拟草稿，会替换同一用户和会话的旧草稿
python mcp-server/examples/mcp_client.py --user-id demo-user --tool prepare_order \
  --arguments '{"conversation_id":"demo-chat","sku":"NB-B26","quantity":2}'

# 仅准备草稿后，新用户的正式订单列表仍为空
python mcp-server/examples/mcp_client.py --user-id demo-user --tool list_orders
```

可用 `--url` 指定其他 MCP 地址。客户端仅依赖 SDK 和 HTTP 传输库，通过 `list_tools()` 发现工具、`call_tool()` 发起调用，并打印结构化结果。

| 工具 | 参数 | 行为 |
| --- | --- | --- |
| `search_products` | 可选 `max_price`、`min_memory_gb`、`max_weight_kg`、`keyword`、`tags`、`min_price`、`use_case`、`brand`、`category`、`color`、`memory_size`、`in_stock_only` | 返回完整商品列表 |
| `get_product_detail` | `sku` | 商品详情 |
| `get_product_inventory` | `sku` | 商品名称、价格和库存 |
| `prepare_order` | `conversation_id`、`sku`，可选 `quantity` 和 `ttl_seconds` | 保存草稿 |
| `list_orders` | 无 | 当前用户订单列表 |
| `get_order` | `order_id` | 当前用户指定订单 |

订单工具从 HTTP 请求头读取 `X-User-Id`，客户端通过 `--user-id` 设置。该匿名标识仅供本地演示。独立 Demo 的会话编号不会创建聊天会话。正式下单与支付保留在原确认流程中，未注册为 MCP 工具。
