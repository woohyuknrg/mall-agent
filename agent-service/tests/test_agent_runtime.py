import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
from agents import OpenAIChatCompletionsModel, OpenAIResponsesModel
from agents.memory import SQLiteSession
from openai.types.responses import ResponseTextDeltaEvent

from agent_service.core.config import load_settings
from agent_service.models.plan import PlanCandidate, PurchasePlan
from agent_service.models.spec import BudgetPatch, SpecTurnPatch
from agent_service.services import agent_runtime
from agent_service.services.spec_service import apply_spec_patch
from agent_service.services.tool_progress import ToolProgress


def runtime_settings(tmp_path: Path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
model:
  name: qwen-plus
  base_url: https://llm.example.com/v1
  wire_api: responses
  api_key_env: OPENAI_API_KEY
runtime:
  max_turns: 3
  session_db_path: state/chat.sqlite3
  tracing_enabled: false
""".strip(),
        encoding="utf-8",
    )
    return load_settings(
        config_path,
        environ={"OPENAI_API_KEY": "test-key"},
        dotenv_path=None,
    )


def test_agent_uses_yaml_model_and_base_url(tmp_path: Path) -> None:
    settings = runtime_settings(tmp_path)

    agent = agent_runtime.build_agent(settings)

    assert isinstance(agent.model, OpenAIResponsesModel)
    assert agent.model.model == "qwen-plus"
    assert str(agent.model._client.base_url).rstrip("/") == "https://llm.example.com/v1"


def test_agent_supports_chat_completions_wire_api(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
model:
  name: openai-compatible-model
  base_url: https://llm.example.com/v1
  wire_api: chat_completions
runtime:
  session_db_path: state/chat.sqlite3
""".strip(),
        encoding="utf-8",
    )
    settings = load_settings(
        config_path,
        environ={"OPENAI_API_KEY": "test-key"},
        dotenv_path=None,
    )

    agent = agent_runtime.build_agent(settings)

    assert isinstance(agent.model, OpenAIChatCompletionsModel)


def test_run_agent_uses_configured_turns_session_and_tracing(tmp_path: Path, monkeypatch) -> None:
    settings = runtime_settings(tmp_path)
    runner_result = SimpleNamespace(final_output="你好", new_items=[])
    runner_run = AsyncMock(return_value=runner_result)
    monkeypatch.setattr(agent_runtime.Runner, "run", runner_run)

    result = asyncio.run(
        agent_runtime.run_agent(
            "想买电脑",
            "conv-12345678",
            user_id="test-user",
            settings=settings,
        )
    )

    assert result.output == "你好"
    call_kwargs = runner_run.await_args.kwargs
    assert call_kwargs["max_turns"] == 3
    assert call_kwargs["session"].session_id == "conv-12345678"
    assert call_kwargs["run_config"].tracing_disabled is True
    assert settings.session_db_path.exists()


def test_stream_agent_yields_text_before_completion_and_cancels_on_close(tmp_path, monkeypatch):
    settings = runtime_settings(tmp_path)

    async def events():
        yield SimpleNamespace(type="raw_response_event", data=SimpleNamespace(delta="工具参数"))
        yield SimpleNamespace(
            type="raw_response_event",
            data=ResponseTextDeltaEvent.model_construct(delta="你好"),
        )
        raise AssertionError("stream was consumed past the first delta")

    result = SimpleNamespace(stream_events=events, is_complete=False, cancel=Mock())
    run_streamed = Mock(return_value=result)
    monkeypatch.setattr(agent_runtime.Runner, "run_streamed", run_streamed)

    async def scenario():
        stream = agent_runtime.stream_agent("选电脑", "test-stream", user_id="test-user", settings=settings)
        assert await anext(stream) == "你好"
        await stream.aclose()

    asyncio.run(scenario())
    result.cancel.assert_called_once()
    kwargs = run_streamed.call_args.kwargs
    assert kwargs["session"].session_id == "test-stream"
    assert kwargs["max_turns"] == 3
    assert kwargs["run_config"].tracing_disabled is True


def test_load_conversation_messages_filters_tool_items(tmp_path: Path) -> None:
    settings = runtime_settings(tmp_path)
    settings.session_db_path.parent.mkdir(parents=True, exist_ok=True)

    async def scenario() -> list:
        session = SQLiteSession(
            session_id="history-test",
            db_path=settings.session_db_path,
        )
        await session.add_items(
            [
                {"role": "user", "content": "想买笔记本"},
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "预算与用途是什么？"}],
                },
                {"type": "function_call", "name": "search_products"},
            ]
        )
        return await agent_runtime.load_conversation_messages(
            "history-test",
            settings=settings,
        )

    messages = asyncio.run(scenario())

    assert [(message.role, message.content) for message in messages] == [
        ("user", "想买笔记本"),
        ("assistant", "预算与用途是什么？"),
    ]


def test_parallel_progress_pairs_results_and_hides_errors():
    progress = ToolProgress()
    call = {"type": "function_call", "name": "get_product_inventory"}
    output = {"type": "function_call_output"}
    first = progress.update({**call, "call_id": "one"})
    second = progress.update({**call, "call_id": "two"})
    assert first.status == second.status == "running"
    success = progress.update(
        {**output, "call_id": "two", "output": '{"name":"轻薄本","stock":0}'}
    )
    failure = progress.update({**output, "call_id": "one", "output": "internal error"})
    assert success.id == second.id and success.text == "轻薄本 · 库存 0 件"
    assert failure.id == first.id and failure.status == "failed"
    assert "internal" not in failure.text
    assert progress.update({**output, "call_id": "two"}) is None
    assert progress.update({"type": "reasoning", "call_id": "other"}) is None


def test_history_restores_only_the_associated_turns_steps(tmp_path):
    settings = runtime_settings(tmp_path)
    settings.session_db_path.parent.mkdir(parents=True, exist_ok=True)

    async def scenario():
        session = SQLiteSession(session_id="steps-test", db_path=settings.session_db_path)
        await session.add_items([
            {"role": "user", "content": "选电脑"},
            {"type": "function_call", "call_id": "a", "name": "search_products"},
            {"type": "function_call_output", "call_id": "a", "output": "[]"},
            {"role": "assistant", "content": "可以提高预算吗？"},
            {"role": "user", "content": "暂时不用"},
            {"role": "assistant", "content": "好的"},
        ])
        return await agent_runtime.load_conversation_messages("steps-test", settings=settings)

    messages = asyncio.run(scenario())
    assert [len(message.steps) for message in messages] == [0, 1, 0, 0]
    assert messages[1].steps[0].text == "未找到符合条件的商品"


def test_order_preview_is_structured_only_on_valid_tool_output():
    progress = ToolProgress()
    for call_id, output in [
        ("one", '{"sku":"NB-B26","name":"极光","price":9199,"quantity":2,"expires_at":123456,"draft_id":"'
                + "b" * 32 + '"}'),
        ("two", '{"error":"库存不足"}'),
    ]:
        progress.update({"type": "function_call", "call_id": call_id, "name": "prepare_order"})
        step = progress.update(
            {"type": "function_call_output", "call_id": call_id, "output": output}
        )
        if call_id == "one":
            assert step.order_preview.quantity == 2
            assert step.order_preview.price == 9199
        else:
            assert step.status == "failed"
            assert step.order_preview is None


def test_mcp_is_scoped_to_user_and_draft_arguments_are_server_controlled(tmp_path):
    from agents.tool_context import ToolContext

    settings = runtime_settings(tmp_path)
    mall = settings.mall.model_copy(update={"transport": "mcp", "draft_ttl_seconds": 120})
    agent = agent_runtime.build_agent(settings.model_copy(update={"mall": mall}), user_id="user-001")
    assert [tool.name for tool in agent.tools] == ["search_products", "prepare_order"]
    server, = agent.mcp_servers
    assert server.params["headers"] == {"X-User-Id": "user-001"}
    assert server.params["url"] == mall.mcp_url
    draft = next(tool for tool in agent.tools if tool.name == "prepare_order")
    assert set(draft.params_json_schema["properties"]) == {"sku", "quantity"}
    result = SimpleNamespace(is_error=False, structured_content={
        "draft_id": "a" * 32, "expires_at": 123456, "sku": "NB-B26",
        "quantity": 2, "price": 9199, "name": "极光",
    })
    mock = Mock(call_tool=AsyncMock(return_value=result))
    arguments = '{"sku":"NB-B26","quantity":2}'
    ctx = ToolContext(
        context=agent_runtime.ShoppingContext("user-001", "conv-001", mall, mock),
        tool_name="prepare_order", tool_call_id="call_1", tool_arguments=arguments,
    )
    output = asyncio.run(draft.on_invoke_tool(ctx, arguments))
    mock.call_tool.assert_awaited_once_with("prepare_order", {
        "conversation_id": "conv-001", "ttl_seconds": 120, "sku": "NB-B26", "quantity": 2,
    })
    assert "draft_id" in output


def test_mcp_search_progress_accepts_structured_result():
    progress = ToolProgress()
    progress.update({"type": "function_call", "call_id": "a", "name": "search_products"})
    step = progress.update({
        "type": "function_call_output", "call_id": "a", "output": '{"result":[{},{}]}'
    })
    assert step.text == "找到 2 款符合条件的商品"


def test_agent_prompt_and_search_tool_consume_saved_spec(tmp_path, monkeypatch):
    from agents.tool_context import ToolContext

    settings = runtime_settings(tmp_path)
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="around", reference=100),
        ),
        conversation_id="conv-spec-0001",
        message="预算 100 左右",
    )
    agent = agent_runtime.build_agent(settings, spec=spec)
    assert "版本 v1" in agent.instructions
    assert '"kind": "around"' in agent.instructions
    assert '"max": 105.0' in agent.instructions
    search = next(tool for tool in agent.tools if tool.name == "search_products")
    assert set(search.params_json_schema["properties"]) == {
        "max_price",
        "min_memory_gb",
        "max_weight_kg",
        "keyword",
        "tags",
        "use_case",
    }

    seen = []
    products = [
        {"sku": "LOW", "price": 79, "brand": "甲", "use_cases": [], "summary": ""},
        {"sku": "IN", "price": 80, "brand": "甲", "use_cases": [], "summary": ""},
        {"sku": "HIGH", "price": 105, "brand": "甲", "use_cases": [], "summary": ""},
        {"sku": "OUT", "price": 106, "brand": "甲", "use_cases": [], "summary": ""},
    ]

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json=products)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    ctx = ToolContext(
        context=agent_runtime.ShoppingContext(
            "user-001", "conv-spec-0001", settings.mall, None, spec
        ),
        tool_name="search_products",
        tool_call_id="call_search",
        tool_arguments="{}",
    )
    output = json.loads(asyncio.run(search.on_invoke_tool(ctx, "{}")))

    assert seen[0].url.params["min_price"] == "80"
    assert seen[0].url.params["max_price"] == "105"
    assert seen[0].url.params["category"] == "laptop"
    assert {item["sku"] for item in output} == {"IN", "HIGH"}

    missing_category = apply_spec_patch(
        None,
        SpecTurnPatch(),
        conversation_id="conv-spec-0002",
        message="推荐点什么",
    )
    missing_ctx = ToolContext(
        context=agent_runtime.ShoppingContext(
            "user-001", "conv-spec-0002", settings.mall, None, missing_category
        ),
        tool_name="search_products",
        tool_call_id="call_search_missing",
        tool_arguments="{}",
    )
    assert asyncio.run(search.on_invoke_tool(missing_ctx, "{}")) == "[]"
    assert len(seen) == 1


def test_plan_recommendation_agent_only_receives_validated_candidates(tmp_path):
    settings = runtime_settings(tmp_path)
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(category="laptop", budget=BudgetPatch(kind="max", max=8000)),
        conversation_id="conv-plan-agent-0001",
        message="8000以内电脑",
    )
    now = "2026-12-30T00:00:00Z"
    plan = PurchasePlan(
        plan_id="purchase_plan_agent_0001",
        conversation_id="conv-plan-agent-0001",
        user_id="user-001",
        status="running",
        goal="8000以内电脑",
        category="laptop",
        spec_version=1,
        created_at=now,
        updated_at=now,
    )
    candidate = PlanCandidate(
        sku="NB-XP14",
        name="星河 Pro 14",
        brand="华为",
        category="laptop",
        price=7599,
        stock=20,
        memory_gb=32,
        sources=["search"],
    )

    agent = agent_runtime.build_agent(
        settings, spec=spec, plan=plan, candidates=[candidate]
    )

    assert [tool.name for tool in agent.tools] == ["prepare_order"]
    assert agent.mcp_servers == []
    assert "只能从这些商品中推荐" in agent.instructions
    assert "NB-XP14" in agent.instructions
