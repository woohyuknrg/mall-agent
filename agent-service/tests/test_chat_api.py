import json
import sqlite3
from pathlib import Path

from agents.memory import SQLiteSession
from fastapi.testclient import TestClient

from agent_service.api import router as router_module
from agent_service.core.config import load_settings
from agent_service.main import app
from agent_service.models.category import (
    CategoryAttributeDefinition,
    CategoryAttributesResponse,
    CategoryDecision,
    CategorySummary,
)
from agent_service.models.chat import ToolStep
from agent_service.models.spec import (
    BrandPreferencePatch,
    BudgetPatch,
    SpecAttributeDraft,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import spec_repository
from agent_service.services import category_service, spec_service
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


PHONE_ATTRIBUTES = [
    CategoryAttributeDefinition(
        key="color", label="颜色", options=["土豪金", "银色", "黑色", "蓝色"]
    ),
    CategoryAttributeDefinition(
        key="memory_size",
        label="存储容量",
        options=["128GB", "256GB", "512GB", "1TB"],
        required=True,
    ),
]
LAPTOP_ATTRIBUTES = [
    CategoryAttributeDefinition(
        key="color", label="颜色", options=["深空灰", "银色", "黑色"]
    ),
    CategoryAttributeDefinition(
        key="memory_size", label="内存容量", options=["16GB", "32GB", "64GB"]
    ),
]
CATEGORIES = [
    CategorySummary(id="phone", name="手机", aliases=["手机", "智能手机"]),
    CategorySummary(id="laptop", name="电脑", aliases=["电脑", "笔记本", "笔记本电脑"]),
]


def install_fake_spec(monkeypatch, settings, patch: SpecTurnPatch | None = None) -> None:
    async def fake_list_categories(current_settings):
        return CATEGORIES

    async def fake_get_attributes(category: str, current_settings):
        definitions = PHONE_ATTRIBUTES if category == "phone" else LAPTOP_ATTRIBUTES
        return CategoryAttributesResponse(
            category=category,
            attributes=[item.key for item in definitions],
            definitions=definitions,
        )

    async def fake_decision(previous, message: str, categories, current_settings):
        if "手机" in message:
            return CategoryDecision(category="phone", explicit=True)
        if "空调" in message:
            return CategoryDecision(category=None, explicit=True)
        if "电脑" in message or "笔记本" in message:
            return CategoryDecision(category="laptop", explicit=True)
        if previous and previous.category:
            return CategoryDecision(category=previous.category, explicit=False)
        if patch and patch.category:
            return CategoryDecision(category=patch.category, explicit=False)
        return CategoryDecision(category=None, explicit=False)

    async def fake_extract(
        current,
        message: str,
        current_settings,
        *,
        category=None,
        category_attributes=None,
    ):
        result = patch or SpecTurnPatch()
        return result.model_copy(update={"category": category})

    monkeypatch.setattr(category_service, "list_categories", fake_list_categories)
    monkeypatch.setattr(category_service, "get_category_attributes", fake_get_attributes)
    monkeypatch.setattr(spec_service, "determine_category", fake_decision)
    monkeypatch.setattr(spec_service, "extract_spec_patch", fake_extract)


def install_fake_agent(monkeypatch, settings) -> list[str]:
    calls: list[str] = []
    install_fake_spec(monkeypatch, settings)

    async def fake_run_agent(
        message: str, conversation_id: str, *, settings, user_id, spec=None
    ):
        assert spec is not None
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
    install_fake_spec(monkeypatch, settings)

    async def fake_stream(message, conversation_id, *, settings, user_id, spec):
        assert spec.version == 1
        assert spec.budget.kind == "unspecified"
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
    (
        opened,
        extracting,
        spec_event,
        generating,
        started,
        finished,
        first,
        second,
        done,
        end,
    ) = response.text.split("\n\n")
    assert opened == ": connected"
    assert json.loads(extracting.removeprefix("event: phase\ndata: ")) == {
        "phase": "extracting_spec"
    }
    assert json.loads(spec_event.removeprefix("event: spec\ndata: "))["version"] == 1
    assert json.loads(generating.removeprefix("event: phase\ndata: ")) == {
        "phase": "generating"
    }
    assert json.loads(started.removeprefix("event: step\ndata: "))["status"] == "running"
    assert json.loads(finished.removeprefix("event: step\ndata: "))["status"] == "completed"
    assert end == ""
    assert json.loads(first.removeprefix("event: delta\ndata: ")) == {"text": "预算\n"}
    assert json.loads(second.removeprefix("event: delta\ndata: ")) == {"text": "多少？"}
    reply = json.loads(done.removeprefix("event: done\ndata: "))
    assert reply["title"] == "挑电脑"
    assert reply["tools_used"] == ["search_products"]
    assert reply["spec"]["version"] == 1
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
    install_fake_spec(monkeypatch, settings)

    async def failing_stream(message, conversation_id, *, settings, user_id, spec):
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
    with sqlite3.connect(settings.session_db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM procurement_spec_snapshots").fetchone()[0] == 1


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
    assert first_payload["spec"]["version"] == 1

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
        spec_rows = connection.execute(
            "SELECT COUNT(*) FROM procurement_spec_snapshots WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()[0]
    assert remaining == 0
    assert spec_rows == 0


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


def _event_payloads(body: str, event: str) -> list[dict]:
    payloads = []
    for frame in body.split("\n\n"):
        if frame.startswith(f"event: {event}\ndata: "):
            payloads.append(json.loads(frame.removeprefix(f"event: {event}\ndata: ")))
    return payloads


def test_each_turn_persists_versioned_spec_before_agent_runs(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)
    install_fake_spec(monkeypatch, settings, patch=SpecTurnPatch(category="laptop"))

    async def fake_extract(
        previous, message: str, current_settings, *, category=None, category_attributes=None
    ):
        if "100 左右" in message:
            return SpecTurnPatch(
                category="laptop",
                budget=BudgetPatch(kind="around", reference=100, source_text="100 左右"),
                use_cases=[
                    UseCaseRequirement(
                        name="development",
                        priority="primary",
                        constraint="hard",
                        source_text="主要开发",
                    ),
                    UseCaseRequirement(
                        name="gaming",
                        priority="secondary",
                        constraint="soft",
                        source_text="偶尔玩游戏",
                    ),
                ],
            )
        return SpecTurnPatch(
            brand_preferences=BrandPreferencePatch(
                mode="preferred", include=["联想"], source_text="品牌优先联想"
            )
        )

    seen: list = []

    async def fake_stream(message, conversation_id, *, settings, user_id, spec):
        snapshots = spec_repository.list_spec_snapshots(
            settings.session_db_path, conversation_id, user_id
        )
        assert len(snapshots) == spec.version
        assert snapshots[-1] == spec
        seen.append(spec)
        yield AgentRunResult(output=f"已处理：{message}", tools_used=[])

    monkeypatch.setattr(spec_service, "extract_spec_patch", fake_extract)
    monkeypatch.setattr(router_module, "stream_agent", fake_stream)
    headers = {"X-User-Id": USER_A, "Accept": "text/event-stream"}

    first = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"message": "预算 100 左右，主要开发，偶尔玩游戏"},
    )
    assert first.status_code == 200
    first_spec = _event_payloads(first.text, "spec")[0]
    assert first_spec["version"] == 1
    assert first_spec["budget"]["kind"] == "around"
    assert first_spec["budget"]["reference"] == 100
    assert first_spec["budget"]["min"] == 80
    assert first_spec["budget"]["max"] == 105
    assert first_spec["budget"]["constraint"] == "hard"
    assert [item["constraint"] for item in first_spec["use_cases"]] == ["hard", "soft"]
    assert first.text.index("event: spec") < first.text.index("event: phase\ndata: {\"phase\": \"generating\"}")

    conversation_id = first_spec["conversation_id"]
    second = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"message": "品牌优先联想", "conversation_id": conversation_id},
    )
    assert second.status_code == 200
    second_spec = _event_payloads(second.text, "spec")[0]
    assert second_spec["version"] == 2
    assert second_spec["turn"] == 2
    assert second_spec["budget"] == first_spec["budget"]
    assert second_spec["use_cases"] == first_spec["use_cases"]
    assert second_spec["brand_preferences"]["mode"] == "preferred"
    assert second_spec["brand_preferences"]["include"] == ["联想"]

    snapshots = spec_repository.list_spec_snapshots(
        settings.session_db_path, conversation_id, USER_A
    )
    assert [snapshot.version for snapshot in snapshots] == [1, 2]
    assert snapshots[-1] == seen[-1]
    assert [spec.version for spec in seen] == [1, 2]

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()
    assert detail["spec"]["version"] == 2


def test_spec_extraction_failure_stops_before_recommendation(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)
    install_fake_spec(monkeypatch, settings)
    stream_called = False

    async def fail_extract(
        previous, message, current_settings, *, category=None, category_attributes=None
    ):
        raise spec_service.SpecExtractionError("采购需求无法结构化，本轮未继续推荐")

    async def fake_stream(*args, **kwargs):
        nonlocal stream_called
        stream_called = True
        yield AgentRunResult(output="不应出现", tools_used=[])

    monkeypatch.setattr(spec_service, "extract_spec_patch", fail_extract)
    monkeypatch.setattr(router_module, "stream_agent", fake_stream)
    response = client.post(
        "/api/v1/chat",
        headers={"X-User-Id": USER_A, "Accept": "text/event-stream"},
        json={"message": "随便推荐点什么"},
    )

    assert "event: phase" in response.text
    assert "event: error" in response.text
    assert "event: spec" not in response.text
    assert "event: delta" not in response.text
    assert not stream_called
    with sqlite3.connect(settings.session_db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM procurement_spec_snapshots").fetchone()[0] == 0


def test_phone_turn_emits_spec_with_recalled_attribute_values(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(router_module, "get_settings", lambda: settings)
    install_fake_spec(monkeypatch, settings)
    captured: dict[str, object] = {}

    async def phone_extract(
        previous, message, current_settings, *, category=None, category_attributes=None
    ):
        definitions = category_attributes or []
        captured["category"] = category
        captured["keys"] = [item.key for item in definitions]
        return SpecTurnPatch(
            category=category,
            budget=BudgetPatch(kind="max", max=9000),
            brand_preferences=BrandPreferencePatch(mode="preferred", include=["苹果"]),
            attributes=[
                SpecAttributeDraft(
                    key="color",
                    value="土豪金",
                    constraint="hard",
                    source_text="土豪金",
                )
            ],
        )

    async def fake_stream(message, conversation_id, *, settings, user_id, spec):
        assert spec.category == "phone"
        assert [item.key for item in spec.attributes] == ["color", "memory_size"]
        assert spec.attributes[0].value == "土豪金"
        assert spec.attributes[1].value is None
        yield AgentRunResult(output="为你找到土豪金手机。", tools_used=["search_products"])

    monkeypatch.setattr(spec_service, "extract_spec_patch", phone_extract)
    monkeypatch.setattr(router_module, "stream_agent", fake_stream)
    headers = {"X-User-Id": USER_A, "Accept": "text/event-stream"}
    response = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"message": "想买苹果手机，要土豪金，预算 9000 以内"},
    )

    assert response.status_code == 200
    spec = _event_payloads(response.text, "spec")[0]
    assert captured == {"category": "phone", "keys": ["color", "memory_size"]}
    assert spec["category"] == "phone"
    assert spec["brand_preferences"]["include"] == ["苹果"]
    assert spec["attributes"][0]["key"] == "color"
    assert spec["attributes"][0]["label"] == "颜色"
    assert spec["attributes"][0]["value"] == "土豪金"
    assert spec["attributes"][1]["key"] == "memory_size"
    assert spec["attributes"][1]["value"] is None

    detail = client.get(
        f"/api/v1/conversations/{spec['conversation_id']}", headers=headers
    ).json()
    assert detail["spec"]["attributes"][0]["value"] == "土豪金"
