#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WEB_PORT="${WEB_PORT:-3000}"
AGENT_PORT="${AGENT_PORT:-8001}"
MALL_PORT="${MALL_PORT:-8002}"
MCP_PORT="${MCP_PORT:-8003}"
PYTHON="${PYTHON:-python3}"
LOG_DIR="$(mktemp -d "${TMPDIR:-/tmp}/mall-agent-check.XXXXXX")"
pids=()

kill_tree() {
  local parent="$1"
  local child
  while read -r child; do
    [[ -n "$child" ]] && kill_tree "$child"
  done < <(pgrep -P "$parent" 2>/dev/null || true)
  kill "$parent" 2>/dev/null || true
}

cleanup() {
  trap - EXIT INT TERM
  for pid in "${pids[@]:-}"; do
    kill_tree "$pid"
  done
  wait 2>/dev/null || true
}

show_logs() {
  local log_file
  for log_file in "$LOG_DIR"/*.log; do
    echo ""
    echo "--- ${log_file##*/} ---" >&2
    tail -80 "$log_file" >&2 || true
  done
}

wait_for_url() {
  local url="$1"
  local label="$2"
  local attempts=80
  local attempt

  for ((attempt = 1; attempt <= attempts; attempt++)); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      echo "✓ ${label} ready"
      return 0
    fi
    sleep 0.5
  done

  echo "✗ ${label} did not become ready: ${url}" >&2
  return 1
}

trap cleanup EXIT INT TERM

if [[ ! -d "$ROOT_DIR/web/node_modules" ]]; then
  echo "web/node_modules is missing. Run: make install" >&2
  exit 1
fi

(
  cd "$ROOT_DIR/mall-service"
  exec "$PYTHON" -m uvicorn mall_service.main:app \
    --host 127.0.0.1 \
    --port "$MALL_PORT"
) >"$LOG_DIR/mall-service.log" 2>&1 &
pids+=("$!")

(
  cd "$ROOT_DIR/mcp-server"
  exec env MCP_MALL_URL="http://127.0.0.1:${MALL_PORT}" "$PYTHON" -m uvicorn mall_mcp.main:app \
    --host 127.0.0.1 \
    --port "$MCP_PORT"
) >"$LOG_DIR/mcp-server.log" 2>&1 &
pids+=("$!")

(
  cd "$ROOT_DIR/agent-service"
  if [[ "$MCP_PORT" != 8003 ]]; then
    export AGENT_MALL_MCP_URL="${AGENT_MALL_MCP_URL:-http://127.0.0.1:${MCP_PORT}/mcp}"
  fi
  exec env AGENT_MALL_SERVICE_URL="http://127.0.0.1:${MALL_PORT}" \
    "$PYTHON" -m uvicorn agent_service.main:app \
    --host 127.0.0.1 \
    --port "$AGENT_PORT"
) >"$LOG_DIR/agent-service.log" 2>&1 &
pids+=("$!")

(
  cd "$ROOT_DIR/web"
  exec env \
    AGENT_SERVICE_URL="http://127.0.0.1:${AGENT_PORT}" \
    MCP_SERVER_URL="http://127.0.0.1:${MCP_PORT}" \
    MALL_SERVICE_URL="http://127.0.0.1:${MALL_PORT}" \
    npm run dev -- --hostname 127.0.0.1 --port "$WEB_PORT"
) >"$LOG_DIR/web.log" 2>&1 &
pids+=("$!")

if ! wait_for_url "http://127.0.0.1:${MALL_PORT}/api/v1/health" "mall-service"; then
  show_logs
  exit 1
fi

if ! wait_for_url "http://127.0.0.1:${MCP_PORT}/health" "mcp-server"; then
  show_logs
  exit 1
fi

"$PYTHON" "$ROOT_DIR/mcp-server/examples/mcp_client.py" \
  --url "http://127.0.0.1:${MCP_PORT}/mcp" --tool get_product_inventory \
  --arguments '{"sku":"NB-B26"}' >"$LOG_DIR/demo.log" || { show_logs; exit 1; }
echo "✓ MCP inventory tool reaches mall-service"

if ! wait_for_url "http://127.0.0.1:${AGENT_PORT}/api/v1/health" "agent-service"; then
  show_logs
  exit 1
fi

if ! wait_for_url "http://127.0.0.1:${WEB_PORT}/status" "web"; then
  show_logs
  exit 1
fi

status_html="$(curl -fsS "http://127.0.0.1:${WEB_PORT}/status")"

if [[ "$status_html" != *"启动成功"* ]]; then
  echo "✗ /status did not report all services ready" >&2
  show_logs
  exit 1
fi

echo "✓ /status reports all services ready"

chat_html="$(curl -fsS "http://127.0.0.1:${WEB_PORT}/chat")"

if [[ "$chat_html" != *"告诉我你想买什么"* ]]; then
  echo "✗ /chat did not render the shopping guide page" >&2
  show_logs
  exit 1
fi

echo "✓ /chat renders the multi-turn shopping guide"

agent_proxy="$(curl -fsS "http://127.0.0.1:${WEB_PORT}/api/agent/health")"

if [[ "$agent_proxy" != *'"service":"agent-service"'* ]]; then
  echo "✗ Next.js /api/agent/health proxy did not reach agent-service" >&2
  show_logs
  exit 1
fi

echo "✓ /api/agent/health proxy reaches agent-service"

history_json="$(curl -fsS -H 'X-User-Id: self-check-user' \
  "http://127.0.0.1:${WEB_PORT}/api/agent/conversations")"

if [[ "$history_json" != *'"conversations"'* ]]; then
  echo "✗ Next.js /api/agent/conversations proxy did not return a conversation list" >&2
  show_logs
  exit 1
fi

echo "✓ /api/agent/conversations proxy returns user-scoped history"
echo "Self-check passed."
