from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SpecOrigin = Literal["confirmed", "inferred", "missing"]
ConstraintStrength = Literal["hard", "soft", "unknown"]
UseCaseName = Literal[
    "development",
    "video_editing",
    "gaming",
    "office",
    "commute",
    "study",
    "rendering",
    "photography",
]
AttributeKey = Literal["memory_gb", "gpu", "screen_inches", "weight_kg", "battery_hours"]
AttributeOperator = Literal[">=", "<=", "==", "contains"]

_USE_CASE_ALIASES: dict[str, UseCaseName] = {
    "development": "development",
    "coding": "development",
    "programming": "development",
    "开发": "development",
    "编程": "development",
    "写代码": "development",
    "video_editing": "video_editing",
    "video editing": "video_editing",
    "视频剪辑": "video_editing",
    "剪辑": "video_editing",
    "剪视频": "video_editing",
    "gaming": "gaming",
    "game": "gaming",
    "游戏": "gaming",
    "玩游戏": "gaming",
    "大型游戏": "gaming",
    "office": "office",
    "办公": "office",
    "commute": "commute",
    "通勤": "commute",
    "study": "study",
    "学习": "study",
    "rendering": "rendering",
    "渲染": "rendering",
    "photography": "photography",
    "photo": "photography",
    "拍照": "photography",
    "摄影": "photography",
    "摄像": "photography",
}


def normalize_use_case(value: str) -> UseCaseName:
    normalized = value.strip().lower()
    canonical = _USE_CASE_ALIASES.get(normalized)
    if canonical is None:
        raise ValueError(f"不支持的使用场景: {value!r}")
    return canonical


class BudgetPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["around", "range", "max", "min"]
    reference: float | None = Field(default=None, ge=0)
    min: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, ge=0)
    origin: Literal["confirmed", "inferred"] = "confirmed"
    source_text: str = Field(default="", max_length=500)


class BudgetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["around", "range", "max", "min", "unspecified"] = "unspecified"
    currency: str = "CNY"
    reference: float | None = None
    min: float | None = None
    max: float | None = None
    constraint: ConstraintStrength = "unknown"
    origin: SpecOrigin = "missing"
    source_turn: int | None = None
    source_text: str = ""


class UseCaseRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: UseCaseName
    priority: Literal["primary", "secondary"] = "secondary"
    constraint: Literal["hard", "soft"] = "soft"
    origin: Literal["confirmed", "inferred"] = "confirmed"
    source_turn: int | None = None
    source_text: str = Field(default="", max_length=500)

    @field_validator("name", mode="before")
    @classmethod
    def canonicalize_name(cls, value: object) -> UseCaseName:
        if not isinstance(value, str):
            raise ValueError("使用场景必须是字符串")  # noqa: TRY004
        return normalize_use_case(value)


class BrandPreferencePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    mode: Literal["strict", "preferred", "excluded", "any"] = "any"
    origin: Literal["confirmed", "inferred"] = "confirmed"
    source_text: str = Field(default="", max_length=500)

    @field_validator("include", "exclude")
    @classmethod
    def clean_brands(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            brand = " ".join(value.split())[:40]
            if brand and brand not in cleaned:
                cleaned.append(brand)
        return cleaned

    @model_validator(mode="after")
    def validate_mode(self) -> BrandPreferencePatch:
        if self.mode in {"strict", "preferred"} and not self.include:
            raise ValueError("strict 或 preferred 模式需要至少一个 include 品牌")
        if self.mode == "excluded" and not self.exclude:
            raise ValueError("excluded 模式需要至少一个 exclude 品牌")
        if self.mode == "any" and (self.include or self.exclude):
            raise ValueError("any 模式不能同时包含品牌包含或排除项")
        return self


class BrandPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    mode: Literal["strict", "preferred", "excluded", "any"] = "any"
    origin: SpecOrigin = "missing"
    source_turn: int | None = None
    source_text: str = ""


class AttributeConstraint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: AttributeKey
    operator: AttributeOperator
    value: float | str
    priority: Literal["high", "medium", "low"] = "medium"
    constraint: Literal["hard", "soft"] = "soft"
    origin: Literal["confirmed", "inferred"] = "confirmed"
    source_turn: int | None = None
    source_text: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def validate_value(self) -> AttributeConstraint:
        if self.key == "gpu":
            if not isinstance(self.value, str) or not self.value.strip():
                raise ValueError("gpu 约束值必须是非空字符串")
            if self.operator not in {"contains", "=="}:
                raise ValueError("gpu 只支持 contains 或 ==")
            self.value = " ".join(self.value.split())[:80]
            return self

        if self.operator == "contains":
            raise ValueError("数值属性不支持 contains")
        if isinstance(self.value, bool):
            raise ValueError("数值约束不能是布尔值")  # noqa: TRY004
        try:
            numeric = float(self.value)
        except (TypeError, ValueError) as exc:
            raise ValueError("数值属性需要数字约束值") from exc
        if numeric < 0:
            raise ValueError("数值约束不能为负数")
        self.value = numeric
        return self


class SpecFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Any = None
    status: Literal["confirmed", "pending_confirmation", "unknown", "conflict"] = "unknown"
    source: str = "system"
    evidence: str = ""
    updated_at: str


class FactsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replacement_reason: str | None = Field(default=None, max_length=500)
    pain_points: list[str] | None = None
    old_device_model: str | None = Field(default=None, max_length=120)
    old_device_specs: str | None = Field(default=None, max_length=300)
    portability: Literal["daily_commute", "occasional", "stationary", "not_needed"] | None = None
    memory_priority: Literal["high", "normal", "not_needed"] | None = None
    evidence: str = Field(default="", max_length=500)


class SpecGap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    label: str
    priority: Literal["P0", "P1", "P2"]
    blocking: bool = True
    resolution: Literal[
        "ask_user",
        "query_orders",
        "query_browsing",
        "query_cart",
        "reuse_cache",
        "model_infer_then_confirm",
    ] = "ask_user"
    reason: str = ""
    question_hint: str = ""


class SpecConflict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    existing: Any = None
    incoming: Any = None
    status: Literal["open", "resolved_by_user"] = "open"
    resolution: str = ""


class SpecAttributeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=64)
    value: str | float
    constraint: Literal["hard", "soft"] = "hard"
    origin: Literal["confirmed", "inferred"] = "confirmed"
    source_text: str = Field(default="", max_length=500)


class SpecAttribute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    value_type: Literal["enum", "number", "text"] = "enum"
    options: list[str] = Field(default_factory=list)
    required: bool = False
    unit: str | None = None
    value: str | float | None = None
    constraint: ConstraintStrength = "unknown"
    origin: SpecOrigin = "missing"
    source_turn: int | None = None
    source_text: str = ""


class SpecTurnPatch(BaseModel):
    """本轮消息提取出的增量；null 表示沿用上一版对应字段。"""

    model_config = ConfigDict(extra="forbid")

    category: str | None = Field(default=None, min_length=1, max_length=40)
    quantity: int | None = Field(default=None, ge=1, le=99)
    budget: BudgetPatch | None = None
    use_cases: list[UseCaseRequirement] | None = None
    brand_preferences: BrandPreferencePatch | None = None
    attributes: list[SpecAttributeDraft] | None = None
    facts: FactsPatch | None = None
    hard_constraints: list[AttributeConstraint] | None = None
    soft_preferences: list[AttributeConstraint] | None = None


class ProcurementSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec_id: str = Field(pattern=r"^spec_[a-f0-9]{32}$")
    conversation_id: str
    version: int = Field(ge=1)
    turn: int = Field(ge=1)
    category: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=99)
    budget: BudgetSpec = Field(default_factory=BudgetSpec)
    use_cases: list[UseCaseRequirement] = Field(default_factory=list)
    brand_preferences: BrandPreference = Field(default_factory=BrandPreference)
    attributes: list[SpecAttribute] = Field(default_factory=list)
    facts: dict[str, SpecFact] = Field(default_factory=dict)
    gaps: list[SpecGap] = Field(default_factory=list)
    conflicts: list[SpecConflict] = Field(default_factory=list)
    hard_constraints: list[AttributeConstraint] = Field(default_factory=list)
    soft_preferences: list[AttributeConstraint] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    updated_at: str
