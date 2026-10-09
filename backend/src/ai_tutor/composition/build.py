"""Turns a profile into running services: the only code that knows every component (07 §1)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.telemetry import TurnLog
from ai_tutor.llm import ChatModel
from ai_tutor.rag import KnowledgeBase
from ai_tutor.speech import SpeechService, create_speech_to_text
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

    async def aclose(self) -> None:
        self.turns.close()
        await self.chat_model.aclose()


async def build(profile: Profile, turn_log: TurnLog | None = None) -> Services:
    """`turn_log` receives every turn's record; the API passes the one that writes the files."""
    knowledge_base: KnowledgeBase = _create(
        profile, "knowledge_base", "rag", "create_knowledge_base"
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
    try:
        turns = TurnService(chat_model, knowledge_base, sessions, policy, turn_log)
    except BaseException:
        await chat_model.aclose()
        raise
    return Services(profile.name, chat_model, sessions, turns)


def build_speech_service() -> SpeechService | None:
    """Build the optional local speech provider from the selected application profile."""
    default_profile = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"
    profile_path = Path(os.environ.get("AITUTOR_PROFILE", str(default_profile))).resolve()
    with profile_path.open("rb") as profile_file:
        profile_data = tomllib.load(profile_file)
    values = profile_data.get("speech_to_text", {})
    if not values:
        return None
    default_models_dir = Path(__file__).resolve().parents[3] / "models"
    models_dir = Path(os.environ.get("AITUTOR_MODELS_DIR", str(default_models_dir))).resolve()
    provider = create_speech_to_text(values, models_dir)
    return SpeechService(provider, threads=int(values.get("threads", 2)))


def _create(profile: Profile, section: str, component: str, factory: str) -> Any:
    settings = profile.section(section)
    provider = settings.get("provider")
    if not isinstance(provider, str):
        raise ProfileError(f"{section}.provider: required")
    create = load_factory(component, provider, factory, section=section)
    return create(settings, ProviderContext(section))
