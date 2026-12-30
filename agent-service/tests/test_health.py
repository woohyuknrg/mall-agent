from fastapi.testclient import TestClient

from agent_service.core.config import get_settings
from agent_service.main import app
from agent_service.services.agent_runtime import build_agent

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "agent-service"
    assert payload["sdk"] == "openai-agents"
    assert payload["session_store"] == "sqlite"
    assert payload["mall_transport"] in {"http", "mcp"}
    assert payload["base_url"]
    assert payload["wire_api"] in {"chat_completions", "responses"}


def test_agent_runtime_builds() -> None:
    settings = get_settings()
    mall = settings.mall.model_copy(update={"transport": "http"})
    agent = build_agent(settings.model_copy(update={"mall": mall}))
    assert not agent.mcp_servers

    assert agent.name == "Mall Agent"
    assert [tool.name for tool in agent.tools] == [
        "search_products",
        "get_product_detail",
        "get_product_inventory",
        "prepare_order",
    ]
