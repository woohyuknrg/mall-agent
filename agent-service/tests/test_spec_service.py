import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agent_service.core.config import load_settings
from agent_service.models.category import (
    CategoryAttributeDefinition,
    CategoryAttributesResponse,
    CategoryDecision,
    CategorySummary,
)
from agent_service.models.spec import (
    AttributeConstraint,
    BrandPreferencePatch,
    BudgetPatch,
    SpecAttributeDraft,
    SpecTurnPatch,
    UseCaseRequirement,
)
from agent_service.repositories import spec_repository
from agent_service.services import category_service, spec_service
from agent_service.services.spec_evaluator import budget_query_bounds, filter_and_rank_products
from agent_service.services.spec_service import (
    _parse_patch,
    apply_spec_patch,
)


def test_around_budget_uses_closed_percent_band() -> None:
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(budget=BudgetPatch(kind="around", reference=100, source_text="100 左右")),
        conversation_id="conv-spec-0001",
        message="预算 100 左右",
    )

    assert spec.version == 1
    assert spec.turn == 1
    assert spec.budget.kind == "around"
    assert spec.budget.reference == 100
    assert spec.budget.min == 80
    assert spec.budget.max == 105
    assert spec.budget.constraint == "hard"
    assert spec.budget.origin == "confirmed"
    assert spec.budget.source_turn == 1
    assert "budget" not in spec.missing
    assert {"category", "use_cases", "brand_preferences"} <= set(spec.missing)

    fractional = apply_spec_patch(
        None,
        SpecTurnPatch(budget=BudgetPatch(kind="around", reference=99)),
        conversation_id="conv-spec-0002",
        message="99 左右",
    )
    assert fractional.budget.min == 79.2
    assert fractional.budget.max == 103.95
    assert budget_query_bounds(fractional) == (80, 103)


def test_next_turn_preserves_unmentioned_fields_and_overrides_budget() -> None:
    first = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="around", reference=100),
            use_cases=[
                UseCaseRequirement(
                    name="development", priority="primary", constraint="hard"
                )
            ],
            brand_preferences=BrandPreferencePatch(mode="preferred", include=["联想"]),
            soft_preferences=[
                AttributeConstraint(
                    key="memory_gb",
                    operator=">=",
                    value=32,
                    priority="high",
                    constraint="soft",
                )
            ],
        ),
        conversation_id="conv-spec-0003",
        message="100 左右，主要开发，优先联想，最好 32GB",
    )

    second = apply_spec_patch(
        first,
        SpecTurnPatch(budget=BudgetPatch(kind="around", reference=120)),
        conversation_id="conv-spec-0003",
        message="预算改成 120 左右",
    )

    assert second.spec_id == first.spec_id
    assert second.version == 2
    assert second.turn == 2
    assert second.budget.reference == 120
    assert second.budget.min == 96
    assert second.budget.max == 126
    assert second.use_cases == first.use_cases
    assert second.brand_preferences == first.brand_preferences
    assert second.soft_preferences == first.soft_preferences


def test_inferred_requirements_are_not_promoted_to_hard_constraints() -> None:
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(
            budget=BudgetPatch(kind="around", reference=100, origin="inferred"),
            use_cases=[
                UseCaseRequirement(
                    name="gaming",
                    priority="secondary",
                    constraint="hard",
                    origin="inferred",
                )
            ],
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb",
                    operator=">=",
                    value=32,
                    constraint="hard",
                    origin="inferred",
                )
            ],
        ),
        conversation_id="conv-spec-0004",
        message="可能玩点游戏",
    )

    assert spec.budget.constraint == "soft"
    assert spec.use_cases[0].constraint == "soft"
    assert spec.hard_constraints == []
    assert len(spec.soft_preferences) == 1
    assert spec.soft_preferences[0].constraint == "soft"


def test_extractor_parser_accepts_fenced_json_only_patch() -> None:
    patch = _parse_patch(
        '```json\n{"budget":{"kind":"around","reference":100,"source_text":"100左右"}}\n```'
    )
    assert patch.budget is not None
    assert patch.budget.kind == "around"
    assert patch.budget.reference == 100
    assert patch.brand_preferences is None


def test_extractor_runner_retries_invalid_json_and_returns_validated_patch(
    tmp_path: Path, monkeypatch
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        "model:\n  name: demo\n  base_url: https://llm.example.com/v1\n",
        encoding="utf-8",
    )
    settings = load_settings(
        config,
        environ={"OPENAI_API_KEY": "test-key"},
        dotenv_path=None,
    )
    run = AsyncMock(
        side_effect=[
            SimpleNamespace(final_output="不是 JSON"),
            SimpleNamespace(
                final_output='{"budget":{"kind":"around","reference":100}}'
            ),
        ]
    )
    monkeypatch.setattr(spec_service.Runner, "run", run)

    patch = asyncio.run(spec_service.extract_spec_patch(None, "预算 100 左右", settings))

    assert patch.budget is not None
    assert patch.budget.kind == "around"
    assert patch.budget.reference == 100
    assert run.await_count == 2
    first_agent = run.await_args_list[0].args[0]
    assert first_agent.name == "Procurement SPEC Extractor"
    assert "采购 SPEC 提取器" in first_agent.instructions
    assert "上一轮 SPEC 快照" in run.await_args_list[0].args[1]
    assert "上一次输出未通过校验" in run.await_args_list[1].args[1]


def test_category_classifier_uses_agent_runner_and_preserves_implicit_category(
    tmp_path: Path, monkeypatch
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        "model:\n  name: demo\n  base_url: https://llm.example.com/v1\n",
        encoding="utf-8",
    )
    settings = load_settings(config, environ={"OPENAI_API_KEY": "test-key"}, dotenv_path=None)
    previous = apply_spec_patch(
        None,
        SpecTurnPatch(category="laptop"),
        conversation_id="conv-category-model-0001",
        message="想买电脑",
    )
    categories = [
        CategorySummary(id="phone", name="手机", aliases=["手机"]),
        CategorySummary(id="laptop", name="电脑", aliases=["电脑", "笔记本"]),
    ]
    run = AsyncMock(
        side_effect=[
            SimpleNamespace(final_output='{"category":null,"explicit":false}'),
            SimpleNamespace(final_output='{"category":null,"explicit":true}'),
        ]
    )
    monkeypatch.setattr(spec_service.Runner, "run", run)

    preserved = asyncio.run(
        spec_service.determine_category(previous, "预算改成 8000 以内", categories, settings)
    )
    unsupported = asyncio.run(
        spec_service.determine_category(previous, "想买空调", categories, settings)
    )

    assert preserved.category == "laptop"
    assert preserved.explicit is False
    assert unsupported.category is None
    assert unsupported.explicit is True
    assert run.await_count == 2
    first_agent = run.await_args_list[0].args[0]
    assert first_agent.name == "Category Classifier"
    assert "可用类目" in run.await_args_list[0].args[1]


def test_repository_keeps_each_version_and_rejects_stale_version(tmp_path: Path) -> None:
    first = apply_spec_patch(
        None,
        SpecTurnPatch(budget=BudgetPatch(kind="max", max=10000)),
        conversation_id="conv-repo-0001",
        message="10000 以内",
    )
    saved = spec_repository.save_spec_snapshot(
        tmp_path / "spec.sqlite3",
        user_id="user-aaaa-1111",
        snapshot=first,
        source_message="10000 以内",
    )
    second = apply_spec_patch(
        saved,
        SpecTurnPatch(brand_preferences=BrandPreferencePatch(mode="preferred", include=["极光"])),
        conversation_id="conv-repo-0001",
        message="优先极光",
    )
    spec_repository.save_spec_snapshot(
        tmp_path / "spec.sqlite3",
        user_id="user-aaaa-1111",
        snapshot=second,
        source_message="优先极光",
    )

    snapshots = spec_repository.list_spec_snapshots(
        tmp_path / "spec.sqlite3", "conv-repo-0001", "user-aaaa-1111"
    )
    assert [snapshot.version for snapshot in snapshots] == [1, 2]
    assert snapshots[1].budget.max == 10000
    assert snapshots[1].brand_preferences.include == ["极光"]

    with pytest.raises(spec_repository.SpecVersionConflictError):
        spec_repository.save_spec_snapshot(
            tmp_path / "spec.sqlite3",
            user_id="user-aaaa-1111",
            snapshot=apply_spec_patch(
                None,
                SpecTurnPatch(category="laptop"),
                conversation_id="conv-repo-0001",
                message="旧快照",
            ),
            source_message="旧快照",
        )


def _product(
    sku: str,
    brand: str,
    price: int,
    use_cases: list[str],
    memory_gb: int,
    weight_kg: float,
) -> dict:
    return {
        "sku": sku,
        "brand": brand,
        "price": price,
        "stock": 4,
        "use_cases": use_cases,
        "memory_gb": memory_gb,
        "weight_kg": weight_kg,
        "summary": "",
        "highlights": [],
    }


def test_spec_filters_hard_constraints_and_ranks_soft_preferences() -> None:
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            budget=BudgetPatch(kind="around", reference=9000),
            use_cases=[
                UseCaseRequirement(
                    name="development", priority="primary", constraint="hard"
                ),
                UseCaseRequirement(name="gaming", priority="secondary", constraint="soft"),
            ],
            brand_preferences=BrandPreferencePatch(mode="preferred", include=["星河"]),
            hard_constraints=[
                AttributeConstraint(
                    key="weight_kg",
                    operator="<=",
                    value=2.0,
                    constraint="hard",
                )
            ],
            soft_preferences=[
                AttributeConstraint(
                    key="memory_gb",
                    operator=">=",
                    value=32,
                    priority="high",
                    constraint="soft",
                )
            ],
        ),
        conversation_id="conv-rank-0001",
        message="9000 左右，主要开发，优先星河，最好 32GB，重量不超过 2kg",
    )
    products = [
        _product("NB-B26", "极光", 9199, ["开发", "游戏"], 32, 1.95),
        _product("NB-XP14", "星河", 8699, ["开发", "办公"], 32, 1.38),
        _product("NB-FG15", "峰岚", 9999, ["开发", "游戏"], 32, 2.35),
        _product("NB-AIR13", "云帆", 6299, ["开发", "办公"], 16, 1.16),
        _product("NB-HEAVY", "星河", 8999, ["开发"], 32, 2.2),
    ]

    ranked = filter_and_rank_products(products, spec)

    assert [item["sku"] for item in ranked] == ["NB-XP14", "NB-B26"]

    strict = apply_spec_patch(
        spec,
        SpecTurnPatch(
            brand_preferences=BrandPreferencePatch(mode="strict", include=["星河"])
        ),
        conversation_id="conv-rank-0001",
        message="只要星河",
    )
    assert [item["sku"] for item in filter_and_rank_products(products, strict)] == ["NB-XP14"]


def test_spec_filters_unsupported_category_and_insufficient_stock() -> None:
    base = _product("NB-B26", "极光", 9199, ["开发"], 32, 1.95)
    phone_spec = apply_spec_patch(
        None,
        SpecTurnPatch(category="phone"),
        conversation_id="conv-category-0001",
        message="想买手机",
    )
    assert filter_and_rank_products([base], phone_spec) == []

    quantity_spec = apply_spec_patch(
        None,
        SpecTurnPatch(category="laptop", quantity=5),
        conversation_id="conv-quantity-0001",
        message="买 5 台笔记本",
    )
    assert filter_and_rank_products([{**base, "stock": 4}], quantity_spec) == []
    assert filter_and_rank_products([{**base, "stock": 5}], quantity_spec)[0]["sku"] == "NB-B26"


PHONE_ATTRIBUTES = [
    CategoryAttributeDefinition(
        key="color",
        label="颜色",
        options=["土豪金", "银色", "黑色", "蓝色"],
    ),
    CategoryAttributeDefinition(
        key="memory_size",
        label="存储容量",
        options=["128GB", "256GB", "512GB", "1TB"],
        required=True,
    ),
]
LAPTOP_ATTRIBUTES = [
    CategoryAttributeDefinition(
        key="color",
        label="颜色",
        options=["深空灰", "银色", "黑色"],
    ),
    CategoryAttributeDefinition(
        key="memory_size",
        label="内存容量",
        options=["16GB", "32GB", "64GB"],
    ),
]


def test_update_specification_classifies_category_recalls_attributes_and_saves_values(
    tmp_path: Path, monkeypatch
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        f"""
model:
  name: demo
  base_url: https://llm.example.com/v1
runtime:
  session_db_path: {tmp_path / 'spec.sqlite3'}
""".strip(),
        encoding="utf-8",
    )
    settings = load_settings(config, environ={"OPENAI_API_KEY": "test-key"}, dotenv_path=None)
    calls: dict[str, object] = {}

    async def list_categories(current_settings):
        return [CategorySummary(id="phone", name="手机", aliases=["手机"]), CategorySummary(
            id="laptop", name="电脑", aliases=["电脑", "笔记本"]
        )]

    async def determine(previous, message, categories, current_settings):
        calls["message"] = message
        return CategoryDecision(category="phone", explicit=True)

    async def get_attributes(category: str, current_settings):
        calls["category"] = category
        return CategoryAttributesResponse(
            category="phone",
            attributes=["color", "memory_size"],
            definitions=PHONE_ATTRIBUTES,
        )

    async def extract(
        previous, message, current_settings, *, category=None, category_attributes=None
    ):
        definitions = category_attributes or []
        calls["attribute_keys"] = [item.key for item in definitions]
        return SpecTurnPatch(
            category=category,
            budget=BudgetPatch(kind="max", max=9000),
            attributes=[
                SpecAttributeDraft(
                    key="color",
                    value="土豪金",
                    constraint="hard",
                    source_text="土豪金",
                )
            ],
        )

    monkeypatch.setattr(category_service, "list_categories", list_categories)
    monkeypatch.setattr(category_service, "get_category_attributes", get_attributes)
    monkeypatch.setattr(spec_service, "determine_category", determine)
    monkeypatch.setattr(spec_service, "extract_spec_patch", extract)

    saved = asyncio.run(
        spec_service.update_specification(
            conversation_id="conv-phone-0001",
            user_id="user-aaaa-1111",
            message="想买苹果手机，要土豪金，预算 9000 以内",
            settings=settings,
        )
    )

    assert calls["category"] == "phone"
    assert calls["attribute_keys"] == ["color", "memory_size"]
    assert saved.category == "phone"
    assert saved.budget.max == 9000
    assert [item.key for item in saved.attributes] == ["color", "memory_size"]
    color, memory = saved.attributes
    assert color.label == "颜色"
    assert color.value == "土豪金"
    assert color.constraint == "hard"
    assert color.origin == "confirmed"
    assert memory.label == "存储容量"
    assert memory.value is None
    assert memory.origin == "missing"
    stored = spec_repository.get_latest_spec(
        settings.session_db_path, "conv-phone-0001", "user-aaaa-1111"
    )
    assert stored is not None
    assert stored.attributes[0].value == "土豪金"


def test_category_attribute_values_must_belong_to_recalled_definitions() -> None:
    patch = SpecTurnPatch(
        attributes=[SpecAttributeDraft(key="color", value="荧光粉")]
    )

    with pytest.raises(ValueError, match="不在允许选项"):
        spec_service._validate_patch_attributes(patch, "phone", PHONE_ATTRIBUTES)
    with pytest.raises(ValueError, match="当前类目不支持"):
        spec_service._validate_patch_attributes(
            SpecTurnPatch(attributes=[SpecAttributeDraft(key="cpu", value="M4")]),
            "phone",
            PHONE_ATTRIBUTES,
        )
    with pytest.raises(ValueError, match="attributes 必须为 null"):
        spec_service._validate_patch_attributes(patch, None, [])


def test_switching_category_replaces_old_attributes_and_constraints() -> None:
    laptop = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="laptop",
            attributes=[SpecAttributeDraft(key="color", value="深空灰")],
            use_cases=[
                UseCaseRequirement(
                    name="development", priority="primary", constraint="hard"
                )
            ],
            hard_constraints=[
                AttributeConstraint(
                    key="memory_gb", operator=">=", value=32, constraint="hard"
                )
            ],
        ),
        conversation_id="conv-switch-0001",
        message="要深空灰的 32GB 笔记本",
        category_attributes=LAPTOP_ATTRIBUTES,
    )
    assert laptop.attributes[0].value == "深空灰"
    assert len(laptop.hard_constraints) == 1

    phone = apply_spec_patch(
        laptop,
        SpecTurnPatch(
            category="phone",
            attributes=[SpecAttributeDraft(key="color", value="土豪金")],
        ),
        conversation_id="conv-switch-0001",
        message="改看手机，要土豪金",
        category_attributes=PHONE_ATTRIBUTES,
    )

    assert phone.category == "phone"
    assert [item.key for item in phone.attributes] == ["color", "memory_size"]
    assert phone.attributes[0].value == "土豪金"
    assert phone.attributes[1].value is None
    assert phone.hard_constraints == []
    assert phone.use_cases == []


def test_collected_attributes_filter_and_rank_phone_variants() -> None:
    spec = apply_spec_patch(
        None,
        SpecTurnPatch(
            category="phone",
            brand_preferences=BrandPreferencePatch(mode="preferred", include=["苹果"]),
            attributes=[
                SpecAttributeDraft(key="color", value="土豪金", constraint="hard"),
                SpecAttributeDraft(key="memory_size", value="256GB", constraint="soft"),
            ],
        ),
        conversation_id="conv-phone-rank-0001",
        message="苹果手机要土豪金，最好 256GB",
        category_attributes=PHONE_ATTRIBUTES,
    )
    products = [
        {"sku": "PH-GOLD-256", "category": "phone", "brand": "苹果", "price": 7999,
         "stock": 10, "color": "土豪金", "memory_size": "256GB", "use_cases": ["拍照"]},
        {"sku": "PH-GOLD-512", "category": "phone", "brand": "苹果", "price": 8999,
         "stock": 10, "color": "土豪金", "memory_size": "512GB", "use_cases": ["拍照"]},
        {"sku": "PH-SILVER-256", "category": "phone", "brand": "苹果", "price": 7999,
         "stock": 10, "color": "银色", "memory_size": "256GB", "use_cases": ["拍照"]},
        {"sku": "PH-BLACK-256", "category": "phone", "brand": "华为", "price": 5499,
         "stock": 10, "color": "黑色", "memory_size": "256GB", "use_cases": ["拍照"]},
    ]

    ranked = filter_and_rank_products(products, spec)

    assert [item["sku"] for item in ranked] == ["PH-GOLD-256", "PH-GOLD-512"]
