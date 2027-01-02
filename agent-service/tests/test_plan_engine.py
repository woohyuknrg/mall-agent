import asyncio
from pathlib import Path

import httpx

from agent_service.core.config import load_settings
from agent_service.models.spec import (
    AttributeConstraint,
    BrandPreferencePatch,
    BudgetPatch,
    FactsPatch,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import plan_repository
from agent_service.services import context_collectors, plan_engine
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
  plan_candidate_ttl_seconds: 60
""".strip(),
        encoding="utf-8",
    )
    return load_settings(config, environ={"OPENAI_API_KEY": "test-key"}, dotenv_path=None)


def products() -> list[dict]:
    return [
        {
            "sku": "NB-B26", "name": "极光 Studio 16", "brand": "联想", "category": "laptop",
            "price": 9199, "stock": 12, "color": "深空灰", "memory_size": "32GB",
            "memory_gb": 32, "gpu": "独显 · RTX 5070", "weight_kg": 1.95,
            "battery_hours": 7.5, "use_cases": ["开发", "游戏"], "highlights": [],
        },
        {
            "sku": "NB-XP14", "name": "星河 Pro 14", "brand": "华为", "category": "laptop",
            "price": 7599, "stock": 28, "color": "银色", "memory_size": "32GB",
            "memory_gb": 32, "gpu": "集显 · Intel Arc", "weight_kg": 1.38,
            "battery_hours": 12.0, "use_cases": ["开发", "办公", "通勤"], "highlights": [],
        },
        {
            "sku": "NB-FG15", "name": "峰岚 Gaming 15", "brand": "华硕", "category": "laptop",
            "price": 9999, "stock": 8, "color": "黑色", "memory_size": "32GB",
            "memory_gb": 32, "gpu": "独显 · RTX 5070 Ti", "weight_kg": 2.35,
            "battery_hours": 6.0, "use_cases": ["游戏", "渲染"], "highlights": [],
        },
        {
            "sku": "NB-AIR13", "name": "云帆 Air 13", "brand": "小米", "category": "laptop",
            "price": 6299, "stock": 19, "color": "银色", "memory_size": "16GB",
            "memory_gb": 16, "gpu": "集显 · Intel UHD", "weight_kg": 1.16,
            "battery_hours": 13.0, "use_cases": ["办公", "学习"], "highlights": [],
        },
    ]


def install_context(monkeypatch, *, catalog_calls: list, context_calls: dict, catalog_error=False):
    async def orders(settings, user_id, category):
        context_calls["orders"] += 1
        return context_collectors.ContextFetchResult(status="empty", payload=[])

    async def browsing(settings, user_id, category):
        context_calls["browsing"] += 1
        return context_collectors.ContextFetchResult(status="empty", payload=[])

    async def cart(settings, user_id, category):
        context_calls["cart"] += 1
        return context_collectors.ContextFetchResult(status="empty", payload=[])

    async def catalog(spec, settings):
        catalog_calls.append(spec.version)
        if catalog_error:
            raise httpx.ConnectError("offline")
        return products()

    monkeypatch.setattr(context_collectors, "fetch_order_history", orders)
    monkeypatch.setattr(context_collectors, "fetch_browsing_history", browsing)
    monkeypatch.setattr(context_collectors, "fetch_cart", cart)
    monkeypatch.setattr(plan_engine, "_fetch_catalog_products", catalog)


def test_four_turn_plan_reuses_context_and_replans_after_budget_change(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    catalog_calls: list[int] = []
    context_calls = {"orders": 0, "browsing": 0, "cart": 0}
    install_context(monkeypatch, catalog_calls=catalog_calls, context_calls=context_calls)

    spec1 = apply_spec_patch(
        None,
        SpecTurnPatch(category="laptop", budget=BudgetPatch(kind="max", max=8000)),
        conversation_id="conv-plan-0001",
        message="我想买一台电脑，预算8000元。",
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
    assert first.candidates == []
    assert catalog_calls == []
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}
    assert len(first.plan.questions) <= 3
    assert next(step for step in first.plan.steps if step.id == "step_05").status == "pending"

    spec2 = apply_spec_patch(
        spec1,
        SpecTurnPatch(
            use_cases=[
                UseCaseRequirement(
                    name="development", priority="primary", constraint="soft"
                )
            ],
            facts=FactsPatch(
                replacement_reason="内存不足",
                pain_points=["运行多个 Docker 容器时内存不足"],
                evidence="主要写代码，跑几个 Docker 容器内存就满了",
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
    assert catalog_calls == []
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}

    spec3 = apply_spec_patch(
        spec2,
        SpecTurnPatch(
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb",
                    operator=">=",
                    value=32,
                    priority="high",
                    constraint="hard",
                )
            ],
            facts=FactsPatch(portability="daily_commute", evidence="每天背着电脑通勤"),
        ),
        conversation_id="conv-plan-0001",
        message="至少32GB内存，平时每天需要背着电脑通勤。",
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
    assert [item.sku for item in third.candidates] == ["NB-XP14"]
    assert catalog_calls == [3]
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}
    completed = plan_engine.complete_plan(
        plan=third.plan,
        candidates=third.candidates,
        output="首选星河 Pro 14，32GB 内存且轻薄。",
        settings=settings,
    )
    assert completed.status == "completed"
    assert completed.recommendation is not None
    assert completed.recommendation.primary_sku == "NB-XP14"

    spec4 = apply_spec_patch(
        spec3,
        SpecTurnPatch(budget=BudgetPatch(kind="max", max=10000)),
        conversation_id="conv-plan-0001",
        message="预算可以提高到10000元。",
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
    assert len(fourth.candidates) >= 2
    assert catalog_calls == [3, 4]
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}
    assert "NB-XP14" in [item.sku for item in fourth.candidates]

    latest = plan_repository.get_latest_plan(
        settings.session_db_path, "conv-plan-0001", "user-aaaa-1111"
    )
    assert latest is not None
    assert latest.spec_version == 4
    assert latest.plan_id == first.plan.plan_id


def test_soft_preference_change_reuses_candidates_without_new_search(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    catalog_calls: list[int] = []
    context_calls = {"orders": 0, "browsing": 0, "cart": 0}
    install_context(monkeypatch, catalog_calls=catalog_calls, context_calls=context_calls)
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
                    key="memory_gb", operator=">=", value=32, constraint="hard"
                )
            ],
        ),
        conversation_id="conv-plan-soft-0001",
        message="10000以内，开发，至少32GB",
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
        output="推荐",
        settings=settings,
    )
    assert catalog_calls == [1]

    preferred = apply_spec_patch(
        base,
        SpecTurnPatch(
            brand_preferences=BrandPreferencePatch(mode="preferred", include=["联想"])
        ),
        conversation_id="conv-plan-soft-0001",
        message="优先联想",
    )
    second = asyncio.run(
        plan_engine.advance_plan(
            conversation_id="conv-plan-soft-0001",
            user_id="user-aaaa-1111",
            spec=preferred,
            settings=settings,
        )
    )
    assert catalog_calls == [1]
    assert second.candidates[0].sku == "NB-B26"
    assert context_calls == {"orders": 1, "browsing": 1, "cart": 1}


def test_search_failure_and_no_matching_products_are_corrected_without_recommendation(
    tmp_path, monkeypatch
):
    settings = make_settings(tmp_path)
    catalog_calls: list[int] = []
    context_calls = {"orders": 0, "browsing": 0, "cart": 0}
    install_context(
        monkeypatch,
        catalog_calls=catalog_calls,
        context_calls=context_calls,
        catalog_error=True,
    )
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="max", max=8000),
            use_cases=[
                UseCaseRequirement(name="development", priority="primary", constraint="soft")
            ],
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=32, constraint="hard"
                )
            ],
        ),
        conversation_id="conv-plan-fail-0001",
        message="8000以内开发至少32GB",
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

    async def no_match_catalog(current_spec, current_settings):
        return [next(item for item in products() if item["sku"] == "NB-AIR13")]

    monkeypatch.setattr(plan_engine, "_fetch_catalog_products", no_match_catalog)
    spec2 = apply_spec_patch(
        spec,
        SpecTurnPatch(budget=BudgetPatch(kind="max", max=8001)),
        conversation_id="conv-plan-fail-0001",
        message="预算调整为8001",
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
    assert "没有完全匹配的商品" in (no_match.direct_reply or "")
    assert any(item.code == "NO_ELIGIBLE_CANDIDATES" for item in no_match.plan.corrections)
