# 架构说明

## 总览

`mall-agent` 是一个本地优先的三服务项目。浏览器访问 Next.js 应用；用户与 Agent 对话时，请求进入 `agent-service`，Agent 再通过 HTTP 工具调用 `mall-service`。

```text
Browser
  │
  ├── GET /status ──────────────┐
  │                             │
  └── /demo、/chat              │
            │                   │
            ▼                   │
      web (Next.js)             │
            │                   │
            ▼                   │
     agent-service              │
     FastAPI + Agents SDK       │
            │                   │
            ├── OpenAI model    │
            │                   │
            ▼                   │
      mall-service ◀────────────┘
      FastAPI mock API
```

## 服务职责

### `web`

- 提供 `/demo` 下的三阶段教学界面。
- 提供 `/chat` 实时多轮导购页，并通过 `/api/agent/*` 服务端代理访问 `agent-service`，浏览器不持有模型凭据。
- `/chat` 在 localStorage 生成匿名用户 ID，所有代理请求携带 `X-User-Id`；侧栏提供历史会话切换、重命名与删除，移动端通过抽屉访问。
- 提供 `/status`，由 Next.js 服务端并行探测三个服务。
- 不持有模型凭据，不直接访问商城数据文件。

### `agent-service`

- 使用 OpenAI Agents SDK 定义 Agent、指令和工具。
- 从 `config.yaml` 读取模型名、`base_url`、商城地址、最大轮次与 SQLite 会话路径。
- `GET /api/v1/health` 返回进程、SDK、模型、`base_url` 和 Key 配置状态。
- `POST /api/v1/chat` 执行 Agent Run，并通过 `SQLiteSession` 延续同一 `conversation_id` 的多轮上下文。
- `GET /api/v1/conversations/{conversation_id}` 返回持久化的用户/助手消息。
- `GET /api/v1/conversations`、`PATCH`、`DELETE` 按 `X-User-Id` 隔离并管理会话元数据与消息。
- 商品搜索、详情与库存查询通过 `mall-service` 的 HTTP API 完成。
- 没有 API Key 时进程仍可启动，便于本地骨架与网络链路自检。

### `mall-service`

- 提供确定性的商品、库存数据。
- 作为 Agent 的业务 Tool 后端，也可以被前端或其他服务直接调试。
- 当前数据保存在进程内存中，不连接数据库。

## 关键数据流

1. 用户在 `/chat` 输入消息，Next.js Route Handler 将其转发给 `agent-service`。
2. `agent-service` 使用请求中的 `conversation_id` 打开 `SQLiteSession`；首轮则由服务生成 ID。
3. Agent 根据任务选择 `search_products`、`get_product_detail` 或 `get_product_inventory` 工具。
4. 工具向 `mall-service` 发起 HTTP 请求。
5. `Runner.run_streamed` 产生工具事件与文本增量。FastAPI 按调用 ID 配对工具请求和结果，通过 SSE 的 `step` 事件发送执行状态和商城结果摘要，通过 `delta` 发送回复片段。Next.js 透传响应流，浏览器逐段更新同一条消息。
6. Agents SDK 保存消息，服务端更新会话摘要后发送 `done`。浏览器保存 `conversation_id` 与完整界面消息，用户继续提问时携带相同 ID。
7. 历史列表按匿名用户 ID 查询；重命名更新 SQLite 元数据，删除同时清理元数据与 Agents SDK 消息。
8. `/status` 独立探测三个服务，不依赖 Agent Run 是否发生。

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
- 多轮上下文由 Agents SDK 的 `SQLiteSession` 持久化，默认数据库位于 `agent-service/data/`，不提交到版本库。
- 本机匿名用户 ID 提供数据隔离边界，但不替代生产环境的身份认证与授权。
- 自检只声明被实际请求验证的结果，不根据配置文件推断服务在线。
