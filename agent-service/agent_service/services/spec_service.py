from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from agents import Agent, RunConfig, Runner
from openai import AsyncOpenAI
from pydantic import ValidationError

from agent_service.core.config import Settings
from agent_service.models.category import (
    CategoryAttributeDefinition,
    CategoryDecision,
    CategorySummary,
)
from agent_service.models.spec import (
    AttributeConstraint,
    BrandPreference,
    BrandPreferencePatch,
    BudgetPatch,
    BudgetSpec,
    ProcurementSpec,
    SpecAttribute,
    SpecAttributeDraft,
    SpecFact,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import spec_repository
from agent_service.services import category_service
from agent_service.services.model_factory import build_model

AROUND_MIN_RATIO = Decimal("0.80")
AROUND_MAX_RATIO = Decimal("1.05")
MONEY_QUANTUM = Decimal("0.01")
logger = logging.getLogger(__name__)


class SpecExtractionError(RuntimeError):
    pass


_EXTRACTOR_GUIDE = """
你是电商导购系统的采购 SPEC 提取器。你的任务是把“上一轮 SPEC 快照”和“本轮用户消息”合并成本轮增量补丁。
只输出一个 JSON 对象，不要 Markdown、代码块或解释。

输出结构中的字段语义：
- category：固定输出 null。类目由前一步独立判定，服务端会写入规范化类目 ID。
- quantity：购买数量；只有本轮明确数量时才填写，否则 null。
- budget：只有本轮明确新增或修改价格预算时才填写，否则 null。
  * “100 左右 / 约 100 / 大概 100 / 100 上下 / 接近 100” => {"kind":"around","reference":100,"min":null,"max":null}。
    服务端会按 [80%, 105%] 计算区间；你不要自己计算或填写 min/max。
  * “80 到 100 / 80-100” => kind=range，填写 min 和 max。
  * “100 以内 / 不超过 100 / 最多 100” => kind=max，只填写 max。
  * “至少 100 / 100 以上” => kind=min，只填写 min。
  * 只有“左右”等近似词才用 around；普通数字不要擅自当成 around。
- use_cases：只有本轮新增、删除、修改或重述使用场景时才填写，而且必须给出合并后的完整列表；否则 null。
  name 只能取 development、video_editing、gaming、office、commute、study、rendering、photography。
  priority 区分 primary/secondary；用户明确“必须/一定要满足”的场景才是 hard，否则为 soft。
- brand_preferences：只有本轮提到品牌偏好或明确不限品牌时才填写，给出合并后的完整对象；否则 null。
  * “优先联想/最好联想” => mode=preferred, include=["联想"]。
  * “只要联想/必须联想” => mode=strict, include=["联想"]。
  * “不要联想/排除联想” => mode=excluded, exclude=["联想"]。
  * “不限品牌/没有品牌偏好” => mode=any, include=[], exclude=[]，origin=confirmed。
  * 可同时填写 preferred 的 include 和 exclude。
- attributes：供手机、电脑等类目采集的可选规格。只有本轮提到或修改这些属性时才填写，而且必须给出合并后的完整已选属性列表；否则 null。
  * key 只能来自本轮系统提供的类目属性定义，不能自造。
  * value 必须遵守定义：enum 必须原样使用 options 中的值，number 输出数字，text 输出文本。
  * 用户明确指定“要/选/必须/只要某个值”时 constraint=hard；说“喜欢/最好/优先/尽量”时 constraint=soft。
  * 本轮没有类目或没有召回属性定义时，attributes 必须为 null。
- facts：只有本轮明确提到采购背景、换机原因、痛点、旧设备或便携需求时才填写，否则 null。
  * replacement_reason：换机原因，例如“内存不足”“运行速度慢”。
  * pain_points：当前使用痛点数组，例如 ["多个 Docker 容器导致内存不足"]。
  * old_device_model / old_device_specs：用户主动说出的旧设备信息；历史订单事实由系统写入，模型不得编造。
  * portability：用户明确说每天随身通勤写 daily_commute，偶尔携带写 occasional，基本固定使用写 stationary；用户明确说“不用考虑轻便/不考虑便携”写 not_needed。
  * memory_priority：用户明确说“大内存优先/大内存更重要”写 high；用户明确说“不考虑大内存优先”写 not_needed；没有明确优先级写 null。它只是软偏好，不是最低内存硬约束。
  * evidence 填本轮用户原话片段。
- hard_constraints / soft_preferences：只有本轮提到或修改商品属性要求时才填写对应完整列表，否则 null。
  支持 key：memory_gb、gpu、screen_inches、weight_kg、battery_hours。
  * 明确“必须/不低于/不超过/只要”是 hard；说“最好/优先/尽量”是 soft。
  * 数值属性 operator 用 >=、<= 或 ==，value 是数字。
  * gpu operator 用 contains 或 ==，例如“独立显卡”写 contains、value="独显"；“RTX 5070”写 contains、value="RTX 5070"。
  * priority 用 high/medium/low 表示软偏好权重。

严格规则：
1. 上一轮 SPEC 是基线。本轮没有提到的字段输出 null，由服务端原样保留，尤其是已确认的软偏好。
2. 明确纠正或相对修改以新结果覆盖旧值；删除列表项时输出删除后的完整列表。
3. 只有用户明确说出的内容才是 confirmed；模型自行猜测的建议标为 inferred，绝不能把 inferred 写成 hard。
4. 不编造品牌、预算、场景或属性。用户只说“推荐电脑”且未提供需求时，所有需求字段均为 null。
5. source_text 填用户本轮相关原话片段；source_turn 可省略，服务端会写入当前轮次。
6. 不要把上一轮已有的字段搬进本轮补丁；只有本轮涉及并需要重写完整列表的字段才输出非 null。
""".strip()

EXTRACTOR_INSTRUCTIONS = (
    _EXTRACTOR_GUIDE
    + "\n\n输出必须符合以下 JSON Schema，只允许其中字段：\n"
    + json.dumps(SpecTurnPatch.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
)

CATEGORY_INSTRUCTIONS = """
你是电商导购系统的商品类目判定器。请根据可用类目、上一版 SPEC 的类目和当前用户消息，判定本轮应使用的规范化类目。
只输出一个 JSON 对象：{"category":"规范化类目 ID 或 null","explicit":true/false}。

规则：
1. category 只能使用可用类目列表中的 id；用户用中文或别名表达时映射到对应 id。
2. 本轮没有提到新的商品品类时，沿用上一版 SPEC 的 category，explicit=false。
3. 本轮明确切换到另一个受支持品类时，返回新的 id，explicit=true。
4. 本轮明确提到当前类目列表不支持的品类（例如空调）时，category=null，explicit=true。
5. 没有上一版类目，本轮也未明确品类时，category=null，explicit=false。
6. 不根据预算、用途或品牌猜测品类；例如只说“预算 5000 左右”不能判断是手机还是电脑。
""".strip()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _round_money(value: float | Decimal) -> float:
    return float(Decimal(str(value)).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP))


def _source_text(value: str, message: str) -> str:
    normalized = " ".join(value.split())
    return (normalized or " ".join(message.split()))[:500]


def normalize_budget(patch: BudgetPatch, *, turn: int, message: str) -> BudgetSpec:
    source_turn = turn
    source_text = _source_text(patch.source_text, message)
    constraint = "hard" if patch.origin == "confirmed" else "soft"
    if patch.kind == "around":
        if patch.reference is None or patch.reference <= 0:
            raise SpecExtractionError("“左右”预算缺少有效的目标价")
        reference = Decimal(str(patch.reference))
        lower = _round_money(reference * AROUND_MIN_RATIO)
        upper = _round_money(reference * AROUND_MAX_RATIO)
        return BudgetSpec(
            kind="around",
            reference=_round_money(reference),
            min=lower,
            max=upper,
            constraint=constraint,
            origin=patch.origin,
            source_turn=source_turn,
            source_text=source_text,
        )
    if patch.kind == "range":
        if patch.min is None or patch.max is None or patch.min > patch.max:
            raise SpecExtractionError("明确价格区间需要有效的 min 和 max")
        return BudgetSpec(
            kind="range",
            min=_round_money(patch.min),
            max=_round_money(patch.max),
            constraint=constraint,
            origin=patch.origin,
            source_turn=source_turn,
            source_text=source_text,
        )
    if patch.kind == "max":
        if patch.max is None:
            raise SpecExtractionError("预算上限缺少 max")
        return BudgetSpec(
            kind="max",
            max=_round_money(patch.max),
            constraint=constraint,
            origin=patch.origin,
            source_turn=source_turn,
            source_text=source_text,
        )
    if patch.kind == "min":
        if patch.min is None:
            raise SpecExtractionError("预算下限缺少 min")
        return BudgetSpec(
            kind="min",
            min=_round_money(patch.min),
            constraint=constraint,
            origin=patch.origin,
            source_turn=source_turn,
            source_text=source_text,
        )
    raise SpecExtractionError("不支持的预算类型")


def _normalize_use_cases(
    values: list[UseCaseRequirement], *, turn: int, message: str
) -> list[UseCaseRequirement]:
    normalized: list[UseCaseRequirement] = []
    for item in values:
        origin = item.origin
        constraint = item.constraint if origin == "confirmed" else "soft"
        normalized.append(
            UseCaseRequirement(
                name=item.name,
                priority=item.priority,
                constraint=constraint,
                origin=origin,
                source_turn=item.source_turn or turn,
                source_text=_source_text(item.source_text, message),
            )
        )
    return normalized


def _normalize_brand(
    patch: BrandPreferencePatch, *, turn: int, message: str
) -> BrandPreference:
    mode = patch.mode
    include = list(patch.include)
    exclude = list(patch.exclude)
    if patch.origin == "inferred":
        if mode == "strict":
            mode = "preferred"
        elif mode == "excluded":
            mode = "any"
            exclude = []
        if mode == "preferred" and not include:
            mode = "any"
    return BrandPreference(
        include=include,
        exclude=exclude,
        mode=mode,
        origin=patch.origin,
        source_turn=turn,
        source_text=_source_text(patch.source_text, message),
    )


def _constraint_copy(
    item: AttributeConstraint,
    *,
    strength: str,
    turn: int,
    message: str,
) -> AttributeConstraint:
    return AttributeConstraint.model_validate(
        {
            **item.model_dump(),
            "constraint": strength,
            "source_turn": item.source_turn or turn,
            "source_text": _source_text(item.source_text, message),
        }
    )


def _missing_keys(
    category: str | None,
    budget: BudgetSpec,
    use_cases: list[UseCaseRequirement],
    brand: BrandPreference,
) -> list[str]:
    missing: list[str] = []
    if not category:
        missing.append("category")
    if budget.kind == "unspecified" or budget.origin == "missing":
        missing.append("budget")
    if not use_cases:
        missing.append("use_cases")
    if brand.origin == "missing":
        missing.append("brand_preferences")
    return missing


def _normalize_attribute_drafts(
    values: list[SpecAttributeDraft],
    definitions: list[CategoryAttributeDefinition],
) -> list[SpecAttributeDraft]:
    by_key = {definition.key: definition for definition in definitions}
    normalized: list[SpecAttributeDraft] = []
    seen: set[str] = set()
    for item in values:
        key = item.key.strip().lower()
        if key in seen:
            raise ValueError(f"类目属性 {key} 重复")
        seen.add(key)
        definition = by_key.get(key)
        if definition is None:
            raise ValueError(f"当前类目不支持属性 {key}")

        value: str | float = item.value
        if definition.value_type == "enum":
            if not isinstance(value, str):
                raise ValueError(f"{definition.label} 必须从选项中选择")
            cleaned = " ".join(value.split())
            options = {option.casefold(): option for option in definition.options}
            canonical = options.get(cleaned.casefold())
            if canonical is None:
                raise ValueError(
                    f"{definition.label} 的取值 {cleaned!r} 不在允许选项 "
                    + "、".join(definition.options)
                )
            value = canonical
        elif definition.value_type == "number":
            if isinstance(value, bool):
                raise ValueError(f"{definition.label} 必须是数字")
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{definition.label} 必须是数字") from exc
        else:
            cleaned = str(value).strip()
            if not cleaned:
                raise ValueError(f"{definition.label} 不能为空")
            value = cleaned[:100]

        constraint = item.constraint if item.origin == "confirmed" else "soft"
        normalized.append(
            SpecAttributeDraft(
                key=key,
                value=value,
                constraint=constraint,
                origin=item.origin,
                source_text=item.source_text,
            )
        )
    return normalized


def _validate_patch_attributes(
    patch: SpecTurnPatch,
    category: str | None,
    definitions: list[CategoryAttributeDefinition],
) -> SpecTurnPatch:
    normalized = None
    if patch.attributes is not None:
        if not category or not definitions:
            raise ValueError("当前没有可用的类目属性定义，attributes 必须为 null")
        normalized = _normalize_attribute_drafts(patch.attributes, definitions)
    return patch.model_copy(update={"category": category, "attributes": normalized})


def _build_spec_attributes(
    current: list[SpecAttribute],
    drafts: list[SpecAttributeDraft] | None,
    definitions: list[CategoryAttributeDefinition],
    *,
    turn: int,
    message: str,
) -> list[SpecAttribute]:
    if not definitions:
        if drafts is not None:
            raise SpecExtractionError("当前类目没有可用的属性定义，无法保存属性值")
        return list(current)

    current_by_key = {item.key: item for item in current if item.value is not None}
    draft_by_key = {item.key: item for item in drafts} if drafts is not None else None
    result: list[SpecAttribute] = []
    for definition in definitions:
        common = {
            "key": definition.key,
            "label": definition.label,
            "value_type": definition.value_type,
            "options": list(definition.options),
            "required": definition.required,
            "unit": definition.unit,
        }
        if draft_by_key is not None:
            selected = draft_by_key.get(definition.key)
            if selected is None:
                result.append(SpecAttribute(**common))
            else:
                result.append(
                    SpecAttribute(
                        **common,
                        value=selected.value,
                        constraint=selected.constraint,
                        origin=selected.origin,
                        source_turn=turn,
                        source_text=_source_text(selected.source_text, message),
                    )
                )
            continue

        existing = current_by_key.get(definition.key)
        if existing is None:
            result.append(SpecAttribute(**common))
        else:
            result.append(
                SpecAttribute(
                    **common,
                    value=existing.value,
                    constraint=existing.constraint,
                    origin=existing.origin,
                    source_turn=existing.source_turn,
                    source_text=existing.source_text,
                )
            )
    return result


def apply_spec_patch(
    previous: ProcurementSpec | None,
    patch: SpecTurnPatch,
    *,
    conversation_id: str,
    message: str,
    category_attributes: list[CategoryAttributeDefinition] | None = None,
) -> ProcurementSpec:
    base_turn = previous.turn if previous else 0
    turn = base_turn + 1
    spec_id = previous.spec_id if previous else f"spec_{uuid.uuid4().hex}"
    previous_category = previous.category if previous else None
    category = patch.category if patch.category is not None else previous_category
    category_changed = previous is not None and category != previous_category
    quantity = patch.quantity if patch.quantity is not None else (previous.quantity if previous else None)

    if patch.budget is not None:
        budget = normalize_budget(patch.budget, turn=turn, message=message)
    elif previous:
        budget = previous.budget
    else:
        budget = BudgetSpec()

    if patch.use_cases is not None:
        use_cases = _normalize_use_cases(patch.use_cases, turn=turn, message=message)
    elif previous and not category_changed:
        use_cases = list(previous.use_cases)
    else:
        use_cases = []

    if patch.brand_preferences is not None:
        brand = _normalize_brand(patch.brand_preferences, turn=turn, message=message)
    elif previous:
        brand = previous.brand_preferences
    else:
        brand = BrandPreference()

    base_hard = [] if category_changed or previous is None else list(previous.hard_constraints)
    base_soft = [] if category_changed or previous is None else list(previous.soft_preferences)
    current_attributes = (
        [] if category_changed or previous is None else list(previous.attributes)
    )
    definitions = list(category_attributes or [])
    normalized_drafts = (
        _normalize_attribute_drafts(patch.attributes, definitions)
        if patch.attributes is not None
        else None
    )
    attributes = _build_spec_attributes(
        current_attributes,
        normalized_drafts,
        definitions,
        turn=turn,
        message=message,
    )

    if patch.hard_constraints is not None:
        hard_constraints: list[AttributeConstraint] = []
        soft_constraints: list[AttributeConstraint] = list(base_soft)
        for item in patch.hard_constraints:
            if item.origin == "confirmed":
                hard_constraints.append(
                    _constraint_copy(item, strength="hard", turn=turn, message=message)
                )
            else:
                soft_constraints.append(
                    _constraint_copy(item, strength="soft", turn=turn, message=message)
                )
    else:
        hard_constraints = list(base_hard)
        soft_constraints = list(base_soft)

    if patch.soft_preferences is not None:
        soft_constraints = [
            _constraint_copy(item, strength="soft", turn=turn, message=message)
            for item in patch.soft_preferences
        ]

    updated_at = _utc_now()
    facts = dict(previous.facts) if previous and not category_changed else {}
    if patch.use_cases is not None:
        if use_cases:
            facts["purchase_purpose"] = SpecFact(
                value=[item.name for item in use_cases],
                status="confirmed",
                source="user_current",
                evidence="、".join(item.source_text for item in use_cases if item.source_text)[:500]
                or message[:500],
                updated_at=updated_at,
            )
        else:
            facts.pop("purchase_purpose", None)
    if patch.facts is not None:
        evidence = _source_text(patch.facts.evidence, message)
        for field_name in (
            "replacement_reason",
            "pain_points",
            "old_device_model",
            "old_device_specs",
            "portability",
            "memory_priority",
        ):
            value = getattr(patch.facts, field_name)
            if value is not None:
                facts[field_name] = SpecFact(
                    value=value,
                    status="confirmed",
                    source="user_current",
                    evidence=evidence,
                    updated_at=updated_at,
                )

    return ProcurementSpec(
        spec_id=spec_id,
        conversation_id=conversation_id,
        version=(previous.version + 1) if previous else 1,
        turn=turn,
        category=category,
        quantity=quantity,
        budget=budget,
        use_cases=use_cases,
        brand_preferences=brand,
        attributes=attributes,
        facts=facts,
        gaps=[],
        conflicts=list(previous.conflicts) if previous and not category_changed else [],
        hard_constraints=hard_constraints,
        soft_preferences=soft_constraints,
        missing=_missing_keys(category, budget, use_cases, brand),
        updated_at=updated_at,
    )


def _parse_json_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        raise TypeError("模型提取结果不是 JSON 文本")
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("模型提取结果中没有 JSON 对象") from None
        data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise TypeError("模型提取结果必须是 JSON 对象")
    return data


def _parse_patch(raw: Any) -> SpecTurnPatch:
    if isinstance(raw, SpecTurnPatch):
        return raw
    return SpecTurnPatch.model_validate(_parse_json_object(raw))


async def determine_category(
    previous: ProcurementSpec | None,
    message: str,
    categories: list[CategorySummary],
    settings: Settings,
) -> CategoryDecision:
    if not settings.openai_api_key:
        raise SpecExtractionError("未配置模型 API Key，无法判定商品类目")
    if not categories:
        return CategoryDecision(category=previous.category if previous else None)

    allowed = {item.id: item for item in categories}
    prompt = (
        "可用类目：\n"
        + json.dumps(
            [item.model_dump(mode="json") for item in categories],
            ensure_ascii=False,
        )
        + "\n\n上一版 SPEC 类目："
        + (previous.category if previous and previous.category else "null")
        + "\n\n本轮用户消息：\n"
        + message
    )
    feedback = ""
    last_error: Exception | None = None
    async with AsyncOpenAI(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
    ) as client:
        agent = Agent(
            name="Category Classifier",
            instructions=CATEGORY_INSTRUCTIONS,
            model=build_model(settings, client),
        )
        for _ in range(2):
            try:
                result = await Runner.run(
                    agent,
                    prompt + feedback,
                    max_turns=1,
                    run_config=RunConfig(
                        tracing_disabled=not settings.runtime.tracing_enabled
                    ),
                )
                decision = CategoryDecision.model_validate(
                    _parse_json_object(result.final_output)
                )
                if decision.category is not None:
                    normalized = decision.category.strip().lower()
                    if normalized not in allowed:
                        raise ValueError(f"类目 {decision.category!r} 不在可用列表中")
                    decision = decision.model_copy(update={"category": normalized})
                elif not decision.explicit and previous and previous.category:
                    decision = decision.model_copy(update={"category": previous.category})
                return decision
            except (ValidationError, ValueError, TypeError) as exc:
                last_error = exc
                feedback = (
                    "\n\n上一次输出未通过校验，请只修正 JSON 后重新输出。错误："
                    + str(exc)[:500]
                )
    raise SpecExtractionError("商品类目无法判定，本轮未继续推荐") from last_error


async def extract_spec_patch(
    previous: ProcurementSpec | None,
    message: str,
    settings: Settings,
    *,
    category: str | None = None,
    category_attributes: list[CategoryAttributeDefinition] | None = None,
) -> SpecTurnPatch:
    if not settings.openai_api_key:
        raise SpecExtractionError("未配置模型 API Key，无法提取采购 SPEC")

    definitions = list(category_attributes or [])
    if category:
        category_context = (
            f"本轮已判定类目：{category}\n"
            "从商城召回的类目属性定义（attributes 只能使用这些 key 和取值）：\n"
            + json.dumps(
                [item.model_dump(mode="json") for item in definitions],
                ensure_ascii=False,
            )
        )
    else:
        category_context = "本轮没有匹配到受支持类目，也没有类目属性定义；attributes 必须为 null。"

    previous_json = previous.model_dump_json() if previous else "null"
    prompt = (
        f"上一轮 SPEC 快照：\n{previous_json}\n\n"
        f"{category_context}\n\n"
        f"本轮用户消息：\n{message}"
    )
    feedback = ""
    last_error: Exception | None = None
    async with AsyncOpenAI(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
    ) as client:
        agent = Agent(
            name="Procurement SPEC Extractor",
            instructions=EXTRACTOR_INSTRUCTIONS,
            model=build_model(settings, client),
        )
        for _ in range(2):
            try:
                result = await Runner.run(
                    agent,
                    prompt + feedback,
                    max_turns=1,
                    run_config=RunConfig(
                        tracing_disabled=not settings.runtime.tracing_enabled
                    ),
                )
                patch = _parse_patch(result.final_output)
                return _validate_patch_attributes(patch, category, definitions)
            except (ValidationError, ValueError, TypeError) as exc:
                last_error = exc
                feedback = (
                    "\n\n上一次输出未通过校验，请只修正 JSON 后重新输出完整补丁。错误："
                    + str(exc)[:500]
                )
    raise SpecExtractionError("采购需求无法结构化，本轮未继续推荐") from last_error


async def update_specification(
    *,
    conversation_id: str,
    user_id: str,
    message: str,
    settings: Settings,
) -> ProcurementSpec:
    previous = spec_repository.get_latest_spec(
        settings.session_db_path,
        conversation_id,
        user_id,
    )

    categories: list[CategorySummary] = []
    try:
        categories = await category_service.list_categories(settings)
    except Exception:
        logger.warning("Could not load mall categories", exc_info=True)

    decision = await determine_category(previous, message, categories, settings)
    category = decision.category
    definitions: list[CategoryAttributeDefinition] = []
    if category:
        try:
            recalled = await category_service.get_category_attributes(category, settings)
            definitions = recalled.definitions
        except Exception:
            logger.warning("Could not recall attributes for category %s", category, exc_info=True)

    patch = await extract_spec_patch(
        previous,
        message,
        settings,
        category=category,
        category_attributes=definitions,
    )
    candidate = apply_spec_patch(
        previous,
        patch,
        conversation_id=conversation_id,
        message=message,
        category_attributes=definitions,
    )
    return spec_repository.save_spec_snapshot(
        settings.session_db_path,
        user_id=user_id,
        snapshot=candidate,
        source_message=message,
    )
