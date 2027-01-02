import asyncio
import json
from pathlib import Path

import httpx
from agents.testing import ScriptedModel
from openai.types.responses import ResponseFunctionToolCall

from agent_service.core.config import load_settings
from agent_service.models.plan import PlanCandidate
from agent_service.models.spec import (
    AttributeConstraint,
    BudgetPatch,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import recommendation_repository
from agent_service.services import spec_recommendation
from agent_service.services.spec_service import apply_spec_patch


def settings_for(tmp_path: Path):
    config = tmp_path / "config.yaml"
    config.write_text(
        f"""
model:
  name: demo
  base_url: https://llm.example.com/v1
runtime:
  session_db_path: {tmp_path / 'recommendation.sqlite3'}
""".strip(),
        encoding="utf-8",
    )
    return load_settings(config, environ={"OPENAI_API_KEY": "test-key"}, dotenv_path=None)


def make_spec(
    budget: float,
    min_memory: int = 16,
    *,
    soft: list[AttributeConstraint] | None = None,
):
    return apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="max", max=budget),
            use_cases=[
                UseCaseRequirement(name="development", priority="primary", constraint="soft"),
                UseCaseRequirement(name="gaming", priority="secondary", constraint="soft"),
            ],
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=min_memory, constraint="hard"
                )
            ],
            soft_preferences=soft or [],
        ),
        conversation_id="conv-rec-0001",
        message="推荐笔记本",
    )


def product(sku: str, name: str, price: int, memory: int, weight: float) -> dict:
    return {
        "sku": sku,
        "name": name,
        "brand": "测试品牌",
        "category": "laptop",
        "price": price,
        "stock": 10,
        "color": "银色",
        "memory_size": f"{memory}GB",
        "memory_gb": memory,
        "gpu": "集成显卡",
        "cpu": "测试 CPU",
        "storage": "1TB SSD",
        "screen_inches": 14.0,
        "weight_kg": weight,
        "battery_hours": 10.0,
        "use_cases": ["开发", "游戏"],
        "highlights": [],
        "tags": ["轻薄本"],
    }


def test_search_argument_validation_enforces_hard_and_never_soft_preferences() -> None:
    spec = make_spec(
        10000,
        16,
        soft=[
            AttributeConstraint(
                key="weight_kg", operator="<=", value=1.5, constraint="soft"
            ),
            AttributeConstraint(
                key="memory_gb", operator=">=", value=64, constraint="soft"
            ),
        ],
    )
    generated = {
        "max_price": 12000,
        "min_memory_gb": 64,
        "max_weight_kg": 1.5,
        "keyword": "轻薄",
        "tags": ["轻薄本"],
    }

    result = spec_recommendation.validate_generated_search_arguments(generated, spec)

    assert result.arguments == {"max_price": 10000, "min_memory_gb": 16}
    assert any("max_price" in note and "纠正" in note for note in result.notes)
    assert any("min_memory_gb" in note and "纠正" in note for note in result.notes)
    assert any("max_weight_kg" in note and "移除" in note for note in result.notes)
    assert any("keyword" in note and "移除" in note for note in result.notes)
    assert any("tags" in note and "移除" in note for note in result.notes)
    assert "max_weight_kg" not in result.arguments
    assert "tags" not in result.arguments

    hard_weight = apply_spec_patch(
        spec,
        SpecTurnPatch(
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=32, constraint="hard"
                ),
                AttributeConstraint(
                    key="weight_kg", operator="<=", value=1.5, constraint="hard"
                ),
            ],
            soft_preferences=[],
        ),
        conversation_id="conv-rec-0001",
        message="必须 32GB 且不超过 1.5kg",
    )
    corrected = spec_recommendation.validate_generated_search_arguments(
        {"max_price": 9000, "min_memory_gb": 16}, hard_weight
    )
    assert corrected.arguments == {
        "max_price": 10000,
        "min_memory_gb": 32,
        "max_weight_kg": 1.5,
    }


def test_six_round_search_parameter_mapping_is_deterministic() -> None:
    cases = []
    spec1 = make_spec(10000, 16)
    cases.append((spec1, {"max_price": 10000, "min_memory_gb": 16}))

    spec2 = apply_spec_patch(
        spec1,
        SpecTurnPatch(
            soft_preferences=[
                AttributeConstraint(
                    key="weight_kg", operator="<=", value=1.5, constraint="soft"
                )
            ]
        ),
        conversation_id="conv-rec-0001",
        message="轻便优先",
    )
    cases.append((spec2, {"max_price": 10000, "min_memory_gb": 16}))

    spec3 = apply_spec_patch(
        spec2,
        SpecTurnPatch(
            soft_preferences=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=64, constraint="soft"
                )
            ]
        ),
        conversation_id="conv-rec-0001",
        message="大内存优先",
    )
    cases.append((spec3, {"max_price": 10000, "min_memory_gb": 16}))

    spec4 = apply_spec_patch(
        spec3,
        SpecTurnPatch(
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=32, constraint="hard"
                )
            ]
        ),
        conversation_id="conv-rec-0001",
        message="必须至少 32GB",
    )
    cases.append((spec4, {"max_price": 10000, "min_memory_gb": 32}))

    spec5 = apply_spec_patch(
        spec4,
        SpecTurnPatch(budget=BudgetPatch(kind="max", max=9000)),
        conversation_id="conv-rec-0001",
        message="预算降到 9000",
    )
    cases.append((spec5, {"max_price": 9000, "min_memory_gb": 32}))

    spec6 = apply_spec_patch(
        spec5,
        SpecTurnPatch(
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=64, constraint="hard"
                )
            ]
        ),
        conversation_id="conv-rec-0001",
        message="必须至少 64GB，预算 9000",
    )
    cases.append((spec6, {"max_price": 9000, "min_memory_gb": 64}))

    for spec, expected in cases:
        generated = {"max_price": expected["max_price"], **expected}
        result = spec_recommendation.validate_generated_search_arguments(generated, spec)
        assert result.arguments == expected


def test_search_agent_tool_calling_uses_validated_arguments_and_captures_raw_candidates(
    tmp_path: Path, monkeypatch
) -> None:
    settings = settings_for(tmp_path)
    spec = make_spec(
        10000,
        16,
        soft=[
            AttributeConstraint(
                key="weight_kg", operator="<=", value=1.5, constraint="soft"
            )
        ],
    )
    raw_products = [
        product("NB-XP14", "星河 Pro 14", 8299, 32, 1.38),
        product("NB-AIR14", "云翼 Air 14", 8699, 16, 1.20),
    ]
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request):
        requests.append(request)
        return httpx.Response(200, json=raw_products)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    generated = {"max_price": 10000, "min_memory_gb": 16, "max_weight_kg": 1.5}
    model = ScriptedModel(
        [
            [
                ResponseFunctionToolCall(
                    type="function_call",
                    call_id="call_search_1",
                    name="search_products",
                    arguments=json.dumps(generated, ensure_ascii=False),
                    status="completed",
                )
            ]
        ]
    )

    state = asyncio.run(spec_recommendation.generate_search_arguments(spec, settings, model=model))

    assert state.generated_arguments == generated
    assert state.validated_arguments == {"max_price": 10000, "min_memory_gb": 16}
    assert state.business_params == {
        "category": "laptop",
        "max_price": 10000,
        "min_memory_gb": 16,
    }
    assert any("max_weight_kg" in note for note in state.validation_notes)
    assert len(state.raw_products) == 2
    assert requests[0].url.path == "/api/v1/products"
    assert requests[0].url.params["max_price"] == "10000"
    assert requests[0].url.params["min_memory_gb"] == "16"
    assert requests[0].url.params["category"] == "laptop"
    assert "max_weight_kg" not in requests[0].url.params
    assert model.remaining_steps == 0


def test_recommendation_trace_persists_raw_and_final_results_and_rejects_violations(
    tmp_path: Path, monkeypatch
) -> None:
    settings = settings_for(tmp_path)
    spec = make_spec(10000, 16)
    raw_products = [
        product("NB-XP14", "星河 Pro 14", 8299, 32, 1.38),
        product("NB-B26", "极光 Studio 16", 9199, 32, 1.95),
        product("NB-AIR14", "云翼 Air 14", 8699, 16, 1.20),
    ]

    def handler(request: httpx.Request):
        return httpx.Response(200, json=raw_products)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    model = ScriptedModel(
        [
            [
                ResponseFunctionToolCall(
                    type="function_call",
                    call_id="call_search_2",
                    name="search_products",
                    arguments='{"max_price":10000,"min_memory_gb":16}',
                    status="completed",
                )
            ]
        ]
    )
    # Build a minimal Plan object through PlanEngine model without starting a Plan workflow.
    from agent_service.models.plan import PurchasePlan

    now = "2026-12-30T00:00:00Z"
    plan = PurchasePlan(
        plan_id="purchase_plan_rec_0001",
        conversation_id="conv-rec-0001",
        user_id="user-aaaa-1111",
        status="running",
        goal="测试",
        category="laptop",
        spec_version=spec.version,
        created_at=now,
        updated_at=now,
    )
    trace, eligible = asyncio.run(
        spec_recommendation.create_recommendation_trace(
            plan=plan, spec=spec, settings=settings, model=model
        )
    )

    assert len(trace.raw_candidates) == 3
    assert len(eligible) == 3
    assert trace.business_params == {
        "category": "laptop",
        "max_price": 10000,
        "min_memory_gb": 16,
    }
    output = (
        "**最终推荐**\n"
        "1. [NB-XP14] 星河 Pro 14：轻便且 32GB 内存。主要取舍：游戏性能一般。\n"
        "2. [NB-B26] 极光 Studio 16：RTX 5070 与 32GB 内存兼顾开发游戏。主要取舍：较重。\n"
    )
    completed = spec_recommendation.finalize_recommendation(
        trace=trace, spec=spec, output=output, settings=settings
    )
    assert completed.status == "completed"
    assert [item.sku for item in completed.final_recommendations] == ["NB-XP14", "NB-B26"]
    assert completed.final_recommendations[0].rank == 1
    assert completed.final_recommendations[0].reason
    assert "游戏性能一般" in completed.final_recommendations[0].tradeoffs
    stored = recommendation_repository.list_runs(
        settings.session_db_path, "conv-rec-0001", "user-aaaa-1111"
    )
    assert len(stored) == 1
    assert stored[0].raw_candidates[0].sku == "NB-XP14"
    assert stored[0].final_recommendations[0].sku == "NB-XP14"

    invalid_trace = trace.model_copy(
        update={
            "eligible_candidates": [eligible[0]],
            "raw_candidates": [
                eligible[0],
                PlanCandidate.model_validate(
                    {**product("NB-BAD", "违规商品", 12000, 8, 3.0)}
                ),
            ],
        }
    )
    items, notes = spec_recommendation.parse_final_recommendations(
        output + "3. [NB-BAD] 违规商品：推荐。", invalid_trace, spec
    )
    assert all(item.sku != "NB-BAD" for item in items)
    assert any("不合格候选" in note for note in notes)
