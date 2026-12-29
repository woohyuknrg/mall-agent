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
- `GET /api/v1/products?max_price=10000&min_price=6000&keyword=Studio&use_case=游戏&in_stock_only=true`
- `GET /api/v1/products/{sku}`

当前内置 4 个虚构笔记本 SKU，返回价格、库存、卖点、适用场景与重量，全部为教学用确定性 Mock 数据。
