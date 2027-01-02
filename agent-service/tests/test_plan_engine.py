import asyncio
import uuid
from pathlib import Path

from agent_service.core.config import load_settings
from agent_service.models.plan import PlanCandidate, RecommendationTrace
from agent_service.models.spec import (
    AttributeConstraint,
    BrandPreferencePatch,
    BudgetPatch,
    FactsPatch,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import plan_repository, recommendation_repository
from agent_service.services import context_collectors, plan_engine, spec_recommendation
from agent_service.services.spec_evaluator import passes_hard_constraints
from agent_service.services.spec_service import apply_spec_patch


def make_settings(tmp_path: Path):
    config = tmp_path / "config.yaml"
    config.write_text(
        f"""
model:
  name: demo
  base_url: https://llm.example.com/v1
runtime:
  session_db_path: {tmp_path / 'plan.sqlite3'}
  plan_context_ttl_seconds: 300
""".strip(),
        encoding="utf-8",
    )
    return load_settings(config, environ={"OPENAI_API_KEY": "test-key"}, dotenv_path=None)


def product(
    sku: str,
    name: str,
    price: int,
    memory_gb: int,
    weight_kg: float,
    gpu: str,
    use_cases: list[str],
) -> dict:
    return {
        "sku": sku,
        "name": name,
        "brand": "测试品牌",
        "category": "laptop",
        "price": price,
        "stock": 10,
        "color": "银色",
        "memory_size": f"{memory_gb}GB",
        "memory_gb": memory_gb,
        "gpu": gpu,
        "cpu": "测试 CPU",
        "storage": "1TB SSD",
        "weight_kg": weight_kg,
        "battery_hours": 10.0,
        "use_cases": use_cases,
        "highlights": [],
        "tags": ["笔记本"],
    }


def catalog_products() -> list[dict]:
    return [
        product("NB-XP14", "星河 Pro 14", 8299, 32, 1.38, "集成显卡", ["开发", "办公", "通勤"]),
        product("NB-B26", "极光 Studio 16", 9199, 32, 1.95, "RTX 5070", ["开发", "游戏"]),
        product("NB-FG15", "峰岚 Gaming 15", 9699, 32, 2.35, "RTX 5070 Ti", ["游戏"]),
        product("NB-AIR14", "云翼 Air 14", 8699, 16, 1.20, "集成显卡", ["办公", "开发"]),
        product("NB-RK16", "磐石 Developer 16", 9499, 64, 2.10, "集成显卡", ["开发", "多任务"]),
        product("NB-TQ16", "天启 Pro 16", 11999, 64, 1.85, "RTX 5070", ["开发", "游戏"]),
    ]


def mandatory_arguments(spec) -> dict:
    args = {}
    if spec.budget.max is not None:
        args["max_price"] = int(spec.budget.max)
    for item in spec.hard_constraints:
        if item.key == "memory_gb" and item.operator == ">=":
            args["min_memory_gb"] = int(item.value)
        if item.key == "weight_kg" and item.operator == "<=":
            args["max_weight_kg"] = float(item.value)
    return args


def install_context(
    monkeypatch,
    *,
    recommendation_calls: list[int],
    context_calls: dict,
    recommendation_error: bool = False,
    product_override: list[dict] | None = None,
    traces: list[RecommendationTrace] | None = None,
):
    async def orders(settings, user_id, category):
        context_calls["orders"] += 1
        return context_collectors.ContextFetchResult(status="empty", payload=[])

    async def browsing(settings, user_id, category):
        context_calls["browsing"] += 1
        return context_collectors.ContextFetchResult(status="empty", payload=[])

    async def cart(settings, user_id, category):
        context_calls["cart"] += 1
        return context_collectors.ContextFetchResult(status="empty", payload=[])

    async def create_trace(*, plan, spec, settings, client=None):
        recommendation_calls.append(spec.version)
        if recommendation_error:
            raise spec_recommendation.SearchGenerationError("商品搜索接口暂时不可用")
        raw = [PlanCandidate.model_validate(item) for item in (product_override or catalog_products())]
        eligible = [
            item
            for item in raw
            if passes_hard_constraints(item.model_dump(mode="json"), spec)
        ]
        args = mandatory_arguments(spec)
        now = "2026-12-30T00:00:00Z"
        trace = RecommendationTrace(
            run_id=f"rec_test_{uuid.uuid4().hex[:12]}",
            plan_id=plan.plan_id,
            conversation_id=plan.conversation_id,
            user_id=plan.user_id,
            spec_version=spec.version,
            status="candidates_ready",
            generated_arguments=args,
            validated_arguments=args,
            business_params={"category": spec.category, **args},
            raw_candidates=raw,
            eligible_candidates=eligible,
            created_at=now,
            updated_at=now,
        )
        trace = recommendation_repository.save_run(settings.session_db_path, trace)
        if traces is not None:
            traces.append(trace)
        return trace, eligible

    monkeypatch.setattr(context_collectors, "fetch_order_history", orders)
    monkeypatch.setattr(context_collectors, "fetch_browsing_history", browsing)
    monkeypatch.setattr(context_collectors, "fetch_cart", cart)
    monkeypatch.setattr(spec_recommendation, "create_recommendation_trace", create_trace)


def test_four_turn_plan_reuses_context_and_runs_recommendation_after_checkpoints(
    tmp_path, monkeypatch
):
    settings = make_settings(tmp_path)
    recommendation_calls: list[int] = []
    context_calls = {"orders": 0, "browsing": 0, "cart": 0}
    install_context(
        monkeypatch,
        recommendation_calls=recommendation_calls,
        context_calls=context_calls,
    )

    spec1 = apply_spec_patch(
        None,
        SpecTurnPatch(category="laptop", budget=BudgetPatch(kind="max", max=10000)),
        conversation_id="conv-plan-0001",
        message="我想买一台电脑，预算10000元。",
    )
    first = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-0001",
            user_id="user-aaaa-1111",
            spec=spec1,
            settings=settings,
        )
    )
    assert first.plan.status == "waiting_user"
    assert first.direct_reply and "主要用电脑做什么" in first.direct_reply
    assert "换机" in first.direct_reply
    assert recommendation_calls == []
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}
    assert len(first.plan.questions) <= 3
    assert next(step for step in first.plan.steps if step.id == "step_05").status == "pending"

    spec2 = apply_spec_patch(
        spec1,
        SpecTurnPatch(
            use_cases=[
                UseCaseRequirement(name="development", priority="primary", constraint="soft")
            ],
            facts=FactsPatch(
                replacement_reason="内存不足",
                pain_points=["运行多个 Docker 容器时内存不足"],
                evidence="主要写代码，多个 Docker 容器内存不足",
            ),
        ),
        conversation_id="conv-plan-0001",
        message="主要写代码，现在电脑跑几个 Docker 容器内存就满了。",
    )
    second = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-0001",
            user_id="user-aaaa-1111",
            spec=spec2,
            settings=settings,
        )
    )
    assert second.plan.status == "waiting_user"
    assert "Docker" in (second.direct_reply or "")
    assert "通勤" in (second.direct_reply or "")
    assert recommendation_calls == []
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}

    spec3 = apply_spec_patch(
        spec2,
        SpecTurnPatch(
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=32, constraint="hard"
                )
            ],
            facts=FactsPatch(portability="daily_commute", evidence="每天背着电脑通勤"),
        ),
        conversation_id="conv-plan-0001",
        message="至少32GB内存，每天需要背着电脑通勤。",
    )
    third = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-0001",
            user_id="user-aaaa-1111",
            spec=spec3,
            settings=settings,
        )
    )
    assert third.ready_for_recommendation is True
    assert len(third.candidates) == 4
    assert third.plan.recommendation_trace is not None
    assert len(third.plan.recommendation_trace.raw_candidates) == 6
    assert recommendation_calls == [3]
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}
    completed = plan_engine.complete_plan(
        plan=third.plan,
        candidates=third.candidates,
        output="1. [NB-XP14] 星河 Pro 14：轻便且 32GB 内存。主要取舍：游戏性能不如独显机型。",
        settings=settings,
        spec=spec3,
    )
    assert completed.status == "completed"
    assert completed.recommendation is not None
    assert completed.recommendation.primary_sku == "NB-XP14"
    assert completed.recommendation_trace is not None
    assert completed.recommendation_trace.final_recommendations[0].sku == "NB-XP14"

    spec4 = apply_spec_patch(
        spec3,
        SpecTurnPatch(budget=BudgetPatch(kind="max", max=9000)),
        conversation_id="conv-plan-0001",
        message="预算降到9000元以内。",
    )
    fourth = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-0001",
            user_id="user-aaaa-1111",
            spec=spec4,
            settings=settings,
        )
    )
    assert fourth.ready_for_recommendation is True
    assert [item.sku for item in fourth.candidates] == ["NB-XP14"]
    assert recommendation_calls == [3, 4]
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}

    latest = plan_repository.get_latest_plan(
        settings.session_db_path, "conv-plan-0001", "user-aaaa-1111"
    )
    assert latest is not None
    assert latest.spec_version == 4
    assert latest.plan_id == first.plan.plan_id


def test_soft_preference_change_keeps_search_arguments_and_candidates(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    recommendation_calls: list[int] = []
    traces: list[RecommendationTrace] = []
    context_calls = {"orders": 0, "browsing": 0, "cart": 0}
    install_context(
        monkeypatch,
        recommendation_calls=recommendation_calls,
        context_calls=context_calls,
        traces=traces,
    )
    base = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="max", max=10000),
            use_cases=[
                UseCaseRequirement(name="development", priority="primary", constraint="soft")
            ],
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=16, constraint="hard"
                )
            ],
        ),
        conversation_id="conv-plan-soft-0001",
        message="10000以内，开发，至少16GB",
    )
    first = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-soft-0001",
            user_id="user-aaaa-1111",
            spec=base,
            settings=settings,
        )
    )
    plan_engine.complete_plan(
        plan=first.plan,
        candidates=first.candidates,
        output="1. [NB-B26] 极光 Studio 16：开发游戏均衡。",
        settings=settings,
        spec=base,
    )

    soft = apply_spec_patch(
        base,
        SpecTurnPatch(
            brand_preferences=BrandPreferencePatch(mode="preferred", include=["联想"])
        ),
        conversation_id="conv-plan-soft-0001",
        message="轻便或品牌优先",
    )
    asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-soft-0001",
            user_id="user-aaaa-1111",
            spec=soft,
            settings=settings,
        )
    )
    assert len(traces) == 2
    assert traces[0].validated_arguments == traces[1].validated_arguments == {
        "max_price": 10000,
        "min_memory_gb": 16,
    }
    assert [item.sku for item in traces[0].raw_candidates] == [
        item.sku for item in traces[1].raw_candidates
    ]
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}


def test_search_failure_and_no_matching_products_are_corrected_without_recommendation(
    tmp_path, monkeypatch
):
    settings = make_settings(tmp_path)
    recommendation_calls: list[int] = []
    context_calls = {"orders": 0, "browsing": 0, "cart": 0}
    install_context(
        monkeypatch,
        recommendation_calls=recommendation_calls,
        context_calls=context_calls,
        recommendation_error=True,
    )
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="max", max=9000),
            use_cases=[
                UseCaseRequirement(name="development", priority="primary", constraint="soft")
            ],
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=64, constraint="hard"
                )
            ],
        ),
        conversation_id="conv-plan-fail-0001",
        message="9000以内开发至少64GB",
    )
    failed = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-fail-0001",
            user_id="user-aaaa-1111",
            spec=spec,
            settings=settings,
        )
    )
    assert failed.plan.status == "failed"
    assert failed.ready_for_recommendation is False
    assert "商品搜索暂时不可用" in (failed.direct_reply or "")
    assert any(item.code == "SEARCH_FAILED" for item in failed.plan.corrections)

    install_context(
        monkeypatch,
        recommendation_calls=recommendation_calls,
        context_calls=context_calls,
        product_override=[
            product("NB-RK16", "磐石 Developer 16", 9499, 64, 2.10, "集成显卡", ["开发"])
        ],
    )
    spec2 = apply_spec_patch(
        spec,
        SpecTurnPatch(budget=BudgetPatch(kind="max", max=9001)),
        conversation_id="conv-plan-fail-0001",
        message="预算调整为9001",
    )
    no_match = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-fail-0001",
            user_id="user-aaaa-1111",
            spec=spec2,
            settings=settings,
        )
    )
    assert no_match.plan.status == "waiting_user"
    assert no_match.candidates == []
    assert no_match.plan.recommendation_trace is not None
    assert len(no_match.plan.recommendation_trace.raw_candidates) == 1
    assert "没有完全匹配的商品" in (no_match.direct_reply or "")
    assert any(item.code == "NO_ELIGIBLE_CANDIDATES" for item in no_match.plan.corrections)
