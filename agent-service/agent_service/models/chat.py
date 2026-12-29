from typing import Literal

from pydantic import BaseModel, Field, field_validator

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


class ToolStep(BaseModel):
    id: int
    tool: str
    status: Literal["running", "completed", "failed"]
    text: str


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    steps: list[ToolStep] = Field(default_factory=list)


class ConversationResponse(BaseModel):
    conversation_id: str
    title: str
    messages: list[ConversationMessage]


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
