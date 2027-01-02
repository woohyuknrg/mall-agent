# Agent Service

电商 Agent 本体，使用 OpenAI Agents SDK 负责对话编排和工具调用，并通过 MCP 或 HTTP 与 `mall-service` 交互。

## 启动

在仓库根目录安装依赖后运行：

```bash
cd agent-service
python -m uvicorn agent_service.main:app --reload --port 8001
```

接口文档位于 `http://127.0.0.1:8001/docs`。

## 模型配置

```bash
cp .env.example .env
```

模型与运行时参数由 [`config.yaml`](config.yaml) 提供：

| 配置项 | 说明 | 默认值 |
| --- | --- | --- |
| `model.name` | 传给 Agents SDK 的模型名 | `deepseek-flash` |
| `model.base_url` | OpenAI 兼容接口地址 | `https://api.deepseek.com/v1` |
| `model.wire_api` | API 协议：`responses` 或 `chat_completions` | `responses` |
| `model.api_key_env` | 保存密钥的环境变量名 | `OPENAI_API_KEY` |
| `mall.transport` | 导购工具使用 `mcp` 或 `http`，省略时兼容原 HTTP 配置 | `mcp`（项目配置） |
| `mall.mcp_url` | Streamable HTTP 端点，指向独立 MCP Server | `http://127.0.0.1:8003/mcp` |
| `mall.base_url` | 模拟商城地址 | `http://127.0.0.1:8002` |
| `runtime.max_turns` | 单次 Agent Run 最大轮次 | `8` |
| `runtime.session_db_path` | 多轮会话 SQLite 路径 | `data/conversations.sqlite3` |
| `runtime.tracing_enabled` | 是否向平台上报 Agents trace | `false` |

`mcp` 模式下，Agents SDK 可发现并筛选详情和库存工具；采购 Plan 的搜索参数由独立搜索参数 Agent 通过 Tool Calling 生成，经代码校验后调用 mall-service 普通商品接口，推荐阶段不再向主 Agent 开放搜索工具。草稿工具在需要时仍通过商城接口调用并注入当前用户、会话和有效期。订单确认和回查继续使用 `mall.base_url`。环境变量 `AGENT_MALL_MCP_URL` 可覆盖 MCP 地址。修改 YAML 后需要重启服务。

在 `.env` 中填写 `OPENAI_API_KEY`。未配置 Key 时服务仍会启动，`/api/v1/health` 会返回 `configured: false`，真实对话接口返回 `503`。如需切换配置，可设置 `AGENT_CONFIG_FILE=/path/to/config.yaml`。

运行时根据 `model.wire_api` 选择 `OpenAIResponsesModel` 或 `OpenAIChatCompletionsModel`，显式绑定 YAML 中的模型名和 `base_url`，并使用 Agents SDK 自带的 `SQLiteSession` 保存同一 `conversation_id` 下的多轮上下文。

当前 DeepSeek V4.1 Flash 配置：

```yaml
model:
  name: deepseek-flash
  base_url: https://api.deepseek.com/v1
  wire_api: responses
  api_key_env: OPENAI_API_KEY
```

## 接口

- `GET /api/v1/health`
- `POST /api/v1/chat`
- `GET /api/v1/conversations`
- `GET /api/v1/conversations/{conversation_id}`
- `PATCH /api/v1/conversations/{conversation_id}`
- `DELETE /api/v1/conversations/{conversation_id}`

除健康检查外，会话与聊天接口都要求 `X-User-Id`。会话标题和摘要保存在 `chat_conversation_meta` 表，消息内容由 Agents SDK 保存在 `agent_messages` 表；每轮采购 SPEC 保存在 `procurement_spec_snapshots` 表，包含版本、轮次、来源消息和完整快照 JSON。列表、读取、续聊、重命名和删除均在服务端验证用户所有权，跨用户访问统一返回 `404`。

每轮对话有固定顺序：

1. 读取该会话最新 SPEC 快照（首轮为空）。
2. 从 `mall-service` 读取可用类目，并用独立类目判定 Agent 结合上一版类目与本轮消息确定规范化类目，例如“手机”映射为 `phone`、“笔记本/电脑”映射为 `laptop`。
3. 如果类目已确定且受支持，调用商城类目属性接口召回该类目的属性定义。例如手机会返回 `color`、`memory_size`、`network` 及各自的枚举选项。
4. 使用 Agents SDK 调用独立的 SPEC 提取 Agent，读取“上一版 SPEC + 本轮消息 + 本轮类目属性定义”生成本轮字段补丁；属性 key、枚举值和数值类型由服务端按召回定义校验，无效输出会带错误信息重试一次。
5. 服务端校验并由确定性代码合并字段、计算价格区间和递增版本。例如“100 左右”固定得到目标价 100、区间 `[80, 105]`；明确未提及的字段保留上一版，推断值不会升级为硬约束。切换类目时清理旧类目专属属性、用途和属性约束。
6. 新快照写入 SQLite 后才启动主 Agent。类目/属性、SPEC 校验或保存失败时，本轮不会调用商品工具或生成推荐。
7. 信息收集通过 Checkpoint 后，搜索参数生成 Agent 读取完整 SPEC 和 `search_products` Tool 定义，通过 Tool Calling 生成搜索参数；代码强制校验硬约束映射并拒绝把软偏好升级为过滤条件。

### 采购 Plan

SPEC 保存后，`PlanEngine` 按 G4C 规则推进一次采购任务：

1. 查询历史订单、浏览记录和购物车；三项查询并行执行，结果写入 `plan_context_cache`，TTL 内跨轮复用。
2. 生成 Gaps 和 Checkpoints。类目、预算、主要用途或关键硬约束缺失时，Plan 进入 `waiting_user`，直接返回 1～3 个追问，不调用商品搜索和主 Agent。
3. 信息齐全后进入 SPEC 驱动推荐：Agents SDK Tool Calling 生成 `max_price`、`min_memory_gb`、`max_weight_kg`、`keyword`、`tags` 等参数；Runtime 校验后调用 mall-service 普通商品搜索接口，并记录模型原始 Tool Arguments、校验后参数、实际业务参数和原始候选。
4. 原始候选经过可程序化硬约束复核后交给主推荐 Agent；主 Agent 再结合完整 SPEC 中的软偏好、使用场景、痛点与商品真实属性筛选排序，输出带 SKU、推荐理由和主要取舍的最终推荐。推荐阶段不开放商品搜索工具。
5. 用户修改预算、内存、用途等需求时，只失效受影响的下游步骤。订单、浏览、购物车缓存继续复用；软偏好变化时搜索参数和候选集合保持不变，由模型根据新 SPEC 重新排序；硬约束变化会改变搜索参数并重新过滤。
6. 搜索失败、没有合格候选、历史订单为空、购物车为空分别记录 Correction，不编造推荐。

Plan 当前状态保存在 `purchase_plans`，历史状态保存在 `purchase_plan_events`，查询结果保存在 `plan_context_cache`，每轮推荐 trace 保存在 `spec_recommendation_runs`。会话详情返回 `plan` 和 `spec`；`GET /api/v1/plans/{plan_id}` 读取计划，`PATCH /api/v1/plans/{plan_id}` 支持通过任务面板修改最高预算、最低内存和主要用途，`GET /api/v1/conversations/{conversation_id}/recommendation-runs` 回查每轮搜索参数、原始候选和最终推荐。

Agent 可调用 `search_products`、`get_product_detail`、`get_product_inventory` 和 `prepare_order`。最后一个工具用 SDK 运行上下文里的用户和会话信息向模拟商城申请草稿，随 SSE 的 `step.order_preview` 返回。前端在收到 `done` 后展示确认卡，用户点击确认才向商城提交订单。

确认入口为 `POST /api/v1/orders/confirm`，要求 `X-User-Id`、`conversation_id`、`draft_id` 和 `confirmed: true`。若回查失败，可重试同一确认卡或打开订单页检查结果。

### 流式回复

`POST /api/v1/chat` 默认返回 JSON。请求头携带 `Accept: text/event-stream` 时，服务使用 `Runner.run_streamed`，每个 SSE 事件的 `data` 是一个 JSON 对象。

- `phase` 表示当前阶段：`extracting_spec` 为提取并保存采购 SPEC，`planning` 为执行或恢复采购 Plan，`generating` 为按 SPEC 与候选生成建议。
- `spec` 发送本轮已提交的完整 SPEC 快照。右侧面板据此展示预算、场景、类目属性及采集值、品牌偏好、硬约束、软偏好与待补充项；类目属性会同时显示已采集项和本轮未说明的项。切换历史会话时，会话详情接口也会返回最新 SPEC。
- `plan` 发送采购目标和六步计划、当前状态、信息缺口、上下文查询状态，以及 `recommendation_trace`（模型 Tool Arguments、校验后参数、实际业务参数、校验说明、原始候选、合格候选和最终推荐）。等待用户阶段直接通过 `delta` 返回追问，不产生商品工具步骤。
- `step` 描述一次商城工具调用，包含本轮内的 `id`、工具名 `tool`、状态 `status` 和中文摘要 `text`。客户端按 `id` 更新同一行，从 `running` 变为 `completed` 或 `failed`。未调用工具时没有此事件。会话详情会根据 SDK 保存的调用与结果恢复对应消息的 `steps`。
- `delta` 的 `text` 是新增的回复片段。客户端按顺序追加，保留空格和换行。
- `done` 表示本轮完成，返回 `conversation_id`、`title`、`tools_used`、`model`、当前 `spec` 和 `plan`。如果 SDK 最终答案与累积文本不同，使用随附的 `output` 替换累积文本。
- `error` 的 `detail` 是生成失败提示。未收到 `done` 就断开也按失败处理。参数、密钥配置与会话权限检查在开始流式响应前完成，失败时返回原有 HTTP 错误。
