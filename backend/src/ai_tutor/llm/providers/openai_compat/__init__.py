"""ChatModel over an OpenAI-compatible /chat/completions API, streamed as server-sent events."""

from ai_tutor.llm.providers.openai_compat.chat import (
    OpenAICompatChatModel,
    OpenAICompatSettings,
    create_chat_model,
)

__all__ = ["OpenAICompatChatModel", "OpenAICompatSettings", "create_chat_model"]
