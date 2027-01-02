from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from agent_service.models.plan import PurchasePlan
from agent_service.models.spec import ProcurementSpec, UseCaseName

CONVERSATION_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4_000)
    conversation_id: str | None = Field(
        default=None,
        pattern=CONVERSATION_ID_PATTERN,
        description="由 agent-service 返回的会话 ID，用于延续多轮上下文",
    )

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message 不能为空")
        return normalized


class ChatResponse(BaseModel):
    conversation_id: str
    title: str
    output: str
    tools_used: list[str] = Field(default_factory=list)
    model: str
    spec: ProcurementSpec
    plan: PurchasePlan | None = None


class OrderPreview(BaseModel):
    expires_at: int
    draft_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    sku: str
    name: str
    quantity: int = Field(ge=1)
    price: int = Field(ge=0)


class ConfirmOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    draft_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    confirmed: StrictBool


class ConfirmedOrder(BaseModel):
    order_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    draft_id: str
    name: str
    sku: str
    price: int
    quantity: int
    total: int
    status: Literal["pending", "paid"]


class ToolStep(BaseModel):
    id: int
    tool: str
    status: Literal["running", "completed", "failed"]
    text: str
    order_preview: OrderPreview | None = None


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    steps: list[ToolStep] = Field(default_factory=list)


class ConversationResponse(BaseModel):
    conversation_id: str
    title: str
    messages: list[ConversationMessage]
    spec: ProcurementSpec | None = None
    plan: PurchasePlan | None = None


class PlanSpecChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_budget: float | None = Field(default=None, ge=0)
    min_memory_gb: float | None = Field(default=None, ge=0)
    use_cases: list[UseCaseName] | None = None


class PlanSpecUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_plan_version: int = Field(ge=1)
    base_spec_version: int = Field(ge=1)
    changes: PlanSpecChanges


class PlanStateResponse(BaseModel):
    plan: PurchasePlan
    spec: ProcurementSpec


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    preview: str
    created_at: str
    updated_at: str


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]


class RenameConversationRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("title 不能为空")
        return normalized
