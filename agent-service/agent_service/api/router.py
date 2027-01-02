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
    PlanSpecUpdateRequest,
    PlanStateResponse,
    RenameConversationRequest,
    ToolStep,
)
from agent_service.models.plan import PlanChoice, PurchasePlan, RecommendationTrace
from agent_service.models.spec import (
    AttributeConstraint,
    BudgetPatch,
    ProcurementSpec,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import (
    conversation_repository,
    plan_repository,
    recommendation_repository,
    spec_repository,
)
from agent_service.services import plan_engine, spec_service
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
    plan: PurchasePlan | None = None,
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
        plan=plan,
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

    yield _sse("spec", spec.model_dump(mode="json"))
    yield _sse("phase", {"phase": "planning"})
    try:
        advance = await plan_engine.advance_plan(
            conversation_id=conversation_id,
            user_id=user_id,
            spec=spec,
            settings=settings,
        )
    except plan_repository.PlanVersionConflictError as exc:
        yield _sse("error", {"detail": str(exc)})
        return
    except Exception:
        logger.exception("Plan advance failed for conversation %s", conversation_id)
        yield _sse("error", {"detail": "采购计划执行失败，请稍后重试"})
        return

    yield _sse("plan", advance.plan.model_dump(mode="json"))
    if advance.direct_reply is not None:
        yield _sse("phase", {"phase": "generating"})
        parts.append(advance.direct_reply)
        yield _sse("delta", {"text": advance.direct_reply})
        result = AgentRunResult(output=advance.direct_reply, tools_used=[])
        reply = _record_reply(
            settings, conversation_id, user_id, message, result, spec, advance.plan
        )
        yield _sse("done", reply.model_dump(exclude={"output"}))
        return

    yield _sse("phase", {"phase": "generating"})
    try:
        async with aclosing(
            stream_agent(
                message,
                conversation_id,
                user_id=user_id,
                settings=settings,
                spec=spec,
                plan=advance.plan,
                candidates=advance.candidates,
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

                completed_plan = plan_engine.complete_plan(
                    plan=advance.plan,
                    candidates=advance.candidates,
                    output=item.output,
                    settings=settings,
                    spec=spec,
                )
                yield _sse("plan", completed_plan.model_dump(mode="json"))
                reply = _record_reply(
                    settings,
                    conversation_id,
                    user_id,
                    message,
                    item,
                    spec,
                    completed_plan,
                )
                # Tool turns may emit preliminary text outside the final answer.
                exclude = {"output"} if "".join(parts) == reply.output else set()
                yield _sse("done", reply.model_dump(exclude=exclude))
                return
        yield _sse("error", {"detail": "模型回复中断，请重试"})
    except conversation_repository.ConversationAccessError:
        yield _sse("error", {"detail": "会话不存在"})
    except Exception:
        logger.exception("Agent stream failed for conversation %s", conversation_id)
        try:
            failed_plan = plan_engine.fail_plan(
                plan=advance.plan,
                code="RECOMMENDATION_FAILED",
                action="retry_recommendation",
                settings=settings,
            )
            yield _sse("plan", failed_plan.model_dump(mode="json"))
        except Exception:
            logger.exception("Could not persist failed plan %s", advance.plan.plan_id)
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
        advance = await plan_engine.advance_plan(
            conversation_id=conversation_id,
            user_id=user_id,
            spec=spec,
            settings=settings,
        )
        if advance.direct_reply is not None:
            result = AgentRunResult(output=advance.direct_reply, tools_used=[])
            return _record_reply(
                settings,
                conversation_id,
                user_id,
                request.message,
                result,
                spec,
                advance.plan,
            )
        result = await run_agent(
            request.message,
            conversation_id,
            user_id=user_id,
            settings=settings,
            spec=spec,
            plan=advance.plan,
            candidates=advance.candidates,
        )
        completed_plan = plan_engine.complete_plan(
            plan=advance.plan,
            candidates=advance.candidates,
            output=result.output,
            settings=settings,
            spec=spec,
        )
        return _record_reply(
            settings,
            conversation_id,
            user_id,
            request.message,
            result,
            spec,
            completed_plan,
        )
    except conversation_repository.ConversationAccessError:
        raise HTTPException(status_code=404, detail="会话不存在") from None
    except spec_service.SpecExtractionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except spec_repository.SpecVersionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except plan_repository.PlanVersionConflictError as exc:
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
        plan = plan_repository.get_latest_plan(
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
        plan=plan,
    )


@api_router.get(
    "/conversations/{conversation_id}/recommendation-runs",
    response_model=list[RecommendationTrace],
    tags=["conversations"],
)
def list_recommendation_runs(
    conversation_id: ConversationId,
    user_id: UserId,
) -> list[RecommendationTrace]:
    settings = get_settings()
    owner = conversation_repository.get_owner(settings.session_db_path, conversation_id)
    if owner != user_id:
        raise HTTPException(404, "会话不存在")
    return recommendation_repository.list_runs(
        settings.session_db_path, conversation_id, user_id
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


def _spec_patch_from_plan_changes(
    current: ProcurementSpec, changes: PlanSpecUpdateRequest
) -> SpecTurnPatch:
    payload = changes.changes
    updates: dict = {}
    if payload.max_budget is not None:
        if payload.max_budget <= 0:
            raise HTTPException(400, "最高预算必须大于 0")
        updates["budget"] = BudgetPatch(
            kind="max",
            max=payload.max_budget,
            origin="confirmed",
            source_text="用户通过需求面板修改预算",
        )
    if payload.min_memory_gb is not None:
        existing = [
            item for item in current.hard_constraints if item.key != "memory_gb"
        ]
        if payload.min_memory_gb > 0:
            existing.append(
                AttributeConstraint(
                    key="memory_gb",
                    operator=">=",
                    value=payload.min_memory_gb,
                    priority="high",
                    constraint="hard",
                    origin="confirmed",
                    source_text="用户通过需求面板修改最低内存",
                )
            )
        updates["hard_constraints"] = existing
    if payload.use_cases is not None:
        updates["use_cases"] = [
            UseCaseRequirement(
                name=name,
                priority="primary" if index == 0 else "secondary",
                constraint="soft",
                origin="confirmed",
                source_text="用户通过需求面板修改主要用途",
            )
            for index, name in enumerate(payload.use_cases)
        ]
    if not updates:
        raise HTTPException(400, "没有可更新的采购需求字段")
    return SpecTurnPatch(**updates)


@api_router.get("/plans/{plan_id}", response_model=PlanStateResponse, tags=["plans"])
def get_plan(plan_id: str, user_id: UserId) -> PlanStateResponse:
    settings = get_settings()
    plan = plan_repository.get_plan(settings.session_db_path, plan_id, user_id)
    if plan is None:
        raise HTTPException(404, "采购计划不存在")
    spec = spec_repository.get_latest_spec(
        settings.session_db_path, plan.conversation_id, user_id
    )
    if spec is None:
        raise HTTPException(404, "采购 SPEC 不存在")
    return PlanStateResponse(plan=plan, spec=spec)


@api_router.patch("/plans/{plan_id}", response_model=PlanStateResponse, tags=["plans"])
async def update_plan_requirements(
    plan_id: str,
    request: PlanSpecUpdateRequest,
    user_id: UserId,
) -> PlanStateResponse:
    settings = get_settings()
    plan = plan_repository.get_plan(settings.session_db_path, plan_id, user_id)
    if plan is None:
        raise HTTPException(404, "采购计划不存在")
    if plan.version != request.base_plan_version:
        raise HTTPException(409, "采购计划已更新，请刷新后再修改")
    current = spec_repository.get_latest_spec(
        settings.session_db_path, plan.conversation_id, user_id
    )
    if current is None:
        raise HTTPException(404, "采购 SPEC 不存在")
    if current.version != request.base_spec_version:
        raise HTTPException(409, "采购需求已更新，请刷新后再修改")

    patch = _spec_patch_from_plan_changes(current, request)
    candidate = spec_service.apply_spec_patch(
        current,
        patch,
        conversation_id=plan.conversation_id,
        message="用户通过采购任务面板修改已确认需求",
    )
    saved = spec_repository.save_spec_snapshot(
        settings.session_db_path,
        user_id=user_id,
        snapshot=candidate,
        source_message="用户通过采购任务面板修改已确认需求",
    )
    advance = await plan_engine.advance_plan(
        conversation_id=plan.conversation_id,
        user_id=user_id,
        spec=saved,
        settings=settings,
    )
    if advance.ready_for_recommendation:
        paused = advance.plan.model_copy(deep=True)
        paused.status = "waiting_user"
        for step in paused.steps:
            if step.id == "step_06":
                step.status = "pending"
                step.updated_at = paused.updated_at
        paused.choice = PlanChoice(
            selected_action="await_recommendation",
            allowed_actions=["recommend", "update_spec"],
            reason="需求已更新并完成候选重算，等待用户发送继续推荐以生成新的推荐说明",
        )
        advance.plan = plan_repository.save_plan(
            settings.session_db_path,
            paused,
            expected_version=paused.version,
            event_type="plan_requirements_updated",
        )
    return PlanStateResponse(plan=advance.plan, spec=saved)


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
