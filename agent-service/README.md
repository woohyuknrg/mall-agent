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

`mcp` 模式下，每轮请求单独连接商城。Agents SDK 自动发现并筛选搜索、详情和库存工具。草稿工具通过同一 MCP 连接调用，服务端注入当前用户、会话和有效期。订单确认和回查继续使用 `mall.base_url`，独立 MCP Server 应将请求转发到同一商城。环境变量 `AGENT_MALL_MCP_URL` 可覆盖 MCP 地址。修改 YAML 后需要重启服务。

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

除健康检查外，会话与聊天接口都要求 `X-User-Id`。会话标题和摘要保存在 `chat_conversation_meta` 表，消息内容由 Agents SDK 保存在 `agent_messages` 表；列表、读取、续聊、重命名和删除均在服务端验证用户所有权，跨用户访问统一返回 `404`。

Agent 可调用 `search_products`、`get_product_detail`、`get_product_inventory` 和 `prepare_order`。最后一个工具用 SDK 运行上下文里的用户和会话信息向模拟商城申请草稿，随 SSE 的 `step.order_preview` 返回。前端在收到 `done` 后展示确认卡，用户点击确认才向商城提交订单。

确认入口为 `POST /api/v1/orders/confirm`，要求 `X-User-Id`、`conversation_id`、`draft_id` 和 `confirmed: true`。若回查失败，可重试同一确认卡或打开订单页检查结果。

### 流式回复

`POST /api/v1/chat` 默认返回 JSON。请求头携带 `Accept: text/event-stream` 时，服务使用 `Runner.run_streamed`，每个 SSE 事件的 `data` 是一个 JSON 对象。

- `step` 描述一次商城工具调用，包含本轮内的 `id`、工具名 `tool`、状态 `status` 和中文摘要 `text`。客户端按 `id` 更新同一行，从 `running` 变为 `completed` 或 `failed`。未调用工具时没有此事件。会话详情会根据 SDK 保存的调用与结果恢复对应消息的 `steps`。
- `delta` 的 `text` 是新增的回复片段。客户端按顺序追加，保留空格和换行。
- `done` 表示本轮完成，返回 `conversation_id`、`title`、`tools_used` 和 `model`。如果 SDK 最终答案与累积文本不同，使用随附的 `output` 替换累积文本。
- `error` 的 `detail` 是生成失败提示。未收到 `done` 就断开也按失败处理。参数、密钥配置与会话权限检查在开始流式响应前完成，失败时返回原有 HTTP 错误。
