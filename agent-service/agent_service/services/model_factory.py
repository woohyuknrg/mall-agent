from agents import Model, OpenAIChatCompletionsModel, OpenAIResponsesModel
from openai import AsyncOpenAI

from agent_service.core.config import Settings


def build_model(settings: Settings, client: AsyncOpenAI) -> Model:
    if settings.wire_api == "responses":
        return OpenAIResponsesModel(model=settings.openai_model, openai_client=client)
    return OpenAIChatCompletionsModel(model=settings.openai_model, openai_client=client)
