#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WEB_PORT="${WEB_PORT:-3000}"
AGENT_PORT="${AGENT_PORT:-8001}"
MALL_PORT="${MALL_PORT:-8002}"
MCP_PORT="${MCP_PORT:-8003}"
PYTHON="${PYTHON:-python3}"

pids=()

cleanup() {
  trap - EXIT INT TERM
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}

trap cleanup EXIT INT TERM

if [[ "${1:-}" == mall-mcp ]]; then
  reload=""
elif [[ ! -d "$ROOT_DIR/web/node_modules" ]]; then
  echo "web/node_modules is missing. Run: make install" >&2
  exit 1
else
  reload=--reload
fi

echo "Starting mall-service on http://127.0.0.1:${MALL_PORT}"
(
  cd "$ROOT_DIR/mall-service"
  exec "$PYTHON" -m uvicorn mall_service.main:app \
    --host 127.0.0.1 \
    --port "$MALL_PORT" \
    ${reload:+"$reload"}
) &
pids+=("$!")

echo "Starting MCP server on http://127.0.0.1:${MCP_PORT}/mcp"
(
  cd "$ROOT_DIR/mcp-server"
  exec env MCP_MALL_URL="http://127.0.0.1:${MALL_PORT}" "$PYTHON" -m uvicorn mall_mcp.main:app \
    --host 127.0.0.1 \
    --port "$MCP_PORT" \
    ${reload:+"$reload"}
) &
pids+=("$!")

if [[ "${1:-}" == mall-mcp ]]; then
  while kill -0 "${pids[0]}" 2>/dev/null && kill -0 "${pids[1]}" 2>/dev/null; do
    sleep 1
  done
  exit 1
fi

echo "Starting agent-service on http://127.0.0.1:${AGENT_PORT}"
(
  cd "$ROOT_DIR/agent-service"
  if [[ "$MCP_PORT" != 8003 ]]; then
    export AGENT_MALL_MCP_URL="${AGENT_MALL_MCP_URL:-http://127.0.0.1:${MCP_PORT}/mcp}"
  fi
  exec env AGENT_MALL_SERVICE_URL="http://127.0.0.1:${MALL_PORT}" \
    "$PYTHON" -m uvicorn agent_service.main:app \
    --host 127.0.0.1 \
    --port "$AGENT_PORT" \
    ${reload:+"$reload"}
) &
pids+=("$!")

echo "Starting web on http://127.0.0.1:${WEB_PORT}"
(
  cd "$ROOT_DIR/web"
  exec env \
    AGENT_SERVICE_URL="http://127.0.0.1:${AGENT_PORT}" \
    MCP_SERVER_URL="http://127.0.0.1:${MCP_PORT}" \
    MALL_SERVICE_URL="http://127.0.0.1:${MALL_PORT}" \
    npm run dev -- --hostname 127.0.0.1 --port "$WEB_PORT"
) &
pids+=("$!")

echo "Status page: http://127.0.0.1:${WEB_PORT}/status"
wait
