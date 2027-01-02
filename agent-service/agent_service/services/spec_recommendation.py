from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from agents import Agent, ModelSettings, RunConfig, RunContextWrapper, Runner, function_tool
from agents.models.interface import Model
from openai import AsyncOpenAI

from agent_service.core.config import Settings
from agent_service.models.plan import (
    PlanCandidate,
    PurchasePlan,
    RecommendationItem,
    RecommendationTrace,
)
from agent_service.models.spec import ProcurementSpec
from agent_service.repositories import recommendation_repository
from agent_service.services.model_factory import build_model
from agent_service.services.spec_evaluator import passes_hard_constraints


class SearchGenerationError(RuntimeError):
    pass


SEARCH_TOOL_DESCRIPTION = """按业务条件搜索模拟商城商品，返回完整商品事实。
这是普通商品搜索接口，不理解采购 SPEC，也不负责软偏好排序。
参数：
- max_price：最高价格，单位人民币元，整数；只在用户确认了预算上限硬约束时填写。
- min_memory_gb：最低内存，单位 GB，整数；只在用户明确要求“至少/必须多少 GB 内存”时填写。
- max_weight_kg：最大重量，单位 kg，浮点数；只在用户明确要求重量上限硬约束时填写。
- keyword：关键词，字符串；只用于用户明确要求的硬性文本特征，不得根据模糊偏好臆造。
- tags：商品标签字符串数组，多个标签需全部匹配；只在用户明确要求必须具备的标签时填写。
""".strip()

SEARCH_ARGUMENT_INSTRUCTIONS = """
你是商品搜索参数生成器。你只能调用提供的 search_products 工具一次，不要直接回答用户，也不要推荐商品。

根据当前完整采购 SPEC 和工具定义生成结构化搜索参数，严格遵守：
1. 只把已确认的硬约束映射为搜索参数：
   - 预算上限硬约束 -> max_price。
   - 最低内存硬约束（>=）-> min_memory_gb。
   - 最大重量硬约束（<=）-> max_weight_kg。
   - 明确要求必须具备的关键词或标签 -> keyword / tags。
2. 软偏好绝对不能升级为硬约束：
   - “轻便优先/经常出差/最好轻一点”不得填写 max_weight_kg。
   - “大内存优先/最好 32GB”不得填写 min_memory_gb。
   - 用途、场景、品牌偏好、性价比等无法直接映射的内容不要凭空编造参数，留给后续排序。
3. 不创造工具定义之外的参数名或参数值。
4. 搜索参数中没有体现的 SPEC 内容必须保留给后续 LLM 筛选与排序。
5. 只调用工具，不要输出解释。
""".strip()

RECOMMENDATION_INSTRUCTIONS = """
你是 SPEC 驱动的导购推荐分析器。你会收到当前完整采购 SPEC 和业务搜索接口返回的候选商品。

必须遵守 Evidence-based 原则：
1. 只能推荐候选列表中的商品，不得虚构商品、SKU、价格、配置、库存、优惠或标签。
2. 不得推荐违反硬约束的商品；无法确认满足硬约束的商品不能当作完全合格商品推荐。
3. 搜索参数没有覆盖的硬约束、软偏好、使用场景、痛点、便携或大内存等需求，都要结合真实商品属性综合筛选和排序。
4. 每条推荐理由必须引用 SPEC 中用户需求和商品真实属性作为依据，并明确主要取舍。
5. 如果用户软偏好发生变化（例如轻便优先→大内存优先），即使候选集合相同，也必须按新偏好重新排序。
6. 不得擅自放宽任何硬约束。
7. 输出使用简体中文，结构清晰，推荐数量遵循 SPEC；未指定时给出 1 个首选和 2～3 个备选。

建议输出格式（必须包含每个被推荐商品的 SKU 或准确商品名）：
**最终推荐**
1. **[SKU]** 商品名：推荐理由。主要取舍：...
2. **[SKU]** 商品名：...
""".strip()


@dataclass
class SearchToolContext:
    settings: Settings
    spec: ProcurementSpec
    generated_arguments: dict[str, Any] | None = None
    validated_arguments: dict[str, Any] = field(default_factory=dict)
    business_params: dict[str, Any] = field(default_factory=dict)
    validation_notes: list[str] = field(default_factory=list)
    raw_products: list[dict[str, Any]] = field(default_factory=list)
    search_error: str | None = None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _mandatory_hard_arguments(spec: ProcurementSpec) -> tuple[dict[str, Any], list[str]]:
    arguments: dict[str, Any] = {}
    notes: list[str] = []
    if (
        spec.budget.kind != "unspecified"
        and spec.budget.origin == "confirmed"
        and spec.budget.constraint == "hard"
        and spec.budget.max is not None
    ):
        arguments["max_price"] = math.floor(spec.budget.max)
    memory_min: int | None = None
    weight_max: float | None = None
    for item in spec.hard_constraints:
        if item.origin != "confirmed" or item.constraint != "hard":
            continue
        if item.key == "memory_gb" and item.operator == ">=":
            value = math.ceil(float(item.value))
            memory_min = value if memory_min is None else max(memory_min, value)
        if item.key == "weight_kg" and item.operator == "<=":
            value = round(float(item.value), 3)
            weight_max = value if weight_max is None else min(weight_max, value)
    if memory_min is not None:
        arguments["min_memory_gb"] = memory_min
    if weight_max is not None:
        arguments["max_weight_kg"] = weight_max
    facts = spec.facts
    required_keyword = facts.get("required_keyword")
    if (
        required_keyword is not None
        and required_keyword.status == "confirmed"
        and isinstance(required_keyword.value, str)
        and required_keyword.value.strip()
    ):
        arguments["keyword"] = required_keyword.value.strip()
    required_tags = facts.get("required_tags")
    if (
        required_tags is not None
        and required_tags.status == "confirmed"
        and isinstance(required_tags.value, list)
    ):
        tags = [str(tag).strip() for tag in required_tags.value if str(tag).strip()]
        if tags:
            arguments["tags"] = tags
    return arguments, notes


@dataclass(frozen=True)
class ValidatedSearchArguments:
    arguments: dict[str, Any]
    notes: list[str]


def validate_generated_search_arguments(
    generated: dict[str, Any], spec: ProcurementSpec
) -> ValidatedSearchArguments:
    mandatory, notes = _mandatory_hard_arguments(spec)
    validated: dict[str, Any] = dict(mandatory)
    for key in ("max_price", "min_memory_gb", "max_weight_kg"):
        if key not in mandatory and generated.get(key) is not None:
            notes.append(f"已移除 {key}：SPEC 中没有对应的已确认硬约束，软偏好不得升级为硬约束")
        elif key in mandatory and generated.get(key) != mandatory[key]:
            notes.append(
                f"已将 {key} 从模型生成的 {generated.get(key)!r} 纠正为 SPEC 硬约束值 {mandatory[key]!r}"
            )

    generated_keyword = str(generated.get("keyword") or "").strip()
    allowed_keyword = str(mandatory.get("keyword") or "").strip()
    if generated_keyword and generated_keyword != allowed_keyword:
        notes.append("已移除模型生成的 keyword：SPEC 中没有对应的已确认关键词硬约束")
    if allowed_keyword:
        validated["keyword"] = allowed_keyword

    raw_tags = generated.get("tags")
    allowed_tags = {tag.lower(): tag for tag in mandatory.get("tags", [])}
    if raw_tags:
        generated_tags = [str(tag).strip() for tag in raw_tags if str(tag).strip()]
        kept = [tag for tag in generated_tags if tag.lower() in allowed_tags]
        if len(kept) != len(generated_tags):
            notes.append("已移除模型生成的未确认 tags：软偏好或猜测标签不得作为过滤条件")
        if kept:
            validated["tags"] = list(dict.fromkeys(allowed_tags[tag.lower()] for tag in kept))
    if allowed_tags and "tags" not in validated:
        validated["tags"] = list(dict.fromkeys(allowed_tags.values()))
    return ValidatedSearchArguments(arguments=validated, notes=notes)


@function_tool(
    name_override="search_products",
    description_override=SEARCH_TOOL_DESCRIPTION,
)
async def spec_search_products_tool(
    ctx: RunContextWrapper[SearchToolContext],
    max_price: int | None = None,
    min_memory_gb: int | None = None,
    max_weight_kg: float | None = None,
    keyword: str = "",
    tags: list[str] | None = None,
) -> str:
    state = ctx.context
    raw_arguments = getattr(ctx, "tool_arguments", "")
    if isinstance(raw_arguments, str) and raw_arguments.strip():
        try:
            parsed = json.loads(raw_arguments)
            generated = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            generated = {}
    else:
        generated = {}
        if max_price is not None:
            generated["max_price"] = max_price
        if min_memory_gb is not None:
            generated["min_memory_gb"] = min_memory_gb
        if max_weight_kg is not None:
            generated["max_weight_kg"] = max_weight_kg
        if keyword.strip():
            generated["keyword"] = keyword.strip()
        if tags:
            generated["tags"] = tags

    validation = validate_generated_search_arguments(generated, state.spec)
    business_params: dict[str, Any] = {}
    if state.spec.category:
        business_params["category"] = state.spec.category
    business_params.update(validation.arguments)
    state.generated_arguments = generated
    state.validated_arguments = validation.arguments
    state.validation_notes = validation.notes
    state.business_params = business_params

    try:
        async with httpx.AsyncClient(
            base_url=state.settings.mall.base_url,
            timeout=state.settings.mall.timeout_seconds,
        ) as client:
            response = await client.get("/api/v1/products", params=business_params)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        state.search_error = f"商品搜索接口暂时不可用：{type(exc).__name__}"
        raise ValueError(state.search_error) from exc
    if not isinstance(payload, list):
        state.search_error = "商品搜索接口返回格式不正确"
        raise TypeError(state.search_error)
    state.raw_products = payload
    return json.dumps(payload, ensure_ascii=False)


async def generate_search_arguments(
    spec: ProcurementSpec,
    settings: Settings,
    *,
    client: AsyncOpenAI | None = None,
    model: Model | None = None,
) -> SearchToolContext:
    if model is None and not settings.openai_api_key:
        raise SearchGenerationError("未配置模型 API Key，无法生成商品搜索参数")
    state = SearchToolContext(settings=settings, spec=spec)
    prompt = (
        "当前完整采购 SPEC：\n"
        + json.dumps(spec.model_dump(mode="json"), ensure_ascii=False, indent=2)
        + "\n\n请根据工具定义和转换规则调用 search_products 生成搜索参数。"
    )
    owns_client = client is None and model is None
    openai_client = (
        client
        if client is not None
        else (
            AsyncOpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
            )
            if model is None
            else None
        )
    )
    try:
        agent = Agent(
            name="Search Parameter Agent",
            instructions=SEARCH_ARGUMENT_INSTRUCTIONS,
            model=model or build_model(settings, openai_client),
            tools=[spec_search_products_tool],
            tool_use_behavior="stop_on_first_tool",
            model_settings=ModelSettings(tool_choice="required"),
        )
        await Runner.run(
            agent,
            prompt,
            context=state,
            max_turns=2,
            run_config=RunConfig(tracing_disabled=not settings.runtime.tracing_enabled),
        )
    finally:
        if owns_client and openai_client is not None:
            await openai_client.close()
    if state.search_error:
        raise SearchGenerationError(state.search_error)
    if state.generated_arguments is None:
        raise SearchGenerationError("模型未通过 Tool Calling 生成商品搜索参数")
    return state


def _candidate_from_product(product: dict[str, Any]) -> PlanCandidate:
    return PlanCandidate.model_validate(product)


async def create_recommendation_trace(
    *,
    plan: PurchasePlan,
    spec: ProcurementSpec,
    settings: Settings,
    client: AsyncOpenAI | None = None,
    model: Model | None = None,
) -> tuple[RecommendationTrace, list[PlanCandidate]]:
    state = await generate_search_arguments(spec, settings, client=client, model=model)
    raw_candidates = [_candidate_from_product(item) for item in state.raw_products]
    eligible_candidates = [
        candidate
        for candidate in raw_candidates
        if passes_hard_constraints(candidate.model_dump(mode="json"), spec)
    ]
    now = _utc_now()
    trace = RecommendationTrace(
        run_id=f"rec_{uuid.uuid4().hex[:24]}",
        plan_id=plan.plan_id,
        conversation_id=plan.conversation_id,
        user_id=plan.user_id,
        spec_version=spec.version,
        status="candidates_ready",
        generated_arguments=state.generated_arguments or {},
        validated_arguments=state.validated_arguments,
        business_params=state.business_params,
        validation_notes=state.validation_notes,
        raw_candidates=raw_candidates,
        eligible_candidates=eligible_candidates,
        created_at=now,
        updated_at=now,
    )
    trace = recommendation_repository.save_run(settings.session_db_path, trace)
    return trace, eligible_candidates


def _find_position(output: str, candidate: PlanCandidate) -> int:
    lowered = output.lower()
    positions = [
        position
        for needle in (candidate.sku.lower(), candidate.name.lower())
        if (position := lowered.find(needle)) >= 0
    ]
    return min(positions) if positions else -1


def _reason_and_tradeoffs(output: str, position: int) -> tuple[str, str]:
    line_start = output.rfind("\n", 0, position) + 1
    line_end = output.find("\n", position)
    line = output[line_start : len(output) if line_end < 0 else line_end].strip()
    line = re.sub(r"^\s*(?:[-*]|\d+[.、)])\s*", "", line).strip()
    line = line.replace("**", "").replace("`", "")
    if "取舍" in line:
        reason, tradeoff = re.split(r"[。；;]?\s*主要取舍[:：]?", line, maxsplit=1)
        return reason.strip(" ：:。"), tradeoff.strip(" ：:。")
    if "：" in line:
        return line.split("：", 1)[1].strip(), ""
    return line, ""


def parse_final_recommendations(
    output: str,
    trace: RecommendationTrace,
    spec: ProcurementSpec,
) -> tuple[list[RecommendationItem], list[str]]:
    notes: list[str] = []
    eligible_by_sku = {item.sku: item for item in trace.eligible_candidates}
    mentioned: list[tuple[int, PlanCandidate]] = []
    for candidate in trace.eligible_candidates:
        position = _find_position(output, candidate)
        if position >= 0:
            mentioned.append((position, candidate))
    mentioned.sort(key=lambda item: item[0])

    items: list[RecommendationItem] = []
    for _, candidate in mentioned:
        if candidate.sku not in eligible_by_sku:
            continue
        if not passes_hard_constraints(candidate.model_dump(mode="json"), spec):
            notes.append(f"已剔除 {candidate.sku}：不满足硬约束")
            continue
        position = _find_position(output, candidate)
        reason, tradeoffs = _reason_and_tradeoffs(output, position)
        items.append(
            RecommendationItem(
                rank=len(items) + 1,
                sku=candidate.sku,
                name=candidate.name,
                reason=reason,
                tradeoffs=tradeoffs,
            )
        )
        if len(items) >= 3:
            break

    for raw in trace.raw_candidates:
        if raw.sku in eligible_by_sku:
            continue
        if _find_position(output, raw) >= 0:
            notes.append(f"模型提及了不合格候选 {raw.sku}，已从最终推荐中剔除")

    if not items and trace.eligible_candidates:
        fallback = trace.eligible_candidates[0]
        notes.append("模型回复未包含可识别的候选 SKU/名称，按候选顺序保留首位并等待后续复核")
        items.append(
            RecommendationItem(
                rank=1,
                sku=fallback.sku,
                name=fallback.name,
                reason=output[:500],
                tradeoffs="",
            )
        )
    return items, notes


def finalize_recommendation(
    *,
    trace: RecommendationTrace,
    spec: ProcurementSpec,
    output: str,
    settings: Settings,
) -> RecommendationTrace:
    items, validation_notes = parse_final_recommendations(output, trace, spec)
    completed = trace.model_copy(
        update={
            "status": "completed",
            "final_recommendations": items,
            "recommendation_text": output[:4000],
            "validation_notes": [*trace.validation_notes, *validation_notes],
        }
    )
    return recommendation_repository.save_run(settings.session_db_path, completed)
