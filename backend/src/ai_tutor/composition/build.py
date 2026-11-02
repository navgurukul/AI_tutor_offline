"""Turns a profile into running services: the only code that knows every component (07 §1)."""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_tutor.common.profile import Profile, ProfileError, load_profile
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.telemetry import TurnLog
from ai_tutor.composition.rag import RagComponents, build_rag
from ai_tutor.llm import ChatModel
from ai_tutor.rag import KnowledgeBase
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.local import LocalKnowledgeBase, LocalSettings
from ai_tutor.speech import SpeechService, create_hindi_speech_to_text, create_speech_to_text
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.translation import Translator
from ai_tutor.tutor import (
    ContextSettings,
    GenerationSettings,
    ProfileService,
    PromptSettings,
    SessionService,
    TurnPolicy,
    TurnService,
)

logger = logging.getLogger(__name__)

_BACKEND = Path(__file__).resolve().parents[3]


def tutor_db_path() -> Path:
    """AITUTOR_TUTOR_DB_PATH, default data/tutor.db; a relative path is under backend/."""
    value = Path(os.environ.get("AITUTOR_TUTOR_DB_PATH", "data/tutor.db")).expanduser()
    return (value if value.is_absolute() else _BACKEND / value).resolve()


@dataclass(frozen=True)
class Services:
    profile: str
    chat_model: ChatModel
    store: SqliteTutorStore
    profiles: ProfileService
    sessions: SessionService
    turns: TurnService
    rag: RagComponents | None = None
    translator: Translator | None = None

    async def aclose(self) -> None:
        try:
            self.turns.close()
        finally:
            try:
                await self.chat_model.aclose()
            finally:
                try:
                    if self.translator is not None:
                        await self.translator.aclose()
                finally:
                    try:
                        if self.rag is not None:
                            await self.rag.aclose()
                    finally:
                        self.store.close()


async def build(
    profile: Profile,
    turn_log: TurnLog | None = None,
    *,
    rag_settings: RagSettings | None = None,
    tutor_db: Path | str | None = None,
) -> Services:
    """`turn_log` receives every turn's record; the API passes the one that writes the files.

    `tutor_db` overrides tutor_db_path(), for tests (":memory:").
    """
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
    store = SqliteTutorStore(tutor_db if tutor_db is not None else tutor_db_path())
    try:
        # Last, as it may open connections: closed again if the template set fails to load.
        chat_model: ChatModel = _create(profile, "chat_model", "llm", "create_chat_model")
    except BaseException:
        store.close()
        raise
    profiles = ProfileService(store)
    sessions = SessionService(store)
    rag: RagComponents | None = None
    translator: Translator | None = None
    try:
        # Optional: without it the tutor refuses Hindi and goes on in English.
        if profile.section("translation", required=False):
            translator = _create(profile, "translation", "translation", "create_translator")
        knowledge_base: KnowledgeBase
        if local_settings is not None:
            rag = await asyncio.to_thread(build_rag, rag_settings or RagSettings.from_env())
            rag.retrieval = local_settings
            knowledge_base = LocalKnowledgeBase(rag.knowledge_base, local_settings)
        else:
            knowledge_base = _create(profile, "knowledge_base", "rag", "create_knowledge_base")
        turns = TurnService(chat_model, knowledge_base, sessions, policy, turn_log, translator)
    except BaseException:
        try:
            await chat_model.aclose()
        finally:
            try:
                if rag is not None:
                    await rag.aclose()
            finally:
                store.close()
        raise
    return Services(profile.name, chat_model, store, profiles, sessions, turns, rag, translator)


def build_speech_service() -> SpeechService | None:
    """Build the optional local speech provider from the selected application profile.

    The profile's overrides apply, so AITUTOR__SPEECH_TO_TEXT__MODEL picks another model.
    """
    default_profile = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"
    profile_path = Path(os.environ.get("AITUTOR_PROFILE", str(default_profile))).resolve()
    values = load_profile(profile_path).section("speech_to_text", required=False)
    if not values:
        return None
    default_models_dir = Path(__file__).resolve().parents[3] / "models"
    models_dir = Path(os.environ.get("AITUTOR_MODELS_DIR", str(default_models_dir))).resolve()
    provider = create_speech_to_text(values, models_dir)
    logger.info("Speech service built with provider=%s", provider.provider_id)
    return SpeechService(
        provider,
        threads=int(values.get("threads", 2)),
        hindi_stt=create_hindi_speech_to_text(values, models_dir),
    )


def _create(profile: Profile, section: str, component: str, factory: str) -> Any:
    settings = profile.section(section)
    provider = settings.get("provider")
    if not isinstance(provider, str):
        raise ProfileError(f"{section}.provider: required")
    create = load_factory(component, provider, factory, section=section)
    return create(settings, ProviderContext(section))
