from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_service.models.spec import SpecGap

PlanStatus = Literal["running", "waiting_user", "completed", "failed", "cancelled"]
PlanStepStatus = Literal[
    "pending",
    "running",
    "completed",
    "failed",
    "skipped",
    "waiting_user",
    "invalidated",
]


class PlanSuccessCriterion(BaseModel):
    id: str
    text: str
    passed: bool = False


class PlanContextRef(BaseModel):
    status: Literal["pending", "ready", "empty", "failed", "stale"] = "pending"
    cache_key: str | None = None
    fetched_at: str | None = None
    expires_at: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class PlanStep(BaseModel):
    id: str
    action: str
    depends_on: list[str] = Field(default_factory=list)
    status: PlanStepStatus = "pending"
    input_fingerprint: str | None = None
    output_ref: str | None = None
    attempts: int = 0
    error: str | None = None
    updated_at: str | None = None


class PlanCheckpoint(BaseModel):
    id: str
    text: str
    status: Literal["passed", "failed", "unknown"] = "unknown"
    blocking: bool = True
    evidence: str = ""


class PlanCorrection(BaseModel):
    code: str
    trigger: str
    action: str
    resolved: bool = False
    created_at: str


class PlanChoice(BaseModel):
    selected_action: str = "update_spec"
    allowed_actions: list[str] = Field(default_factory=lambda: ["update_spec"])
    reason: str = ""


class PlanCandidate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sku: str
    name: str
    brand: str = ""
    category: str = ""
    price: int = 0
    stock: int = 0
    color: str = ""
    memory_size: str = ""
    screen_size: str = ""
    network: str = ""
    memory_gb: int = 0
    gpu: str = ""
    cpu: str = ""
    storage: str = ""
    screen_inches: float = 0
    weight_kg: float = 0
    battery_hours: float = 0
    use_cases: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class PlanRecommendation(BaseModel):
    primary_sku: str
    alternative_skus: list[str] = Field(default_factory=list)
    rationale: str = ""


class RecommendationItem(BaseModel):
    rank: int = Field(ge=1)
    sku: str
    name: str
    reason: str = ""
    tradeoffs: str = ""


class RecommendationTrace(BaseModel):
    run_id: str
    plan_id: str
    conversation_id: str
    user_id: str
    spec_version: int
    status: Literal["searching", "candidates_ready", "completed", "failed"]
    generated_arguments: dict[str, Any] = Field(default_factory=dict)
    validated_arguments: dict[str, Any] = Field(default_factory=dict)
    business_params: dict[str, Any] = Field(default_factory=dict)
    validation_notes: list[str] = Field(default_factory=list)
    raw_candidates: list[PlanCandidate] = Field(default_factory=list)
    eligible_candidates: list[PlanCandidate] = Field(default_factory=list)
    final_recommendations: list[RecommendationItem] = Field(default_factory=list)
    recommendation_text: str = ""
    error: str | None = None
    created_at: str
    updated_at: str


class PurchasePlan(BaseModel):
    plan_id: str
    conversation_id: str
    user_id: str
    status: PlanStatus = "running"
    version: int = 1
    goal: str
    category: str | None = None
    success_criteria: list[PlanSuccessCriterion] = Field(default_factory=list)
    spec_version: int = 0
    context_refs: dict[str, PlanContextRef] = Field(default_factory=dict)
    choice: PlanChoice = Field(default_factory=PlanChoice)
    steps: list[PlanStep] = Field(default_factory=list)
    checkpoints: list[PlanCheckpoint] = Field(default_factory=list)
    corrections: list[PlanCorrection] = Field(default_factory=list)
    gaps: list[SpecGap] = Field(default_factory=list)
    questions: list[SpecGap] = Field(default_factory=list)
    candidates: list[PlanCandidate] = Field(default_factory=list)
    recommendation: PlanRecommendation | None = None
    recommendation_trace: RecommendationTrace | None = None
    current_step: str = "step_01"
    created_at: str
    updated_at: str


class PlanContextSnapshot(BaseModel):
    cache_key: str
    plan_id: str
    user_id: str
    source: str
    status: Literal["ready", "empty", "failed"]
    payload: Any = None
    error: str | None = None
    fetched_at: str
    expires_at: str
