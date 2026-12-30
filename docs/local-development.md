# 本地开发

## 首次安装

```bash
conda activate agent-camp
make install
```

项目统一使用 Python 3.14。安装命令会把两个服务以 editable 模式装入当前激活的 Conda 环境，本地默认使用 `agent-camp`；如需使用其他环境，可在执行 `make` 时传入 `PYTHON=/path/to/python`。

## 启动全部服务

```bash
make dev
```

脚本按 `mall-service → mcp-server → agent-service → web` 的顺序启动服务，并持续显示四个进程的日志。按 `Ctrl+C` 会关闭本次启动的全部进程。

## 分服务排查

```bash
curl http://127.0.0.1:8002/api/v1/health
curl http://127.0.0.1:8003/health
curl http://127.0.0.1:8001/api/v1/health
curl http://127.0.0.1:3000/status
curl http://127.0.0.1:3000/api/agent/health
```

## 配置真实对话

1. 复制 `agent-service/.env.example` 为 `agent-service/.env`。
2. 在 `.env` 中填写 `OPENAI_API_KEY`。
3. 按需编辑 `agent-service/config.yaml` 中的 `model.name`、`model.base_url`、`api_key_env` 与 `runtime.max_turns`。
4. 重启服务后打开 <http://127.0.0.1:3000/chat>。

未配置 Key 时 `/chat` 会明确显示“待配置 Key”，四个服务仍可启动并通过基础健康检查。

`/status` 页面显示三种结果：

- 运行中：服务可达且返回 `status: ok`。
- 待配置：服务可达，但缺少模型 Key；这不算服务启动失败。
- 未连接：请求失败、超时或返回格式不正确。

## 自动化自检

```bash
make check
```

该命令适合新环境接入和 CI 前的本地快速验证。它验证四个进程启动、三个健康接口与 MCP 工具转发、状态页服务端探测、“启动成功”页面、`/chat` 页面以及 Next.js 到 `agent-service` 的代理链路，而不是只检查端口是否被占用。
