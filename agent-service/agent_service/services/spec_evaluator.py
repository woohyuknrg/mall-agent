from __future__ import annotations

import math
from typing import Any

from agent_service.models.spec import (
    AttributeConstraint,
    ProcurementSpec,
    SpecAttribute,
    normalize_use_case,
)


def budget_query_bounds(spec: ProcurementSpec | None) -> tuple[int | None, int | None]:
    """Return integer-yuan bounds for the current integer-priced mall catalog."""
    if (
        spec is None
        or spec.budget.kind == "unspecified"
        or spec.budget.constraint != "hard"
        or spec.budget.origin != "confirmed"
    ):
        return None, None
    lower = math.ceil(spec.budget.min) if spec.budget.min is not None else None
    upper = math.floor(spec.budget.max) if spec.budget.max is not None else None
    return lower, upper


def _normalize_gpu(value: str) -> str:
    normalized = value.lower().replace("独立显卡", "独显").replace("集成显卡", "集显")
    normalized = normalized.replace("核显", "集显")
    return " ".join(normalized.split())


def _constraint_matches(product: dict[str, Any], constraint: AttributeConstraint) -> bool:
    actual = product.get(constraint.key)
    if actual is None:
        return False
    if constraint.key == "gpu":
        actual_text = _normalize_gpu(str(actual))
        wanted = _normalize_gpu(str(constraint.value))
        return wanted in actual_text if constraint.operator == "contains" else actual_text == wanted
    try:
        actual_number = float(actual)
        wanted_number = float(constraint.value)
    except (TypeError, ValueError):
        return False
    if constraint.operator == ">=":
        return actual_number >= wanted_number
    if constraint.operator == "<=":
        return actual_number <= wanted_number
    return actual_number == wanted_number


def _product_use_cases(product: dict[str, Any]) -> set[str]:
    canonical: set[str] = set()
    for raw in product.get("use_cases", []):
        if not isinstance(raw, str):
            continue
        try:
            canonical.add(normalize_use_case(raw))
        except ValueError:
            continue
    return canonical


def _category_matches(product: dict[str, Any], category: str) -> bool:
    normalized = category.strip().lower()
    laptop_aliases = {"laptop", "笔记本", "笔记本电脑", "电脑"}
    if normalized in laptop_aliases:
        return product.get("category", "laptop") == "laptop"
    return str(product.get("category", "")).strip().lower() == normalized


def _spec_attribute_matches(product: dict[str, Any], attribute: SpecAttribute) -> bool:
    actual = product.get(attribute.key)
    if actual is None or attribute.value is None:
        return False
    if attribute.value_type == "number":
        try:
            return float(actual) == float(attribute.value)
        except (TypeError, ValueError):
            return False
    return str(actual).strip().casefold() == str(attribute.value).strip().casefold()


def _passes_hard_constraints(product: dict[str, Any], spec: ProcurementSpec) -> bool:
    if spec.category and not _category_matches(product, spec.category):
        return False
    if spec.quantity is not None and int(product.get("stock", 0)) < spec.quantity:
        return False
    price = product.get("price")
    if not isinstance(price, (int, float)):
        return False
    if (
        spec.budget.kind != "unspecified"
        and spec.budget.constraint == "hard"
        and spec.budget.origin == "confirmed"
    ):
        if spec.budget.min is not None and price < spec.budget.min:
            return False
        if spec.budget.max is not None and price > spec.budget.max:
            return False

    brand = str(product.get("brand", "")).strip().lower()
    preferences = spec.brand_preferences
    include = {item.strip().lower() for item in preferences.include}
    exclude = {item.strip().lower() for item in preferences.exclude}
    if preferences.origin == "confirmed" and preferences.mode == "strict" and brand not in include:
        return False
    if preferences.origin == "confirmed" and brand in exclude:
        return False

    product_cases = _product_use_cases(product)
    for requirement in spec.use_cases:
        if (
            requirement.origin == "confirmed"
            and requirement.constraint == "hard"
            and requirement.name not in product_cases
        ):
            return False

    for attribute in spec.attributes:
        if (
            attribute.value is not None
            and attribute.origin == "confirmed"
            and attribute.constraint == "hard"
            and not _spec_attribute_matches(product, attribute)
        ):
            return False

    for constraint in spec.hard_constraints:
        if constraint.origin == "confirmed" and not _constraint_matches(product, constraint):
            return False
    return True


def _score_product(product: dict[str, Any], spec: ProcurementSpec) -> float:
    score = 0.0
    price = float(product.get("price", 0))
    budget = spec.budget
    if budget.kind == "around" and budget.reference:
        distance = abs(price - budget.reference) / max(budget.reference, 1)
        score += max(-1.0, 1.0 - distance) * 4
    elif budget.kind == "max" and budget.max:
        score += max(0.0, 1.0 - price / budget.max) * 0.5
    elif budget.kind == "range" and budget.min is not None and budget.max is not None:
        midpoint = (budget.min + budget.max) / 2
        distance = abs(price - midpoint) / max(midpoint, 1)
        score += max(0.0, 1.0 - distance) * 0.5

    product_cases = _product_use_cases(product)
    for requirement in spec.use_cases:
        if requirement.name in product_cases:
            score += 2.0 if requirement.priority == "primary" else 1.0

    brand = str(product.get("brand", "")).strip().lower()
    include = {item.strip().lower() for item in spec.brand_preferences.include}
    if spec.brand_preferences.mode == "preferred" and brand in include:
        score += 5.0

    for attribute in spec.attributes:
        if (
            attribute.value is not None
            and attribute.constraint == "soft"
            and _spec_attribute_matches(product, attribute)
        ):
            score += 2.5 if attribute.origin == "confirmed" else 1.0

    weights = {"high": 3.0, "medium": 2.0, "low": 1.0}
    for preference in spec.soft_preferences:
        if _constraint_matches(product, preference):
            factor = weights[preference.priority]
            if preference.origin == "inferred":
                factor *= 0.5
            score += factor
    return score


def filter_and_rank_products(
    products: list[dict[str, Any]],
    spec: ProcurementSpec | None,
    *,
    fallback_use_case: str = "",
) -> list[dict[str, Any]]:
    candidates = list(products)
    if fallback_use_case.strip() and (spec is None or not spec.use_cases):
        needle = fallback_use_case.strip().lower()
        candidates = [
            product
            for product in candidates
            if needle
            in " ".join(
                [
                    str(product.get("summary", "")),
                    *[str(item) for item in product.get("use_cases", [])],
                ]
            ).lower()
        ]
    if spec is None:
        return candidates
    eligible = [product for product in candidates if _passes_hard_constraints(product, spec)]
    return sorted(eligible, key=lambda product: -_score_product(product, spec))
