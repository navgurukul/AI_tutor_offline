"""Turns a profile into running services: the only code that knows every component (07 §1)."""

from __future__ import annotations

import asyncio
import logging
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_tutor.common.errors import StorageUnavailable
from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.telemetry import TurnLog
from ai_tutor.composition.rag import RagComponents, build_rag
from ai_tutor.llm import ChatModel
from ai_tutor.rag import KnowledgeBase
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.local import LocalKnowledgeBase, LocalSettings
from ai_tutor.speech import SpeechService, create_speech_to_text
from ai_tutor.speech.casing import make_transcript_case_restorer
from ai_tutor.storage.providers.sqlite.state import SqliteStateStore
from ai_tutor.tutor import (
    ContextSettings,
    GenerationSettings,
    PromptSettings,
    SessionService,
    TurnPolicy,
    TurnService,
)
from ai_tutor.tutor.profiles import ProfileService

logger = logging.getLogger(__name__)

_BACKEND = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class StorageSettings:
    # The state database (06 §3), relative to backend/ or under {state}. Without one, an empty
    # one in memory.
    path: str = ":memory:"


@dataclass(frozen=True)
class Services:
    profile: str
    chat_model: ChatModel
    sessions: SessionService
    turns: TurnService
    rag: RagComponents | None = None
    # The state database: profiles and the saved chat history. None if it did not open.
    store: SqliteStateStore | None = None
    profiles: ProfileService = field(default_factory=lambda: ProfileService(None))

    async def aclose(self) -> None:
        try:
            self.turns.close()
        finally:
            try:
                await self.chat_model.aclose()
            finally:
                try:
                    if self.rag is not None:
                        await self.rag.aclose()
                finally:
                    if self.store is not None:
                        self.store.close()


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
    storage = read_settings(StorageSettings, profile.section("storage", required=False), "storage")
    store = _open_store(storage.path)
    sessions = SessionService(store=store)
    # Last, as it may open connections: closed again if the template set fails to load.
    try:
        chat_model: ChatModel = _create(profile, "chat_model", "llm", "create_chat_model")
    except BaseException:
        if store is not None:
            store.close()
        raise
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
            try:
                if rag is not None:
                    await rag.aclose()
            finally:
                if store is not None:
                    store.close()
        raise
    return Services(
        profile.name, chat_model, sessions, turns, rag, store=store, profiles=ProfileService(store)
    )


def _open_store(path: str) -> SqliteStateStore | None:
    """The state database. If it can't open, the tutor still answers; only the history is gone."""
    if path != ":memory:":
        # {state} is the folder the launcher names (02 §8); backend/data in development.
        state_dir = os.environ.get("AITUTOR_STATE_DIR", str(_BACKEND / "data"))
        resolved = Path(path.replace("{state}", state_dir)).expanduser()
        path = str(resolved if resolved.is_absolute() else _BACKEND / resolved)
    try:
        return SqliteStateStore(path)
    except StorageUnavailable as error:
        logger.error("storage.unavailable %s", error.detail)
        return None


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
    try:
        case_restorer = make_transcript_case_restorer(models_dir / "stt" / "case-restorer")
    except FileNotFoundError as exc:
        logger.warning("stt.case_restoration_unavailable reason=%s", exc)
        case_restorer = None
    except Exception as exc:
        # A casing model failure must not make microphone recognition unavailable.
        logger.warning(
            "stt.case_restoration_unavailable error=%s; raw Sherpa transcripts will be used",
            type(exc).__name__,
        )
        case_restorer = None
    return SpeechService(
        provider,
        threads=int(values.get("threads", 2)),
        case_restorer=case_restorer,
    )


def _create(profile: Profile, section: str, component: str, factory: str) -> Any:
    settings = profile.section(section)
    provider = settings.get("provider")
    if not isinstance(provider, str):
        raise ProfileError(f"{section}.provider: required")
    create = load_factory(component, provider, factory, section=section)
    return create(settings, ProviderContext(section))
