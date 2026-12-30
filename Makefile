.PHONY: install dev check test lint build clean export-session mcp-demo mall-mcp mcp-server

SESSION_ID ?=
EXPORT_FILE ?=
CODEX_EXPORT_SCRIPT ?= $(firstword $(wildcard .agents/skills/codex-export/scripts/export.py skills/codex-export/scripts/export.py))
PYTHON ?= python3

export PYTHON
MALL_PORT ?= 8002
MCP_PORT ?= 8003

install:
	$(PYTHON) -m pip install --editable "agent-service[dev]" --editable "mall-service[dev]" --editable "mcp-server[dev]"
	npm --prefix web install

dev:
	./scripts/dev.sh

check:
	./scripts/check.sh

test:
	cd agent-service && $(PYTHON) -m pytest
	cd mall-service && $(PYTHON) -m pytest
	cd mcp-server && $(PYTHON) -m pytest
	npm --prefix web run typecheck

lint:
	cd agent-service && $(PYTHON) -m ruff check .
	cd mall-service && $(PYTHON) -m ruff check .
	cd mcp-server && $(PYTHON) -m ruff check .
	npm --prefix web run typecheck

build:
	npm --prefix web run build

export-session:
	@if [ -z "$(SESSION_ID)" ] || [ -z "$(EXPORT_FILE)" ]; then \
		echo "用法: make export-session SESSION_ID=<session-id> EXPORT_FILE=<file.md>"; \
		exit 1; \
	fi
	@if [ -z "$(CODEX_EXPORT_SCRIPT)" ]; then \
		echo "未找到 codex-export，请先安装该 skill。"; \
		exit 1; \
	fi
	@mkdir -p "$$(dirname "$(EXPORT_FILE)")"
	$(PYTHON) "$(CODEX_EXPORT_SCRIPT)" "$(SESSION_ID)" "$(EXPORT_FILE)" --brief

clean:
	rm -rf web/.next web/out
	rm -rf agent-service/.pytest_cache agent-service/.ruff_cache
	rm -rf mall-service/.pytest_cache mall-service/.ruff_cache

mall-mcp:
	./scripts/dev.sh mall-mcp

mcp-server:
	cd mcp-server && MCP_MALL_URL=http://127.0.0.1:$(MALL_PORT) $(PYTHON) -m uvicorn mall_mcp.main:app --host 127.0.0.1 --port $(MCP_PORT)

mcp-demo:
	$(PYTHON) mcp-server/examples/mcp_client.py --url http://127.0.0.1:$(MCP_PORT)/mcp
