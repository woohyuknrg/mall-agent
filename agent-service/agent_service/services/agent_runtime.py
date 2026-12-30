from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager, nullcontext
from dataclasses import dataclass
from typing import Any

from agents import (
    Agent,
    OpenAIChatCompletionsModel,
    OpenAIResponsesModel,
    RunConfig,
    Runner,
)
from agents.items import ToolCallItem
from agents.mcp import MCPServerStreamableHttp, create_static_tool_filter
from agents.memory import SQLiteSession
from openai import AsyncOpenAI
from openai.types.responses import ResponseTextDeltaEvent

from agent_service.core.config import Settings, get_settings
from agent_service.models.chat import ConversationMessage, ToolStep
from agent_service.services.tool_progress import ToolProgress
from agent_service.tools.mall_tools import (
    ShoppingContext,
    get_product_detail,
    get_product_inventory,
    prepare_order,
    search_products,
)

INSTRUCTIONS = """
你是“Mall Agent”电商导购助理。你会和用户进行多轮对话，目标是帮助用户买到合适的商品。

工作方式：
1. 先确认预算、主要用途和关键偏好；信息不足时优先提出 1～2 个简短问题。
2. 需要价格、用途、卖点或库存信息时，必须调用商城工具，不得编造商品参数或库存。
3. 推荐前核对候选库存；如果多个候选项，请给出清晰的排序和取舍理由。
4. 后续轮次继续利用已有上下文，用户修改预算或偏好后及时重新检索。
5. 回复使用简体中文，先给结论，再给简短依据；保持简洁，必要时用短列表。
6. 商城数据是教学用 Mock 数据。请明确说明库存与价格来自模拟商城，不得声称已付款、已下单或已发货。
7. 用户明确要买某款、要求下单或确认购买时，结合上下文确定唯一 SKU，调用 prepare_order 生成确认卡，默认 1 件。商品不明确时先追问，单纯咨询时不要生成确认卡。
8. 确认卡生成后，提示用户核对商品、数量和总价，点击「确认下单」，再前往「我的订单」模拟支付。卡片编号仅供系统使用，不要展示或编造链接。工具失败时说明原因。查询已创建的订单请引导用户打开「我的订单」。
""".strip()


@dataclass(frozen=True)
class AgentRunResult:
    output: str
    tools_used: list[str]


def build_agent(
    settings: Settings | None = None,
    *,
    client: AsyncOpenAI | None = None,
    user_id: str | None = None,
) -> Agent:
    resolved = settings or get_settings()
    openai_client = client or AsyncOpenAI(
        api_key=resolved.openai_api_key or "not-configured",
        base_url=resolved.openai_base_url,
    )
    if resolved.wire_api == "responses":
        model = OpenAIResponsesModel(
            model=resolved.openai_model,
            openai_client=openai_client,
        )
    else:
        model = OpenAIChatCompletionsModel(
            model=resolved.openai_model,
            openai_client=openai_client,
        )
    products = [search_products, get_product_detail, get_product_inventory]
    servers = []
    if resolved.mall.transport == "mcp":
        servers.append(
            MCPServerStreamableHttp(
                name="mall-service",
                params={
                    "url": resolved.mall.mcp_url,
                    "headers": {"X-User-Id": user_id} if user_id else {},
                    "timeout": resolved.mall.timeout_seconds,
                },
                client_session_timeout_seconds=resolved.mall.timeout_seconds,
                cache_tools_list=True,
                use_structured_content=True,
                tool_filter=create_static_tool_filter(
                    allowed_tool_names=[tool.name for tool in products]
                ),
            )
        )
    return Agent(
        name="Mall Agent",
        instructions=INSTRUCTIONS,
        model=model,
        # Keep the model-facing draft schema limited to SKU and quantity.
        tools=[prepare_order] if servers else [*products, prepare_order],
        mcp_servers=servers,
    )


def _session_for(conversation_id: str, settings: Settings) -> SQLiteSession:
    db_path = settings.session_db_path
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return SQLiteSession(session_id=conversation_id, db_path=db_path)


def _extract_tool_names(items: list[Any]) -> list[str]:
    names: list[str] = []
    for item in items:
        if not isinstance(item, ToolCallItem):
            continue
        raw_item = getattr(item, "raw_item", None)
        name = getattr(raw_item, "name", None) or getattr(item, "title", None)
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    return names


@asynccontextmanager
async def _shopping_agent(settings: Settings, user_id: str, conversation_id: str):
    async with AsyncOpenAI(
        api_key=settings.openai_api_key, base_url=settings.openai_base_url
    ) as client:
        agent = build_agent(settings, client=client, user_id=user_id)
        server = agent.mcp_servers[0] if agent.mcp_servers else None
        async with server if server else nullcontext():
            yield agent, ShoppingContext(user_id, conversation_id, settings.mall, server)


async def run_agent(
    message: str,
    conversation_id: str,
    *,
    user_id: str,
    settings: Settings | None = None,
) -> AgentRunResult:
    resolved = settings or get_settings()
    async with _shopping_agent(resolved, user_id, conversation_id) as (agent, context):
        result = await Runner.run(
            agent,
            message,
            context=context,
            session=_session_for(conversation_id, resolved),
            max_turns=resolved.max_turns,
            run_config=RunConfig(tracing_disabled=not resolved.runtime.tracing_enabled),
        )

    return AgentRunResult(
        output=str(result.final_output or ""),
        tools_used=_extract_tool_names(result.new_items),
    )


async def stream_agent(
    message: str,
    conversation_id: str,
    *,
    user_id: str,
    settings: Settings,
) -> AsyncGenerator[str | ToolStep | AgentRunResult]:
    progress = ToolProgress()
    async with _shopping_agent(settings, user_id, conversation_id) as (agent, context):
        result = Runner.run_streamed(
            agent,
            message,
            context=context,
            session=_session_for(conversation_id, settings),
            max_turns=settings.max_turns,
            run_config=RunConfig(tracing_disabled=not settings.runtime.tracing_enabled),
        )
        async with aclosing(result.stream_events()) as events:
            try:
                async for event in events:
                    if event.type == "run_item_stream_event" and event.name in {
                        "tool_called",
                        "tool_output",
                    }:
                        step = progress.update(event.item.to_input_item())
                        if step:
                            yield step
                    elif (
                        event.type == "raw_response_event"
                        and isinstance(event.data, ResponseTextDeltaEvent)
                        and event.data.delta
                    ):
                        yield event.data.delta
            finally:
                if not result.is_complete:
                    result.cancel()

        yield AgentRunResult(
            output=str(result.final_output or ""),
            tools_used=_extract_tool_names(result.new_items),
        )


def _message_from_item(item: Any) -> ConversationMessage | None:
    if not isinstance(item, dict):
        return None

    role = item.get("role")
    if role not in {"user", "assistant"}:
        return None

    content = item.get("content")
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") in {
                None,
                "input_text",
                "output_text",
                "text",
            }:
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)

    normalized = "\n".join(part for part in parts if part).strip()
    if not normalized:
        return None
    return ConversationMessage(role=role, content=normalized)


async def load_conversation_messages(
    conversation_id: str,
    *,
    settings: Settings | None = None,
) -> list[ConversationMessage]:
    resolved = settings or get_settings()
    session = _session_for(conversation_id, resolved)
    items = await session.get_items()
    messages = []
    progress = ToolProgress()
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") in {"function_call", "function_call_output"}:
            progress.update(item)
            continue
        message = _message_from_item(item)
        if not message:
            continue
        if message.role == "assistant":
            steps = [step for step in progress.calls.values() if step.status != "running"]
            if steps:
                message.steps = steps
        messages.append(message)
        progress = ToolProgress()
    return messages
