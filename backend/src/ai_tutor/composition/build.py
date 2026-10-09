"""Turns a profile into running services: the only code that knows every component (07 §1)."""

import asyncio
from dataclasses import dataclass
from typing import Any

from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.telemetry import TurnLog
from ai_tutor.composition.rag import RagComponents, build_rag
from ai_tutor.llm import ChatModel
from ai_tutor.rag import KnowledgeBase
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.local import LocalKnowledgeBase, LocalSettings
from ai_tutor.tutor import (
    ContextSettings,
    GenerationSettings,
    PromptSettings,
    SessionService,
    TurnPolicy,
    TurnService,
)


@dataclass(frozen=True)
class Services:
    profile: str
    chat_model: ChatModel
    sessions: SessionService
    turns: TurnService
    rag: RagComponents | None = None

    async def aclose(self) -> None:
        try:
            self.turns.close()
        finally:
            try:
                await self.chat_model.aclose()
            finally:
                if self.rag is not None:
                    await self.rag.aclose()


async def build(
    profile: Profile, turn_log: TurnLog | None = None, *, rag_settings: RagSettings | None = None,
) -> Services:
    """`turn_log` receives every turn's record; the API passes the one that writes the files."""
    knowledge_settings = profile.section("knowledge_base")
    local_settings = (
        read_settings(LocalSettings, knowledge_settings, "knowledge_base")
        if knowledge_settings.get("provider") == "local" else None
    )

    def policy_section(cls: Any, key: str) -> Any:
        return read_settings(cls, profile.section(key, required=False), key)

    policy = TurnPolicy(
        generation=policy_section(GenerationSettings, "generation"),
        context=policy_section(ContextSettings, "context"),
        prompts=policy_section(PromptSettings, "prompts"),
    )
    sessions = SessionService()
    # Last, as it may open connections: closed again if the template set fails to load.
    chat_model: ChatModel = _create(profile, "chat_model", "llm", "create_chat_model")
    rag: RagComponents | None = None
    try:
        knowledge_base: KnowledgeBase
        if local_settings is not None:
            rag = await asyncio.to_thread(build_rag, rag_settings or RagSettings.from_env())
            knowledge_base = LocalKnowledgeBase(rag.knowledge_base, local_settings)
        else:
            knowledge_base = _create(profile, "knowledge_base", "rag", "create_knowledge_base")
        turns = TurnService(chat_model, knowledge_base, sessions, policy, turn_log)
    except BaseException:
        try:
            await chat_model.aclose()
        finally:
            if rag is not None:
                await rag.aclose()
        raise
    return Services(profile.name, chat_model, sessions, turns, rag)


def _create(profile: Profile, section: str, component: str, factory: str) -> Any:
    settings = profile.section(section)
    provider = settings.get("provider")
    if not isinstance(provider, str):
        raise ProfileError(f"{section}.provider: required")
    create = load_factory(component, provider, factory, section=section)
    return create(settings, ProviderContext(section))
