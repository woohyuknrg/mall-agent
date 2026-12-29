import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from agents import OpenAIChatCompletionsModel, OpenAIResponsesModel
from agents.memory import SQLiteSession
from openai.types.responses import ResponseTextDeltaEvent

from agent_service.core.config import load_settings
from agent_service.services import agent_runtime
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
        stream = agent_runtime.stream_agent("选电脑", "test-stream", settings=settings)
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
