# 架构说明

## 总览

`mall-agent` 是一个本地优先的四服务项目。浏览器访问 Next.js 应用；用户与 Agent 对话时，请求进入 `agent-service`，Agent 可通过独立 MCP Server 转发到商城，也可直连商城 HTTP API。

```text
Web :3000 → agent-service :8001
                 ├─ MCP  → mcp-server :8003/mcp ── HTTP ──┐
                 └─ HTTP ─────────────────────────────────┤
                                                         ▼
                                         mall-service :8002/api/v1
```

## 服务职责

### `web`

- 提供 `/demo` 下的三阶段教学界面。
- 提供 `/chat` 实时多轮导购页，并通过 `/api/agent/*` 服务端代理访问 `agent-service`，浏览器不持有模型凭据。
- `/chat` 在 localStorage 生成匿名用户 ID，所有代理请求携带 `X-User-Id`；侧栏提供历史会话切换、重命名与删除，移动端通过抽屉访问。
- 提供 `/status`，由 Next.js 服务端并行探测各服务。
- 不持有模型凭据，不直接访问商城数据文件。

### `agent-service`

- 使用 OpenAI Agents SDK 定义 Agent、指令和工具。
- 从 `config.yaml` 读取模型名、`base_url`、商城地址、最大轮次与 SQLite 会话路径。
- `GET /api/v1/health` 返回进程、SDK、模型、`base_url` 和 Key 配置状态。
- `POST /api/v1/chat` 执行 Agent Run，并通过 `SQLiteSession` 延续同一 `conversation_id` 的多轮上下文。
- 每轮回复前先通过商城类目接口和类目判定 Agent 确定 `phone` / `laptop` 等规范化类目，再按类目召回属性定义（如手机的 `color`、`memory_size`、`network`），最后由 SPEC 提取 Agent 采集并校验属性值。
- SPEC 提取步骤合并“上一版快照 + 本轮消息 + 类目属性定义”，确定性计算预算区间（如“100 左右”得到 `[80, 105]`），保留所有召回属性并填入已采集值，写入 `procurement_spec_snapshots` 后才启动主 Agent 和商城工具。
- 信息收集通过 Checkpoint 后，搜索参数生成 Agent 根据完整 SPEC 与商品搜索 Tool 定义，通过 Agents SDK Tool Calling 产出 JSON 参数；代码校验器强制补齐或纠正可直接映射的硬约束，并删除由软偏好或猜测产生的过滤条件。
- Runtime 使用校验后的参数调用 mall-service 普通业务搜索接口，保存模型原始参数、实际业务参数和业务接口原始候选；主推荐 Agent 再结合完整 SPEC、软偏好、场景和真实商品属性筛选排序，最终推荐由代码复核 SKU 与硬约束。
- `GET /api/v1/conversations/{conversation_id}` 返回持久化的用户/助手消息。
- `GET /api/v1/conversations`、`PATCH`、`DELETE` 按 `X-User-Id` 隔离并管理会话元数据与消息。
- 商品搜索、详情与库存查询通过配置选定的商城工具完成。
- 没有 API Key 时进程仍可启动，便于本地骨架与网络链路自检。

### `mall-service`

- 提供确定性的商品、库存数据。
- 作为 Agent 的业务 Tool 后端，也可以被前端或其他服务直接调试。
- 商品与库存为固定 Mock 数据。模拟订单保存在 `mall-service/data/orders.sqlite3`，按浏览器匿名用户隔离。
- Agent 的 `prepare_order` 调用商城保存草稿。用户确认后，Next.js 通过 `/api/agent/orders/confirm` 将请求交给 Agent 服务验证会话归属，商城在同一事务内检查草稿并幂等下单，Agent 服务按订单号回查后才返回成功。`/orders` 提供订单查询和模拟支付。

## 关键数据流

1. 用户在 `/chat` 输入消息，Next.js Route Handler 将其转发给 `agent-service`。
2. `agent-service` 读取该会话最新 SPEC 快照，先从商城类目接口确定类目并召回类目属性定义，再调用 SPEC 提取 Agent 生成本轮增量补丁；服务端完成属性枚举校验、版本递增和“左右”价格区间计算，并把不可变快照提交到 SQLite。类目未确定时搜索工具不会返回跨类目商品；提取或保存失败时本轮停止，不进入推荐或工具调用。
3. 保存成功后，SSE 发送 `spec` 快照，再由 PlanEngine 查询或复用历史订单、浏览和购物车上下文，生成 Gaps/Checkpoints 并决定下一步。SSE 的 `plan` 事件同步采购目标、六步状态、信息缺口、上下文来源、候选和推荐结果。
4. 信息不足时 Plan 进入 `waiting_user`，服务端直接生成追问并跳过主 Agent。信息齐全后，搜索参数 Agent 通过 Tool Calling 生成参数，Runtime 校验并调用 mall-service，原始候选经硬约束复核后交给主推荐 Agent；推荐阶段不再向模型开放商品搜索工具。
5. `Runner.run_streamed` 产生工具事件与文本增量。FastAPI 通过 SSE 的 `step`、`delta` 事件发送执行状态和回复片段；Next.js 透传响应流，浏览器逐段更新同一条消息。
6. Agents SDK 保存消息，服务端更新会话摘要后发送携带当前 SPEC 的 `done`。浏览器保存 `conversation_id`、完整界面消息与 SPEC 展示状态，用户继续提问时携带相同 ID。
7. 历史列表按匿名用户 ID 查询；切换会话读取该会话最新 SPEC 和 Plan。用户可在采购任务面板修改预算、最低内存和用途，`PATCH /api/v1/plans/{plan_id}` 会生成新 SPEC 快照并按指纹失效下游步骤。重命名更新 SQLite 元数据，删除同时清理元数据、Agents SDK 消息、SPEC 快照、Plan 与上下文缓存。
8. `/status` 独立探测各服务，不依赖 Agent Run 是否发生。

## 配置

| 变量 | 所属服务 | 默认值 |
| --- | --- | --- |
| `WEB_PORT` | web / 本地脚本 | `3000` |
| `AGENT_PORT` | agent-service / 本地脚本 | `8001` |
| `MALL_PORT` | mall-service / 本地脚本 | `8002` |
| `AGENT_SERVICE_URL` | web | `http://127.0.0.1:8001` |
| `MALL_SERVICE_URL` | web | `http://127.0.0.1:8002` |
| `agent-service/config.yaml` | agent-service | 模型、`base_url`、`wire_api`、mall 地址与运行时参数 |
| `AGENT_CONFIG_FILE` | agent-service | 空（使用仓库内 `config.yaml`） |
| `AGENT_MALL_SERVICE_URL` | agent-service | 覆盖 YAML 的 mall 地址，默认 `http://127.0.0.1:8002` |
| `AGENT_OPENAI_MODEL` | agent-service | 覆盖 YAML 的模型名 |
| `AGENT_OPENAI_BASE_URL` | agent-service | 覆盖 YAML 的 `base_url` |
| `OPENAI_API_KEY` | agent-service | 空（由 `model.api_key_env` 指定变量名） |

## 设计边界

- 教学 Demo 的前端静态场景与真实 Agent Runtime 是两个层次：演示数据继续明确标注为 Mock，服务状态则反映本地进程的真实结果。
- Tool 调用使用独立业务服务，避免把商城数据访问、模型编排和页面渲染揉成一个进程。
- 多轮上下文由 Agents SDK 的 `SQLiteSession` 持久化；每轮采购 SPEC 以版本化快照保存在同一 SQLite 的 `procurement_spec_snapshots` 表，默认数据库位于 `agent-service/data/`，不提交到版本库。
- 采购 Plan 保存在 `purchase_plans`，状态事件保存在 `purchase_plan_events`，历史订单/浏览/购物车和候选查询结果按 `cache_key` 保存在 `plan_context_cache`。Plan 的步骤记录 `input_fingerprint`，用于软偏好变更复用候选、硬约束变更重新搜索以及跨轮恢复。
- 每轮推荐的 SPEC 版本、模型生成的 Tool Arguments、代码校验后的参数、实际业务参数、校验说明、原始候选、合格候选、最终推荐和推荐理由保存在 `spec_recommendation_runs`。
- 本机匿名用户 ID 提供数据隔离边界，但不替代生产环境的身份认证与授权。
- 自检只声明被实际请求验证的结果，不根据配置文件推断服务在线。

## 商城 MCP 接入

独立 MCP Server 仍提供商品、详情和订单查询工具，客户端 Demo 可直接通过 MCP 访问商城。采购 Plan 的 SPEC 驱动推荐由搜索参数 Agent 通过 Tool Calling 生成参数，Runtime 校验后直接调用 mall-service 普通业务搜索接口，并记录搜索 trace；正式下单与模拟支付仍由页面确认操作触发。详见 [MCP Server 和客户端](../mcp-server/README.md)。
