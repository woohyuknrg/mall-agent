# Mall Service

模拟商城业务服务，对外提供确定性的商品与库存 Mock API，供 Agent 工具调用和前端联调使用。

## 启动

在仓库根目录安装依赖后运行：

```bash
python -m uvicorn mall_service.main:app --reload --port 8002 --app-dir mall-service
```

接口文档位于 `http://127.0.0.1:8002/docs`。

当前示例接口：

- `GET /api/v1/health`
- `GET /api/v1/categories`
- `GET /api/v1/categories/{category_id}/attributes`
- `GET /api/v1/products?max_price=10000&min_memory_gb=32&max_weight_kg=2.0&keyword=开发&tags=轻薄本&tags=开发&category=laptop&in_stock_only=true`
- `GET /api/v1/products/{sku}`
- `GET /api/v1/order-history?category=laptop&limit=5`
- `GET /api/v1/browsing-history?category=laptop&limit=10`
- `GET /api/v1/cart?category=laptop`
- `POST /api/v1/cart/items`（请求体 `{"sku":"NB-B26","quantity":2}`）

当前支持 `phone`（手机）和 `laptop`（电脑）两个类目。类目属性接口返回 `attributes` key 列表以及 `definitions`，其中包含名称、类型、可选值和是否必填。例如手机返回 `color`、`memory_size`、`network`，电脑返回 `color`、`memory_size`、`screen_size`。

当前内置 6 个教学笔记本和 5 个手机 SKU，返回价格、库存、品牌、CPU、GPU、内存、硬盘、重量、屏幕、续航、特点、适用场景和标签，全部为教学用确定性 Mock 数据。`tags` 支持重复查询参数，多个标签需全部匹配。

课堂六轮演示步骤、实际测试结果见 [SPEC 驱动商品推荐课堂演示与验收](../docs/spec-driven-recommendation-demo.md)。

用于采购 Plan 的 Mock 上下文：用户 `demo-shopper-0001` 内置一笔 16GB 旧笔记本历史订单、两条笔记本浏览记录和一台购物车候选；其他用户默认为空，可通过 `POST /api/v1/cart/items` 添加购物车项。新建的正式模拟订单也会出现在对应品类的历史订单接口中。

## 模拟订单

订单接口都需要 `X-User-Id` 匿名用户标识，仅供本地演示。首次调用自动创建 SQLite 表，默认文件为 `data/orders.sqlite3`，可用 `MALL_ORDER_DB_PATH` 覆盖。

- `POST /api/v1/order-drafts` 按用户、会话、SKU 和数量保存带有效期的草稿。新草稿替换本会话中未确认的旧草稿，此时没有正式订单。
- `POST /api/v1/orders` 由 agent-service 传入 `conversation_id`、`draft_id` 和 `confirmed: true`，请求头 `Idempotency-Key` 使用草稿 ID。商城在事务内校验归属、状态、有效期、价格与库存，再生成独立的 `order_id`。已确认草稿重复提交只返回原订单 ID。
- `GET /api/v1/orders/{order_id}` 按用户与订单号查询详情。
- `GET /api/v1/orders` 返回当前用户的订单，新订单排在前面。
- `POST /api/v1/orders/{order_id}/pay` 将本人的待支付订单从 `pending` 更新为 `paid`。重复请求返回已支付订单。模拟支付不涉及资金、库存变更或发货。

MCP 已拆分为[独立转发服务](../mcp-server/README.md)。商城仅提供 HTTP 业务接口。
