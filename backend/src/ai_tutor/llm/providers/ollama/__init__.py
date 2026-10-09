"""ChatModel over Ollama's HTTP API. Ollama runs as its own process (`ollama serve`)."""

from ai_tutor.llm.providers.ollama.chat import OllamaChatModel, OllamaSettings, create_chat_model

__all__ = ["OllamaChatModel", "OllamaSettings", "create_chat_model"]
