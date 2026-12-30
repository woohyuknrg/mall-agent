import json
import sqlite3
from pathlib import Path

from agents.memory import SQLiteSession
from fastapi.testclient import TestClient

from agent_service.api import router as router_module
from agent_service.core.config import load_settings
from agent_service.main import app
from agent_service.models.chat import ToolStep
from agent_service.services.agent_runtime import AgentRunResult

client = TestClient(app)
USER_A = "user-aaaa-1111"
USER_B = "user-bbbb-2222"


def make_settings(tmp_path: Path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
model:
  name: deepseek-flash
  base_url: https://api.deepseek.com/v1
  wire_api: responses
  api_key_env: OPENAI_API_KEY
runtime:
  session_db_path: {tmp_path / 'conversations.sqlite3'}
""".strip(),
        encoding="utf-8",
    )
    return load_settings(
        config_path,
        environ={"OPENAI_API_KEY": "test-key"},
        dotenv_path=None,
    )


def install_fake_agent(monkeypatch, settings) -> list[str]:
    calls: list[str] = []

    async def fake_run_agent(message: str, conversation_id: str, *, settings, user_id):
        calls.append(conversation_id)
        session = SQLiteSession(
            session_id=conversation_id,
            db_path=settings.session_db_path,
        )
        await session.add_items(
            [
                {"role": "user", "content": message},
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "已记录你的需求。"}],
                },
            ]
        )
        return AgentRunResult(output="已记录你的需求。", tools_used=["search_products"])

    monkeypatch.setattr(router_module, "get_settings", lambda: settings)
    monkeypatch.setattr(router_module, "run_agent", fake_run_agent)
    return calls


def test_chat_without_api_key_returns_actionable_503(monkeypatch) -> None:
    settings = load_settings(environ={}, dotenv_path=None)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)

    response = client.post(
        "/api/v1/chat",
        headers={"X-User-Id": USER_A},
        json={"message": "推荐一台笔记本"},
    )

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_chat_requires_user_id(monkeypatch) -> None:
    settings = load_settings(environ={}, dotenv_path=None)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)

    response = client.post("/api/v1/chat", json={"message": "推荐一台笔记本"})

    assert response.status_code == 422


def test_sse_chat_sends_deltas_and_records_owned_turn(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)

    async def fake_stream(message, conversation_id, *, settings, user_id):
        yield ToolStep(id=1, tool="search_products", status="running", text="正在筛选商品")
        yield ToolStep(id=1, tool="search_products", status="completed", text="找到 2 款商品")
        yield "预算\n"
        yield "多少？"
        yield AgentRunResult(output="预算\n多少？", tools_used=["search_products"])

    monkeypatch.setattr(router_module, "stream_agent", fake_stream)
    headers = {"X-User-Id": USER_A, "Accept": "text/event-stream"}
    response = client.post("/api/v1/chat", headers=headers, json={"message": "挑电脑"})
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    opened, started, finished, first, second, done, end = response.text.split("\n\n")
    assert opened == ": connected"
    assert json.loads(started.removeprefix("event: step\ndata: "))["status"] == "running"
    assert json.loads(finished.removeprefix("event: step\ndata: "))["status"] == "completed"
    assert end == ""
    assert json.loads(first.removeprefix("event: delta\ndata: ")) == {"text": "预算\n"}
    assert json.loads(second.removeprefix("event: delta\ndata: ")) == {"text": "多少？"}
    reply = json.loads(done.removeprefix("event: done\ndata: "))
    assert reply["title"] == "挑电脑"
    assert reply["tools_used"] == ["search_products"]
    assert "output" not in reply
    history = client.get("/api/v1/conversations", headers=headers).json()["conversations"]
    assert history[0]["preview"] == "预算 多少？"
    assert history[0]["conversation_id"] == reply["conversation_id"]

    denied = client.post(
        "/api/v1/chat",
        headers={**headers, "X-User-Id": USER_B},
        json={"message": "继续", "conversation_id": reply["conversation_id"]},
    )
    assert denied.status_code == 404
    assert denied.json()["detail"] == "会话不存在"


def test_sse_chat_failure_never_emits_done_or_saves_partial_preview(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)

    async def failing_stream(message, conversation_id, *, settings, user_id):
        yield "查询中"
        raise RuntimeError("private upstream details")

    monkeypatch.setattr(router_module, "stream_agent", failing_stream)
    headers = {"X-User-Id": USER_A, "Accept": "text/event-stream"}
    response = client.post("/api/v1/chat", headers=headers, json={"message": "挑电脑"})
    assert "event: delta" in response.text
    assert "event: error" in response.text
    assert "event: done" not in response.text
    assert "private upstream details" not in response.text
    assert not client.get("/api/v1/conversations", headers=headers).json()["conversations"]


def test_chat_creates_reuses_and_lists_conversation(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    calls = install_fake_agent(monkeypatch, settings)
    headers = {"X-User-Id": USER_A}

    first = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"message": "想买一台开发用的笔记本"},
    )

    assert first.status_code == 200
    first_payload = first.json()
    conversation_id = first_payload["conversation_id"]
    assert len(conversation_id) == 32
    assert first_payload["title"] == "想买一台开发用的笔记本"
    assert first_payload["output"] == "已记录你的需求。"
    assert first_payload["tools_used"] == ["search_products"]
    assert first_payload["model"] == "deepseek-flash"

    second = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"message": "预算一万元以内", "conversation_id": conversation_id},
    )

    assert second.status_code == 200
    assert second.json()["conversation_id"] == conversation_id
    assert calls == [conversation_id, conversation_id]

    listing = client.get("/api/v1/conversations", headers=headers)

    assert listing.status_code == 200
    conversations = listing.json()["conversations"]
    assert len(conversations) == 1
    assert conversations[0]["conversation_id"] == conversation_id
    assert conversations[0]["title"] == "想买一台开发用的笔记本"
    assert conversations[0]["preview"] == "已记录你的需求。"


def test_conversation_lifecycle_and_user_isolation(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    calls = install_fake_agent(monkeypatch, settings)
    headers_a = {"X-User-Id": USER_A}
    headers_b = {"X-User-Id": USER_B}

    created = client.post(
        "/api/v1/chat",
        headers=headers_a,
        json={"message": "给父母挑一台安静的空调"},
    )
    conversation_id = created.json()["conversation_id"]

    assert client.get("/api/v1/conversations", headers=headers_b).json() == {
        "conversations": []
    }
    assert (
        client.get(f"/api/v1/conversations/{conversation_id}", headers=headers_b).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/conversations/{conversation_id}",
            headers=headers_b,
            json={"title": "越权修改"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/conversations/{conversation_id}",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/chat",
            headers=headers_b,
            json={"message": "越权续聊", "conversation_id": conversation_id},
        ).status_code
        == 404
    )
    assert calls == [conversation_id]

    renamed = client.patch(
        f"/api/v1/conversations/{conversation_id}",
        headers=headers_a,
        json={"title": "  卧室空调选购  "},
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "卧室空调选购"

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers_a)
    assert detail.status_code == 200
    assert detail.json()["title"] == "卧室空调选购"
    assert detail.json()["messages"] == [
        {"role": "user", "content": "给父母挑一台安静的空调"},
        {"role": "assistant", "content": "已记录你的需求。"},
    ]

    deleted = client.delete(
        f"/api/v1/conversations/{conversation_id}",
        headers=headers_a,
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/conversations", headers=headers_a).json() == {
        "conversations": []
    }
    assert (
        client.get(f"/api/v1/conversations/{conversation_id}", headers=headers_a).status_code
        == 404
    )

    with sqlite3.connect(settings.session_db_path) as connection:
        remaining = connection.execute(
            "SELECT COUNT(*) FROM agent_messages WHERE session_id = ?",
            (conversation_id,),
        ).fetchone()[0]
    assert remaining == 0


def test_rename_rejects_blank_title(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    install_fake_agent(monkeypatch, settings)
    headers = {"X-User-Id": USER_A}
    created = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"message": "想买笔记本"},
    )
    conversation_id = created.json()["conversation_id"]

    response = client.patch(
        f"/api/v1/conversations/{conversation_id}",
        headers=headers,
        json={"title": "   "},
    )

    assert response.status_code == 422


def test_confirm_checks_ownership_and_reads_back_the_committed_order(tmp_path, monkeypatch):
    import httpx

    settings = make_settings(tmp_path)
    install_fake_agent(monkeypatch, settings)
    headers = {"X-User-Id": USER_A}
    chat = client.post("/api/v1/chat", headers=headers, json={"message": "买电脑"}).json()
    url = "/api/v1/orders/confirm"
    body = {"conversation_id": chat["conversation_id"], "confirmed": True, "draft_id": "a" * 32}
    order = {
        "order_id": "b" * 32, "draft_id": body["draft_id"], "name": "极光",
        "sku": "NB-B26", "quantity": 2, "price": 9199, "total": 18398, "status": "pending",
    }
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        assert request.headers["X-User-Id"] == USER_A
        if request.method == "POST":
            assert request.headers["Idempotency-Key"] == body["draft_id"]
            assert json.loads(request.content) == body
            return httpx.Response(200, json={"order_id": order["order_id"]})
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json=order)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.MockTransport(handler), **kw
    ))
    assert client.post(url, headers=headers, json={**body, "confirmed": False}).status_code == 400
    assert client.post(url, headers={"X-User-Id": USER_B}, json=body).status_code == 404
    assert client.post(url, headers=headers, json={**body, "sku": "x"}).status_code == 422
    assert not calls
    assert client.post(url, headers=headers, json=body).status_code == 502
    assert client.post(url, headers=headers, json=body).json() == order
    assert calls == [("POST", "/api/v1/orders"), ("GET", "/api/v1/orders/" + order["order_id"])] * 2
    client.delete("/api/v1/conversations/" + chat["conversation_id"], headers=headers)
    assert client.post(url, headers=headers, json=body).status_code == 404
    assert len(calls) == 4
