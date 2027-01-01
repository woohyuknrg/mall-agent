import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated

import httpx
from fastapi import APIRouter, Header, HTTPException, Path, Response
from fastapi.responses import StreamingResponse

from agent_service.core.config import Settings, get_settings
from agent_service.models.chat import (
    CONVERSATION_ID_PATTERN,
    ChatRequest,
    ChatResponse,
    ConfirmedOrder,
    ConfirmOrder,
    ConversationListResponse,
    ConversationResponse,
    ConversationSummary,
    RenameConversationRequest,
    ToolStep,
)
from agent_service.models.spec import ProcurementSpec
from agent_service.repositories import conversation_repository, spec_repository
from agent_service.services import spec_service
from agent_service.services.agent_runtime import (
    AgentRunResult,
    load_conversation_messages,
    run_agent,
    stream_agent,
)

logger = logging.getLogger(__name__)
MODEL_ERROR = "模型服务暂时不可用，请检查 config.yaml 中的模型、base_url、wire_api 与 API Key"
SPEC_ERROR = "未能提取并保存采购 SPEC，本轮已停止商品推荐，请检查需求描述或模型服务后重试"
api_router = APIRouter()
ConversationId = Annotated[
    str,
    Path(min_length=8, max_length=64, pattern=CONVERSATION_ID_PATTERN),
]
UserId = Annotated[
    str,
    Header(
        alias="X-User-Id",
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="浏览器生成的稳定匿名用户 ID，用于隔离会话",
    ),
]


@api_router.get("/health", tags=["system"])
def health_check() -> dict[str, str | bool]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "agent-service",
        "sdk": "openai-agents",
        "model": settings.openai_model,
        "base_url": settings.openai_base_url,
        "wire_api": settings.wire_api,
        "mall_transport": settings.mall.transport,
        "configured": bool(settings.openai_api_key),
        "session_store": "sqlite",
    }


def _record_reply(
    settings: Settings,
    conversation_id: str,
    user_id: str,
    message: str,
    result: AgentRunResult,
    spec: ProcurementSpec,
) -> ChatResponse:
    title = conversation_repository.record_turn(
        settings.session_db_path,
        conversation_id,
        user_id,
        message=message,
        output=result.output,
    )
    return ChatResponse(
        conversation_id=conversation_id,
        title=title,
        output=result.output,
        tools_used=result.tools_used,
        model=settings.openai_model,
        spec=spec,
    )


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _stream_reply(
    settings: Settings, conversation_id: str, user_id: str, message: str
) -> AsyncIterator[str]:
    parts: list[str] = []
    # Flush headers through the proxy before the first model or tool event.
    yield ": connected\n\n"
    yield _sse("phase", {"phase": "extracting_spec"})
    try:
        spec = await spec_service.update_specification(
            conversation_id=conversation_id,
            user_id=user_id,
            message=message,
            settings=settings,
        )
    except spec_service.SpecExtractionError as exc:
        logger.warning("SPEC extraction rejected for conversation %s: %s", conversation_id, exc)
        yield _sse("error", {"detail": str(exc)})
        return
    except spec_repository.SpecVersionConflictError as exc:
        yield _sse("error", {"detail": str(exc)})
        return
    except conversation_repository.ConversationAccessError:
        yield _sse("error", {"detail": "会话不存在"})
        return
    except Exception:
        logger.exception("SPEC extraction failed for conversation %s", conversation_id)
        yield _sse("error", {"detail": SPEC_ERROR})
        return

    # The snapshot is committed before any recommendation or tool work begins.
    yield _sse("spec", spec.model_dump(mode="json"))
    yield _sse("phase", {"phase": "generating"})
    try:
        async with aclosing(
            stream_agent(
                message,
                conversation_id,
                user_id=user_id,
                settings=settings,
                spec=spec,
            )
        ) as stream:
            async for item in stream:
                if isinstance(item, ToolStep):
                    yield _sse("step", item.model_dump())
                    continue
                if isinstance(item, str):
                    parts.append(item)
                    yield _sse("delta", {"text": item})
                    continue

                reply = _record_reply(settings, conversation_id, user_id, message, item, spec)
                # Tool turns may emit preliminary text outside the final answer.
                exclude = {"output"} if "".join(parts) == reply.output else set()
                yield _sse("done", reply.model_dump(exclude=exclude))
                return
        yield _sse("error", {"detail": "模型回复中断，请重试"})
    except conversation_repository.ConversationAccessError:
        yield _sse("error", {"detail": "会话不存在"})
    except Exception:
        logger.exception("Agent stream failed for conversation %s", conversation_id)
        yield _sse("error", {"detail": MODEL_ERROR})


@api_router.post(
    "/chat",
    response_model=ChatResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
    tags=["agent"],
)
async def chat(
    request: ChatRequest, user_id: UserId, accept: Annotated[str, Header()] = ""
) -> ChatResponse | StreamingResponse:
    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(
            status_code=503,
            detail="未配置模型 API Key，请在 agent-service/.env 中设置 OPENAI_API_KEY",
        )

    conversation_id = request.conversation_id or uuid.uuid4().hex
    owner = conversation_repository.get_owner(settings.session_db_path, conversation_id)
    if owner is not None and owner != user_id:
        raise HTTPException(status_code=404, detail="会话不存在")

    try:
        if request.conversation_id and owner is None:
            legacy_messages = await load_conversation_messages(
                conversation_id,
                settings=settings,
            )
            if legacy_messages:
                conversation_repository.claim_legacy_conversation(
                    settings.session_db_path,
                    conversation_id,
                    user_id,
                    title_source=legacy_messages[0].content,
                    preview=legacy_messages[-1].content,
                )

        if "text/event-stream" in accept.lower():
            return StreamingResponse(
                _stream_reply(settings, conversation_id, user_id, request.message),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
            )

        spec = await spec_service.update_specification(
            conversation_id=conversation_id,
            user_id=user_id,
            message=request.message,
            settings=settings,
        )
        result = await run_agent(
            request.message,
            conversation_id,
            user_id=user_id,
            settings=settings,
            spec=spec,
        )
        return _record_reply(settings, conversation_id, user_id, request.message, result, spec)
    except conversation_repository.ConversationAccessError:
        raise HTTPException(status_code=404, detail="会话不存在") from None
    except spec_service.SpecExtractionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except spec_repository.SpecVersionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Agent run failed for conversation %s", conversation_id)
        raise HTTPException(status_code=502, detail=MODEL_ERROR) from exc


@api_router.get(
    "/conversations",
    response_model=ConversationListResponse,
    tags=["conversations"],
)
def list_conversations(user_id: UserId) -> ConversationListResponse:
    settings = get_settings()
    conversations = conversation_repository.list_conversations(
        settings.session_db_path,
        user_id,
    )
    return ConversationListResponse(conversations=conversations)


@api_router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationResponse,
    response_model_exclude_unset=True,
    tags=["conversations"],
)
async def get_conversation(
    conversation_id: ConversationId,
    user_id: UserId,
) -> ConversationResponse:
    settings = get_settings()
    conversation = conversation_repository.get_conversation(
        settings.session_db_path,
        conversation_id,
        user_id,
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    try:
        messages = await load_conversation_messages(
            conversation_id,
            settings=settings,
        )
        spec = spec_repository.get_latest_spec(
            settings.session_db_path,
            conversation_id,
            user_id,
        )
    except Exception as exc:
        logger.exception("Failed to load conversation %s", conversation_id)
        raise HTTPException(status_code=500, detail="读取会话历史失败") from exc

    return ConversationResponse(
        conversation_id=conversation_id,
        title=conversation.title,
        messages=messages,
        spec=spec,
    )


@api_router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationSummary,
    tags=["conversations"],
)
def rename_conversation(
    conversation_id: ConversationId,
    request: RenameConversationRequest,
    user_id: UserId,
) -> ConversationSummary:
    settings = get_settings()
    conversation = conversation_repository.rename_conversation(
        settings.session_db_path,
        conversation_id,
        user_id,
        request.title,
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return conversation


@api_router.delete(
    "/conversations/{conversation_id}",
    status_code=204,
    tags=["conversations"],
)
def delete_conversation(conversation_id: ConversationId, user_id: UserId) -> Response:
    settings = get_settings()
    deleted = conversation_repository.delete_conversation(
        settings.session_db_path,
        conversation_id,
        user_id,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="会话不存在")
    return Response(status_code=204)


@api_router.post("/orders/confirm", tags=["orders"])
async def confirm_order(request: ConfirmOrder, user_id: UserId) -> ConfirmedOrder:
    settings = get_settings()
    if not request.confirmed:
        raise HTTPException(400, "请先确认订单")
    owner = conversation_repository.get_owner(settings.session_db_path, request.conversation_id)
    if owner != user_id:
        raise HTTPException(404, "会话不存在")
    try:
        async with httpx.AsyncClient(
            base_url=settings.mall_service_url,
            timeout=settings.mall.timeout_seconds,
            headers={"X-User-Id": user_id},
        ) as client:
            created = await client.post(
                "/api/v1/orders",
                json=request.model_dump(),
                headers={"Idempotency-Key": request.draft_id},
            )
            if created.status_code in {400, 404, 409, 410}:
                raise HTTPException(created.status_code, created.json()["detail"])
            created.raise_for_status()
            order_id = uuid.UUID(hex=created.json()["order_id"]).hex
            detail = await client.get(f"/api/v1/orders/{order_id}")
            detail.raise_for_status()
            order = ConfirmedOrder.model_validate(detail.json())
            if order.order_id != order_id or order.draft_id != request.draft_id:
                raise ValueError("Order mismatch")
            return order
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.warning("Could not verify order for draft %s", request.draft_id, exc_info=True)
        raise HTTPException(502, "订单结果暂未核实，请重试同一张确认卡或查看我的订单") from exc
