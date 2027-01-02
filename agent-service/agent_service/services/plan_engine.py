from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from agent_service.core.config import Settings
from agent_service.models.plan import (
    PlanCandidate,
    PlanCheckpoint,
    PlanChoice,
    PlanContextRef,
    PlanContextSnapshot,
    PlanCorrection,
    PlanRecommendation,
    PlanStep,
    PlanSuccessCriterion,
    PurchasePlan,
)
from agent_service.models.spec import ProcurementSpec, SpecGap
from agent_service.repositories import plan_repository, recommendation_repository
from agent_service.services import context_collectors, spec_recommendation
from agent_service.services.spec_evaluator import budget_query_bounds, filter_and_rank_products

QUESTION_LIMIT = 3


@dataclass
class PlanAdvanceResult:
    plan: PurchasePlan
    spec: ProcurementSpec
    direct_reply: str | None = None
    candidates: list[PlanCandidate] = field(default_factory=list)
    ready_for_recommendation: bool = False


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _future(seconds: int) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")


def _is_fresh(expires_at: str) -> bool:
    try:
        parsed = datetime.fromisoformat(expires_at)
    except ValueError:
        return False
    return parsed > datetime.now(UTC)


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20]


def _category_label(category: str | None) -> str:
    return {"laptop": "笔记本电脑", "phone": "手机"}.get(category or "", "商品")


def _budget_text(spec: ProcurementSpec) -> str:
    budget = spec.budget
    if budget.kind == "around" and budget.reference is not None:
        return f"预算约 {budget.reference:g} 元（{budget.min:g}～{budget.max:g} 元）"
    if budget.kind == "range" and budget.min is not None and budget.max is not None:
        return f"预算 {budget.min:g}～{budget.max:g} 元"
    if budget.kind == "max" and budget.max is not None:
        return f"预算不超过 {budget.max:g} 元"
    if budget.kind == "min" and budget.min is not None:
        return f"预算不低于 {budget.min:g} 元"
    return "预算待确认"


def _goal_text(spec: ProcurementSpec) -> str:
    target = _category_label(spec.category)
    if spec.category is None:
        return "明确商品品类和核心采购需求"
    return f"为用户推荐{_budget_text(spec)}的{target}"


def _default_steps() -> list[PlanStep]:
    return [
        PlanStep(id="step_01", action="query_order_history"),
        PlanStep(id="step_02", action="query_browsing_and_cart"),
        PlanStep(
            id="step_03",
            action="review_purchase_spec",
            depends_on=["step_01", "step_02"],
        ),
        PlanStep(
            id="step_04",
            action="clarify_requirements",
            depends_on=["step_03"],
        ),
        PlanStep(
            id="step_05",
            action="search_products",
            depends_on=["step_04"],
        ),
        PlanStep(
            id="step_06",
            action="recommend_products",
            depends_on=["step_05"],
        ),
    ]


def _new_plan(
    conversation_id: str,
    user_id: str,
    spec: ProcurementSpec,
) -> PurchasePlan:
    return PurchasePlan(
        plan_id=f"purchase_plan_{uuid.uuid4().hex[:20]}",
        conversation_id=conversation_id,
        user_id=user_id,
        status="running",
        goal=_goal_text(spec),
        category=spec.category,
        spec_version=spec.version,
        steps=_default_steps(),
        current_step="step_01",
        created_at=_utc_now(),
        updated_at=_utc_now(),
    )


def _save(settings: Settings, plan: PurchasePlan, event_type: str = "plan_updated") -> PurchasePlan:
    return plan_repository.save_plan(
        settings.session_db_path,
        plan,
        expected_version=plan.version,
        event_type=event_type,
    )


def _set_step(
    plan: PurchasePlan,
    step_id: str,
    status: str,
    *,
    fingerprint: str | None = None,
    output_ref: str | None = None,
    error: str | None = None,
    increment_attempt: bool = False,
) -> None:
    for step in plan.steps:
        if step.id != step_id:
            continue
        step.status = status  # type: ignore[assignment]
        step.updated_at = _utc_now()
        if fingerprint is not None:
            step.input_fingerprint = fingerprint
        if output_ref is not None:
            step.output_ref = output_ref
        step.error = error
        if increment_attempt:
            step.attempts += 1
        return


def _upsert_correction(plan: PurchasePlan, code: str, trigger: str, action: str) -> None:
    for item in plan.corrections:
        if item.code == code and not item.resolved:
            return
    plan.corrections.append(
        PlanCorrection(
            code=code,
            trigger=trigger,
            action=action,
            created_at=_utc_now(),
        )
    )


def _context_summary(source: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, list):
        return {}
    if source == "orders":
        latest = payload[0] if payload else None
        return {
            "count": len(payload),
            "old_device": (
                f"{latest.get('name', '')}（{latest.get('memory_size') or '配置未知'}）"
                if isinstance(latest, dict)
                else None
            ),
            "skus": [item.get("sku") for item in payload if isinstance(item, dict)],
        }
    if source in {"browsing", "cart"}:
        return {
            "count": len(payload),
            "skus": [item.get("sku") for item in payload if isinstance(item, dict)],
        }
    return {"count": len(payload)}


async def _load_or_fetch_context(
    *,
    plan: PurchasePlan,
    source: str,
    category: str,
    settings: Settings,
) -> tuple[PlanContextSnapshot, bool]:
    cache_key = f"{source}:{plan.user_id}:{category}"
    cached = plan_repository.get_context_snapshot(
        settings.session_db_path, cache_key, plan.user_id
    )
    if cached is not None and _is_fresh(cached.expires_at):
        return cached, True

    fetchers = {
        "orders": context_collectors.fetch_order_history,
        "browsing": context_collectors.fetch_browsing_history,
        "cart": context_collectors.fetch_cart,
    }
    result = await fetchers[source](settings, plan.user_id, category)
    now = _utc_now()
    snapshot = PlanContextSnapshot(
        cache_key=cache_key,
        plan_id=plan.plan_id,
        user_id=plan.user_id,
        source=source,
        status=result.status,  # type: ignore[arg-type]
        payload=result.payload,
        error=result.error,
        fetched_at=now,
        expires_at=_future(settings.plan_context_ttl_seconds),
    )
    plan_repository.save_context_snapshot(settings.session_db_path, snapshot)
    return snapshot, False


def _ref_from_snapshot(source: str, snapshot: PlanContextSnapshot) -> PlanContextRef:
    return PlanContextRef(
        status=snapshot.status,  # type: ignore[arg-type]
        cache_key=snapshot.cache_key,
        fetched_at=snapshot.fetched_at,
        expires_at=snapshot.expires_at,
        summary=_context_summary(source, snapshot.payload),
        error=snapshot.error,
    )


def _has_memory_requirement(spec: ProcurementSpec) -> bool:
    for item in [*spec.hard_constraints, *spec.soft_preferences]:
        if item.key == "memory_gb" and item.origin == "confirmed":
            return True
    for attribute in spec.attributes:
        if attribute.key == "memory_size" and attribute.value is not None:
            return True
    return False


def _has_gpu_requirement(spec: ProcurementSpec) -> bool:
    return any(
        item.key == "gpu" and item.origin == "confirmed"
        for item in [*spec.hard_constraints, *spec.soft_preferences]
    )


def _has_confirmed_fact(spec: ProcurementSpec, field: str) -> bool:
    fact = spec.facts.get(field)
    return fact is not None and fact.status == "confirmed" and fact.value not in (None, "", [])


def compute_gaps_and_checkpoints(
    spec: ProcurementSpec,
    orders: list[dict[str, Any]] | None = None,
) -> tuple[list[SpecGap], list[PlanCheckpoint]]:
    gaps: list[SpecGap] = []
    use_case_names = {item.name for item in spec.use_cases}
    old_device = orders[0] if orders else None
    old_memory = old_device.get("memory_size") if isinstance(old_device, dict) else None
    pain = spec.facts.get("pain_points")
    pain_text = " ".join(pain.value) if pain and isinstance(pain.value, list) else ""

    if not spec.category:
        gaps.append(
            SpecGap(
                field="category",
                label="商品品类",
                priority="P0",
                blocking=True,
                reason="未明确要购买的品类，无法召回类目属性和筛选商品",
                question_hint="您想买手机还是电脑？当前模拟商城支持这两个品类。",
            )
        )
    budget_ready = spec.budget.kind != "unspecified" and spec.budget.origin == "confirmed"
    if not budget_ready:
        gaps.append(
            SpecGap(
                field="max_budget",
                label="价格预算",
                priority="P0",
                blocking=True,
                reason="预算会直接影响候选范围",
                question_hint="您的预算大概是多少？可以直接说“8000 元以内”或“9000 元左右”。",
            )
        )
    if not spec.use_cases:
        hint = (
            "您主要用电脑做什么？日常办公、编程开发、游戏娱乐，还是视频剪辑？"
            if spec.category == "laptop"
            else "您主要用手机做什么？日常通讯、拍照、游戏，还是办公？"
        )
        gaps.append(
            SpecGap(
                field="purchase_purpose",
                label="主要用途",
                priority="P0",
                blocking=True,
                reason="用途决定性能、内存和便携等关键要求",
                question_hint=hint,
            )
        )

    if spec.category == "laptop":
        if spec.use_cases and not _has_memory_requirement(spec):
            performance_use = bool(
                use_case_names & {"development", "video_editing", "gaming", "rendering"}
            )
            if performance_use:
                if "docker" in pain_text.lower() or "内存" in pain_text:
                    hint = "您提到运行多个 Docker 容器时内存不足，这次希望至少多少内存？比如 32GB。"
                elif old_memory:
                    hint = f"您之前使用的是 {old_memory} 内存电脑，这次希望至少多少内存？"
                else:
                    hint = "这次希望电脑至少有多少内存？例如 16GB 或 32GB。"
                gaps.append(
                    SpecGap(
                        field="min_memory_gb",
                        label="最低内存",
                        priority="P0",
                        blocking=True,
                        reason="开发、游戏或剪辑用途需要明确最低内存",
                        question_hint=hint,
                    )
                )
            else:
                gaps.append(
                    SpecGap(
                        field="min_memory_gb",
                        label="最低内存",
                        priority="P1",
                        blocking=False,
                        reason="内存会影响多任务体验，但当前用途不一定需要强制指定",
                        question_hint="您对内存有最低要求吗？没有的话我会按用途推荐合适配置。",
                    )
                )

        if spec.use_cases and not _has_confirmed_fact(spec, "portability"):
            gaps.append(
                SpecGap(
                    field="portability",
                    label="便携需求",
                    priority="P1",
                    blocking=False,
                    reason="通勤携带会影响重量、屏幕和续航排序",
                    question_hint="您平时需要经常背着电脑通勤吗？还是主要放在固定位置使用？",
                )
            )
        if (
            spec.use_cases
            and use_case_names & {"gaming", "video_editing", "rendering"}
            and not _has_gpu_requirement(spec)
        ):
            gaps.append(
                SpecGap(
                    field="gpu",
                    label="显卡要求",
                    priority="P1",
                    blocking=False,
                    reason="游戏、剪辑和渲染用途需要确认是否要独立显卡",
                    question_hint="您需要独立显卡吗？如果只是轻度游戏或剪辑，也可以按预算权衡。",
                )
            )
        if not _has_confirmed_fact(spec, "replacement_reason"):
            gaps.append(
                SpecGap(
                    field="replacement_reason",
                    label="换机原因",
                    priority="P1",
                    blocking=False,
                    reason="了解真实痛点有助于解释推荐取舍",
                    question_hint="这次换机主要是因为内存不足、运行速度不够，还是希望更轻薄？",
                )
            )
        if not orders and not _has_confirmed_fact(spec, "old_device_model"):
            gaps.append(
                SpecGap(
                    field="old_device_model",
                    label="旧设备情况",
                    priority="P2",
                    blocking=False,
                    reason="未查到历史订单，无法判断现有设备和换机原因",
                    question_hint="方便告诉我您现在用的旧电脑型号和大概配置吗？",
                )
            )

    blocking = any(gap.blocking for gap in gaps)
    checkpoints = [
        PlanCheckpoint(
            id="category_clear",
            text="明确商品品类",
            status="passed" if spec.category else "failed",
            blocking=True,
        ),
        PlanCheckpoint(
            id="budget_clear",
            text="明确预算范围",
            status="passed" if budget_ready else "failed",
            blocking=True,
        ),
        PlanCheckpoint(
            id="purpose_clear",
            text="明确核心使用场景",
            status="passed" if spec.use_cases else "failed",
            blocking=True,
        ),
        PlanCheckpoint(
            id="hard_constraints_ready",
            text="硬约束确认且有可靠依据",
            status="passed" if not blocking else "failed",
            blocking=True,
        ),
    ]
    return gaps, checkpoints


def _question_reply(plan: PurchasePlan, questions: list[SpecGap]) -> str:
    intro = (
        "我已经记录了你的需求，并建立了采购计划。"
        if plan.version <= 2
        else "采购计划已更新。"
    )
    lines = [f"{intro}为了给你更准确的推荐，还需确认："]
    for index, gap in enumerate(questions, start=1):
        lines.append(f"{index}. {gap.question_hint}")
    return "\n".join(lines)


def _hard_filter_view(spec: ProcurementSpec) -> dict[str, Any]:
    brand_hard = (
        {
            "mode": spec.brand_preferences.mode,
            "include": spec.brand_preferences.include,
            "exclude": spec.brand_preferences.exclude,
        }
        if spec.brand_preferences.origin == "confirmed"
        and spec.brand_preferences.mode in {"strict", "excluded"}
        else None
    )
    return {
        "category": spec.category,
        "quantity": spec.quantity,
        "budget": (
            spec.budget.model_dump(mode="json")
            if spec.budget.constraint == "hard" and spec.budget.origin == "confirmed"
            else None
        ),
        "use_cases": [
            item.model_dump(mode="json")
            for item in spec.use_cases
            if item.constraint == "hard" and item.origin == "confirmed"
        ],
        "brand": brand_hard,
        "attributes": [
            item.model_dump(mode="json")
            for item in spec.attributes
            if item.value is not None
            and item.constraint == "hard"
            and item.origin == "confirmed"
        ],
        "hard_constraints": [item.model_dump(mode="json") for item in spec.hard_constraints],
    }


async def _fetch_catalog_products(
    spec: ProcurementSpec,
    settings: Settings,
) -> list[dict[str, Any]]:
    lower, upper = budget_query_bounds(spec)
    params: dict[str, Any] = {}
    if spec.category:
        params["category"] = spec.category
    if lower is not None:
        params["min_price"] = lower
    if upper is not None:
        params["max_price"] = upper
    async with httpx.AsyncClient(
        base_url=settings.mall.base_url,
        timeout=settings.mall.timeout_seconds,
    ) as client:
        response = await client.get("/api/v1/products", params=params)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, list):
        raise TypeError("商城搜索返回格式不正确")
    return payload


def _to_candidate(product: dict[str, Any], sources: list[str]) -> PlanCandidate:
    return PlanCandidate.model_validate({**product, "sources": sources})


async def _resolve_candidates(
    *,
    plan: PurchasePlan,
    spec: ProcurementSpec,
    cart_payload: list[dict[str, Any]],
    settings: Settings,
) -> tuple[list[PlanCandidate], str, bool, bool]:
    """Return candidates, cache key, search_used, cache_hit."""
    hard_fingerprint = _fingerprint(_hard_filter_view(spec))
    cache_key = f"candidates:{plan.user_id}:{spec.category}:{hard_fingerprint}"
    cached = plan_repository.get_context_snapshot(
        settings.session_db_path, cache_key, plan.user_id
    )
    if cached is not None and _is_fresh(cached.expires_at) and isinstance(cached.payload, dict):
        candidates = [
            PlanCandidate.model_validate(item) for item in cached.payload.get("candidates", [])
        ]
        if candidates:
            reranked = filter_and_rank_products(
                [item.model_dump(mode="json") for item in candidates], spec
            )
            candidates = [PlanCandidate.model_validate(item) for item in reranked]
        return candidates, cache_key, bool(cached.payload.get("search_used")), True

    cart_products = {
        str(item["sku"]): dict(item)
        for item in cart_payload
        if isinstance(item, dict) and isinstance(item.get("sku"), str)
    }
    cart_eligible = filter_and_rank_products(list(cart_products.values()), spec)
    search_used = len(cart_eligible) < 2
    raw_by_sku = dict(cart_products)
    if search_used:
        catalog = await _fetch_catalog_products(spec, settings)
        for item in catalog:
            sku = item.get("sku")
            if isinstance(sku, str):
                raw_by_sku[sku] = item
    ranked = filter_and_rank_products(list(raw_by_sku.values()), spec)
    cart_skus = set(cart_products)
    candidates = [
        _to_candidate(
            product,
            [
                source
                for source, present in (
                    ("cart", product.get("sku") in cart_skus),
                    ("search", search_used and product.get("sku") not in cart_skus),
                )
                if present
            ]
            or ["search"],
        )
        for product in ranked
    ]
    now = _utc_now()
    plan_repository.save_context_snapshot(
        settings.session_db_path,
        PlanContextSnapshot(
            cache_key=cache_key,
            plan_id=plan.plan_id,
            user_id=plan.user_id,
            source="candidates",
            status="ready" if candidates else "empty",
            payload={
                "candidates": [item.model_dump(mode="json") for item in candidates],
                "search_used": search_used,
            },
            fetched_at=now,
            expires_at=_future(settings.plan_candidate_ttl_seconds),
        ),
    )
    return candidates, cache_key, search_used, False


def _no_candidate_reply(spec: ProcurementSpec) -> str:
    reasons: list[str] = []
    if spec.budget.max is not None:
        reasons.append(f"预算不超过 {spec.budget.max:g} 元")
    for item in spec.hard_constraints:
        if item.key == "memory_gb" and item.operator == ">=":
            reasons.append(f"内存至少 {item.value:g}GB")
        elif item.key == "weight_kg" and item.operator == "<=":
            reasons.append(f"重量不超过 {item.value:g}kg")
    constraints = "、".join(reasons) or "当前已确认的硬约束"
    return (
        f"按{constraints}筛选后，模拟商城暂时没有完全匹配的商品。"
        "可以适当提高预算、降低最低内存，或放宽重量和品牌限制。你愿意调整哪一项？"
    )


async def advance_plan(
    *,
    conversation_id: str,
    user_id: str,
    spec: ProcurementSpec,
    settings: Settings,
) -> PlanAdvanceResult:
    plan = plan_repository.get_latest_plan(
        settings.session_db_path, conversation_id, user_id
    )
    if plan is None:
        plan = _new_plan(conversation_id, user_id, spec)
        plan = plan_repository.create_plan(settings.session_db_path, plan)
    else:
        changed = plan.spec_version != spec.version or plan.category != spec.category
        if plan.status in {"waiting_user", "failed"} or changed:
            plan.status = "running"
        if changed:
            plan.recommendation = None
            plan.candidates = []
            for step in plan.steps:
                if step.id in {"step_03", "step_04", "step_06"}:
                    step.status = "pending"
            if plan.category != spec.category:
                for step in plan.steps:
                    if step.id in {"step_01", "step_02", "step_05"}:
                        step.status = "pending"
                plan.context_refs = {}
        for step in plan.steps:
            if step.status == "running":
                step.status = "pending"
        plan.spec_version = spec.version
        plan.category = spec.category

    plan.goal = _goal_text(spec)
    plan.current_step = "step_01"
    plan.updated_at = _utc_now()

    orders_payload: list[dict[str, Any]] | None = None
    if spec.category:
        (
            (order_snapshot, order_hit),
            (browsing_snapshot, browsing_hit),
            (cart_snapshot, cart_hit),
        ) = await asyncio.gather(
            _load_or_fetch_context(
                plan=plan, source="orders", category=spec.category, settings=settings
            ),
            _load_or_fetch_context(
                plan=plan, source="browsing", category=spec.category, settings=settings
            ),
            _load_or_fetch_context(
                plan=plan, source="cart", category=spec.category, settings=settings
            ),
        )
        plan.context_refs["orders"] = _ref_from_snapshot("orders", order_snapshot)
        plan.context_refs["browsing_history"] = _ref_from_snapshot("browsing", browsing_snapshot)
        plan.context_refs["cart"] = _ref_from_snapshot("cart", cart_snapshot)
        if isinstance(order_snapshot.payload, list):
            orders_payload = order_snapshot.payload

        order_fp = _fingerprint([user_id, spec.category, "orders"])
        _set_step(
            plan,
            "step_01",
            "failed" if order_snapshot.status == "failed" else "completed",
            fingerprint=order_fp,
            output_ref=order_snapshot.cache_key,
            error=order_snapshot.error,
            increment_attempt=not order_hit,
        )
        browsing_cart_failed = (
            browsing_snapshot.status == "failed" and cart_snapshot.status == "failed"
        )
        _set_step(
            plan,
            "step_02",
            "failed" if browsing_cart_failed else "completed",
            fingerprint=_fingerprint([user_id, spec.category, "browsing_cart"]),
            output_ref=f"{browsing_snapshot.cache_key},{cart_snapshot.cache_key}",
            error=(
                f"{browsing_snapshot.error or ''} {cart_snapshot.error or ''}".strip()
                if browsing_cart_failed
                else None
            ),
            increment_attempt=not (browsing_hit and cart_hit),
        )
        if order_snapshot.status == "failed":
            _upsert_correction(plan, "HISTORY_UNAVAILABLE", "order_history", "ask_old_device")
        if browsing_snapshot.status in {"failed", "empty"}:
            _upsert_correction(
                plan, "BROWSING_INSUFFICIENT", "browsing_history", "skip_browsing_source"
            )
        if cart_snapshot.status in {"failed", "empty"}:
            _upsert_correction(plan, "CART_EMPTY", "cart", "fallback_to_product_search")
    else:
        _set_step(plan, "step_01", "skipped")
        _set_step(plan, "step_02", "skipped")

    gaps, checkpoints = compute_gaps_and_checkpoints(spec, orders_payload)
    blocking_gaps = [gap for gap in gaps if gap.blocking]
    plan.gaps = gaps
    plan.checkpoints = checkpoints
    plan.success_criteria = [
        PlanSuccessCriterion(id=item.id, text=item.text, passed=item.status == "passed")
        for item in checkpoints
    ]
    _set_step(plan, "step_03", "completed", output_ref=f"spec_review:v{spec.version}")

    if blocking_gaps:
        priority = {"P0": 0, "P1": 1, "P2": 2}
        questions = sorted(gaps, key=lambda item: priority[item.priority])[:QUESTION_LIMIT]
        plan.questions = questions
        plan.status = "waiting_user"
        plan.current_step = "step_04"
        _set_step(plan, "step_04", "waiting_user", output_ref=f"questions:v{spec.version}")
        _set_step(plan, "step_05", "pending")
        _set_step(plan, "step_06", "pending")
        plan.choice = PlanChoice(
            selected_action="ask_user",
            allowed_actions=["update_spec", "answer_question"],
            reason="仍存在阻塞的信息缺口，不能提前搜索或推荐商品",
        )
        committed = _save(settings, plan)
        return PlanAdvanceResult(
            plan=committed,
            spec=spec,
            direct_reply=_question_reply(committed, questions),
        )

    plan.questions = []
    _set_step(plan, "step_04", "completed", output_ref=f"clearance:v{spec.version}")
    plan.current_step = "step_05"
    hard_fp = _fingerprint(_hard_filter_view(spec))
    _set_step(plan, "step_05", "running", fingerprint=hard_fp)
    plan.recommendation = None
    plan.recommendation_trace = None

    try:
        trace, candidates = await spec_recommendation.create_recommendation_trace(
            plan=plan,
            spec=spec,
            settings=settings,
        )
    except Exception as exc:  # noqa: BLE001 - model/tool failures become a recoverable Plan failure
        plan.status = "failed"
        plan.current_step = "step_05"
        _set_step(
            plan,
            "step_05",
            "failed",
            fingerprint=hard_fp,
            error=str(exc)[:300],
            increment_attempt=True,
        )
        _upsert_correction(plan, "SEARCH_FAILED", "search_products", "allow_retry_without_recommendation")
        plan.choice = PlanChoice(
            selected_action="retry_search",
            allowed_actions=["retry_search", "update_spec"],
            reason="商品搜索接口暂时不可用，保留已确认需求，不生成无依据推荐",
        )
        committed = _save(settings, plan)
        return PlanAdvanceResult(
            plan=committed,
            spec=spec,
            direct_reply=(
                "商品搜索暂时不可用，本轮没有生成推荐。采购计划已保存，"
                "稍后发送“继续推荐”即可重试。"
            ),
        )

    plan.recommendation_trace = trace
    plan.context_refs["candidate_products"] = PlanContextRef(
        status="ready" if candidates else "empty",
        cache_key=trace.run_id,
        fetched_at=trace.created_at,
        summary={
            "raw_count": len(trace.raw_candidates),
            "eligible_count": len(candidates),
            "skus": [item.sku for item in candidates],
            "generated_arguments": trace.generated_arguments,
            "validated_arguments": trace.validated_arguments,
        },
    )
    plan.candidates = candidates
    _set_step(
        plan,
        "step_05",
        "completed",
        fingerprint=hard_fp,
        output_ref=trace.run_id,
        increment_attempt=True,
    )
    plan.checkpoints = [
        *checkpoints,
        PlanCheckpoint(
            id="candidates_available",
            text="获得满足硬约束的候选",
            status="passed" if candidates else "failed",
            blocking=True,
            evidence=f"候选数量 {len(candidates)}",
        ),
        PlanCheckpoint(
            id="recommendation_verified",
            text="推荐结果通过 SPEC 校验",
            status="unknown",
            blocking=True,
            evidence=(
                f"原始候选 {len(trace.raw_candidates)} 款，通过硬约束 {len(candidates)} 款"
            ),
        ),
    ]
    plan.success_criteria = [
        PlanSuccessCriterion(id=item.id, text=item.text, passed=item.status == "passed")
        for item in plan.checkpoints
    ]

    if not candidates:
        relaxation = SpecGap(
            field="hard_constraint_relaxation",
            label="放宽硬约束",
            priority="P0",
            blocking=True,
            reason="当前已确认的硬约束组合下没有匹配商品",
            question_hint=_no_candidate_reply(spec),
        )
        plan.gaps = [*gaps, relaxation]
        plan.questions = [relaxation]
        plan.status = "waiting_user"
        plan.current_step = "step_05"
        _set_step(plan, "step_06", "pending")
        _upsert_correction(
            plan, "NO_ELIGIBLE_CANDIDATES", "hard_constraints", "ask_user_to_relax_constraint"
        )
        plan.choice = PlanChoice(
            selected_action="ask_user",
            allowed_actions=["update_spec", "answer_question"],
            reason="没有满足全部硬约束的候选，不能过早推荐不匹配商品",
        )
        committed = _save(settings, plan)
        return PlanAdvanceResult(
            plan=committed,
            spec=spec,
            direct_reply=relaxation.question_hint,
        )

    plan.status = "running"
    plan.current_step = "step_06"
    _set_step(plan, "step_06", "running", output_ref=trace.run_id)
    plan.choice = PlanChoice(
        selected_action="recommend",
        allowed_actions=["recommend", "prepare_order"],
        reason="关键需求和硬约束已确认，候选已由确定性规则过滤，可以生成个性化推荐",
    )
    committed = _save(settings, plan)
    return PlanAdvanceResult(
        plan=committed,
        spec=spec,
        candidates=candidates,
        ready_for_recommendation=True,
    )


def complete_plan(
    *,
    plan: PurchasePlan,
    candidates: list[PlanCandidate],
    output: str,
    settings: Settings,
    spec: ProcurementSpec | None = None,
) -> PurchasePlan:
    if not candidates:
        return plan
    plan.status = "completed"
    plan.current_step = "step_06"
    trace = plan.recommendation_trace
    if trace is not None and spec is not None:
        trace = spec_recommendation.finalize_recommendation(
            trace=trace,
            spec=spec,
            output=output,
            settings=settings,
        )
        plan.recommendation_trace = trace
    final_items = trace.final_recommendations if trace is not None else []
    primary_sku = final_items[0].sku if final_items else candidates[0].sku
    alternative_skus = (
        [item.sku for item in final_items[1:]]
        if final_items
        else [item.sku for item in candidates[1:]]
    )
    _set_step(
        plan,
        "step_06",
        "completed",
        output_ref=trace.run_id if trace is not None else None,
    )
    plan.recommendation = PlanRecommendation(
        primary_sku=primary_sku,
        alternative_skus=alternative_skus,
        rationale=output[:1000],
    )
    for checkpoint in plan.checkpoints:
        if checkpoint.id in {"candidates_available", "recommendation_verified"}:
            checkpoint.status = "passed"
            checkpoint.evidence = (
                f"从 {len(candidates)} 个合格候选中生成推荐"
                if checkpoint.id == "candidates_available"
                else "SKU 来自合格候选，硬约束已校验"
            )
    plan.success_criteria = [
        PlanSuccessCriterion(id=item.id, text=item.text, passed=item.status == "passed")
        for item in plan.checkpoints
    ]
    plan.choice = PlanChoice(
        selected_action="recommend",
        allowed_actions=["modify_spec", "prepare_order"],
        reason="采购需求完整且推荐结果已通过候选校验",
    )
    return _save(settings, plan, event_type="plan_completed")


def fail_plan(
    *,
    plan: PurchasePlan,
    code: str,
    action: str,
    settings: Settings,
) -> PurchasePlan:
    plan.status = "failed"
    _set_step(plan, "step_06", "failed", error=code)
    if plan.recommendation_trace is not None:
        failed_trace = plan.recommendation_trace.model_copy(
            update={"status": "failed", "error": code}
        )
        plan.recommendation_trace = recommendation_repository.save_run(
            settings.session_db_path, failed_trace
        )
    _upsert_correction(plan, code, "agent_recommendation", action)
    plan.choice = PlanChoice(
        selected_action="retry_recommendation",
        allowed_actions=["retry_recommendation", "update_spec"],
        reason="推荐生成未完成，Plan 和 SPEC 已保留",
    )
    return _save(settings, plan)
