"""Answers with the online model when it can, and with the local model when it cannot."""

from ai_tutor.llm.providers.hybrid.chat import HybridChatModel, HybridSettings, create_chat_model

__all__ = ["HybridChatModel", "HybridSettings", "create_chat_model"]
