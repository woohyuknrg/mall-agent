# Mall Agent

一个可以在本地完整启动的电商 Agent 教学项目。前端负责工作台与服务状态，Agent 服务使用 OpenAI Agents SDK 完成模型编排和工具调用，模拟商城服务提供确定性的商品业务数据。

## 项目结构

| 目录 | 技术栈 | 默认地址 | 职责 |
| --- | --- | --- | --- |
| `web/` | Node.js、Next.js、TypeScript | `http://127.0.0.1:3000` | 实时导购 `/chat`、产品演示与 `/status` 自检页 |
| `agent-service/` | Python、FastAPI、Uvicorn、OpenAI Agents SDK | `http://127.0.0.1:8001` | Agent 本体、多轮会话、对话接口与业务工具 |
| `mcp-server/` | Python、MCP SDK、Uvicorn | `http://127.0.0.1:8003/mcp` | MCP 工具发现与商城 HTTP 转发 |
| `mall-service/` | Python、FastAPI、Uvicorn | `http://127.0.0.1:8002` | 商品、库存等模拟业务 API |
| `docs/` | Markdown | - | 架构、设计与课程 Demo 资料 |
| `codex_sessions/` | Markdown 会话导出 | - | 课程制作过程中导出的精简版 Codex 会话 |

## 目录结构

```text
mall-agent/
├── web/                    # 前端应用
├── agent-service/
│   ├── agent_service/
│   │   ├── api/            # HTTP 接口
│   │   ├── core/           # 配置与基础设施
│   │   ├── models/         # 领域模型
│   │   ├── services/       # OpenAI Agent Runtime
│   │   ├── tools/          # Agent 可调用工具
│   │   └── workflows/      # 工作流与编排
│   └── tests/
├── mcp-server/              # 独立 MCP Server 和客户端 Demo
├── mall-service/
│   ├── mall_service/
│   │   ├── api/            # 模拟商城 HTTP 接口
│   │   ├── core/           # 配置与基础设施
│   │   ├── models/         # 商品、订单等领域模型
│   │   ├── repositories/   # 内存或数据库数据访问
│   │   ├── seed/           # 确定性演示数据
│   │   └── services/       # 业务服务
│   └── tests/
├── docs/                   # 架构、开发说明与 Demo 需求
├── scripts/                # 启动与自检脚本
├── skills/codex-export/    # Codex 会话精简导出 skill
├── codex_sessions/         # Codex 会话导出
├── AGENTS.md               # 仓库协作约定
├── PRODUCT.md
├── DESIGN.md
└── Makefile
```

## 环境要求

- Node.js 24（由 `.nvmrc` 指定）
- Python 3.14（当前本地开发环境为 Conda 环境 `agent-camp`）
- GNU Make
- 可选：`OPENAI_API_KEY`，只有调用真实 Agent 对话接口时需要

## 安装

在仓库根目录执行：

```bash
conda activate agent-camp
make install
```

脚本会把两个 Python 服务以 editable 模式安装到当前激活的 Python 环境，并安装前端依赖。也可以手动执行：

```bash
python -m pip install --editable "agent-service[dev]" --editable "mall-service[dev]"
npm --prefix web install
```

如需启用真实模型，复制环境变量模板并填写 Key：

```bash
cp agent-service/.env.example agent-service/.env
```

## 启动

一条命令同时启动四个服务：

```bash
make dev
```

打开以下地址：

- 服务状态：<http://127.0.0.1:3000/status>
- 实时多轮导购：<http://127.0.0.1:3000/chat>
- AgentOS 演示：<http://127.0.0.1:3000/demo>
- Agent API 文档：<http://127.0.0.1:8001/docs>
- 商城 API 文档：<http://127.0.0.1:8002/docs>

默认端口可通过 `WEB_PORT`、`AGENT_PORT`、`MALL_PORT` 覆盖。

## 自检

安装完成后执行：

```bash
make check
```

自检脚本会启动四个服务，等待健康检查通过，请求 `/status` 并确认页面显示“启动成功”，最后自动关闭本次启动的进程。

其他常用命令：

```bash
make test       # Python 测试 + 前端类型检查
make lint       # Ruff + TypeScript
make build      # 生产构建前端
```

导出精简版 Codex 会话：

```bash
make export-session \
  SESSION_ID=<session-id> \
  EXPORT_FILE=codex_sessions/2026-11-27-session.md
```

单独运行服务：

```bash
cd mall-service
python -m uvicorn mall_service.main:app --reload --port 8002

cd ../mcp-server
python -m uvicorn mall_mcp.main:app --reload --port 8003

cd ../agent-service
python -m uvicorn agent_service.main:app --reload --port 8001

cd ../web
npm run dev
```

## MCP 客户端演示

执行 `make mall-mcp` 只启动商城和 MCP Server，或在已有商城时执行 `make mcp-server`。在另一个终端执行 `make mcp-demo`。客户端通过 `http://127.0.0.1:8003/mcp` 发现工具并查询商品、详情和库存，无需模型密钥。参见 [独立运行及订单草稿示例](mcp-server/README.md)。

## 模拟下单与支付

在 [实时导购](http://127.0.0.1:3000/chat) 输入「帮我下单两台极光 Studio 16」。核对确认卡上的商品、件数和总价，点击「确认下单」。订单创建成功后，点击「去订单页支付」，在 [我的订单](http://127.0.0.1:3000/orders) 选择「模拟支付」。刷新页面后可查看已支付状态。

确认卡默认 15 分钟有效，可通过 `agent-service/config.yaml` 的 `mall.draft_ttl_seconds` 调整。同一会话生成新卡后，旧的未确认卡失效。重复确认同一张卡只创建一笔订单。升级前的未确认预览需要重新生成，原有订单仍可在订单页查看。订单与浏览器匿名用户关联，删除会话不删除订单。演示不会实际扣款、发货或扣减库存。

## Agent 接口

`POST /api/v1/chat` 每轮先判定类目、召回属性并保存新 SPEC，再由 PlanEngine 推进采购计划。信息收集通过 Checkpoint 后，搜索参数 Agent 读取完整 SPEC 与商品搜索 Tool 定义，通过 Tool Calling 生成参数；代码校验硬约束映射并阻止软偏好升级，随后 Runtime 调用 mall-service 普通搜索接口，主推荐 Agent 结合完整 SPEC 与原始候选完成筛选、排序、理由和取舍。`/chat` 右侧面板区分展示 SPEC 版本、模型 Tool Arguments、实际业务参数、原始候选和最终推荐。完整课堂案例见 [SPEC 驱动商品推荐演示](docs/spec-driven-recommendation-demo.md)。

```bash
curl -X POST http://127.0.0.1:8001/api/v1/chat \
  -H 'Content-Type: application/json' \
  -H 'X-User-Id: local-user-001' \
  -d '{"message":"推荐一台一万元以内、适合开发和游戏的笔记本"}'

# 将上一步返回的 conversation_id 放入下一轮请求
curl -X POST http://127.0.0.1:8001/api/v1/chat \
  -H 'Content-Type: application/json' \
  -H 'X-User-Id: local-user-001' \
  -d '{"conversation_id":"<conversation_id>","message":"我更看重便携性"}'
```

`/chat` 默认通过 Next.js 代理接收 SSE，逐段显示回复。命令行可以用 `curl -N` 观察同一条链路。省略 `Accept: text/event-stream` 时仍返回完整 JSON。

```bash
curl -N http://127.0.0.1:3000/api/agent/chat \
  -H 'Accept: text/event-stream' \
  -H 'Content-Type: application/json' \
  -H 'X-User-Id: local-user-001' \
  -d '{"message":"想买一台轻薄本，需要提供哪些信息？"}'
```

未配置 `OPENAI_API_KEY` 时，健康检查仍然通过，但真实对话接口会返回 `503`，便于先完成本地环境验证。

所有会话接口都要求 `X-User-Id` 请求头，服务端按该用户 ID 校验所有权：

- `GET /api/v1/conversations`：当前用户的历史会话列表。
- `GET /api/v1/conversations/{conversation_id}`：读取会话消息。
- `PATCH /api/v1/conversations/{conversation_id}`：重命名，请求体为 `{"title":"新标题"}`。
- `DELETE /api/v1/conversations/{conversation_id}`：删除会话元数据与全部消息。

`/chat` 会在浏览器 localStorage 中生成并保存匿名用户 ID，因此不同浏览器或用户配置之间天然隔离。这是本地匿名隔离方案，不等同于生产级登录鉴权。

## Agent YAML 配置

模型名称、`base_url`、API Key 环境变量名、商城地址、最大轮次与 SQLite 会话路径统一配置在 [`agent-service/config.yaml`](agent-service/config.yaml)：

```yaml
mall:
  transport: mcp
  base_url: http://127.0.0.1:8002
  mcp_url: http://127.0.0.1:8003/mcp
  timeout_seconds: 5
  draft_ttl_seconds: 900

model:
  name: deepseek-flash
  base_url: https://api.deepseek.com/v1
  wire_api: responses
  api_key_env: OPENAI_API_KEY

runtime:
  max_turns: 8
  session_db_path: data/conversations.sqlite3
```

将 `mall.transport` 切换为 `http` 或 `mcp` 后重启 agent-service。旧配置未指定时使用 HTTP，省略 `mcp_url` 时使用独立服务地址 `http://127.0.0.1:8003/mcp`。可通过 `GET /api/v1/health` 的 `mall_transport` 查看当前配置。订单确认、回查与支付继续使用 HTTP。

`wire_api` 支持 `responses` 与 `chat_completions`。DeepSeek V4.1 Flash 使用 `responses`；兼容 Chat Completions 的服务可设为 `chat_completions`。密钥本身仍通过 `.env` 或运行环境注入，不写入 YAML。修改 YAML 后需要重启服务。`AGENT_CONFIG_FILE` 可切换到另一份 YAML；`AGENT_MALL_SERVICE_URL`、`AGENT_OPENAI_MODEL`、`AGENT_OPENAI_BASE_URL` 保留为本地脚本或部署环境覆盖项。
