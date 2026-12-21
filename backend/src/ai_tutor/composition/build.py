"""Turns a profile into running services: the only code that knows every component (07 §1)."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_tutor.common.profile import Profile, ProfileError, load_profile
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.telemetry import TurnLog
from ai_tutor.composition.rag import RagComponents, build_rag
from ai_tutor.curriculum import Curriculum
from ai_tutor.llm import ChatModel
from ai_tutor.rag import KnowledgeBase
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.local import LocalKnowledgeBase, LocalSettings
from ai_tutor.speech import SpeechService, create_speech_to_text
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.tutor import (
    ContextSettings,
    GenerationSettings,
    ProfileService,
    PromptSettings,
    SessionService,
    TurnPolicy,
    TurnService,
)
from ai_tutor.tutor.learning import ProfileLearner
from ai_tutor.tutor.memory.service import MemoryService, MemorySettings
from ai_tutor.tutor.memory.store import MemoryStore
from ai_tutor.tutor.practice import PracticeService
from ai_tutor.tutor.prompts import TemplateSet
from ai_tutor.tutor.remote_prompts import OnlinePrompts, prompt_url
from ai_tutor.tutor.suggestions import SuggestionService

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
    practice: PracticeService | None = None
    curriculum: Curriculum | None = None
    learner: ProfileLearner | None = None
    memory: MemoryService | None = None
    suggestions: SuggestionService | None = None
    online_prompts: OnlinePrompts | None = None
    offline_prompts: OnlinePrompts | None = None

    async def aclose(self) -> None:
        try:
            self.turns.close()
        finally:
            if self.online_prompts is not None:
                await self.online_prompts.aclose()
            if self.offline_prompts is not None:
                await self.offline_prompts.aclose()
            try:
                if self.memory is not None:
                    await self.memory.aclose()
            finally:
                try:
                    await self.chat_model.aclose()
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

    def policy_section(
        cls: Any, key: str, own: tuple[str, ...] = ()
    ) -> tuple[Any, Any | None]:
        """The section's settings, and those of its [<key>.online] part: the same values with
        the ones it names replaced, or None when it has none. The settings in `own` are never
        taken from the section: the online part has them only if it names them."""
        section = dict(profile.section(key, required=False))
        online = section.pop("online", None)
        if online is not None and not isinstance(online, Mapping):
            raise ProfileError(f"{key}.online: expected a [{key}.online] section")
        local = read_settings(cls, section, key)
        shared = {name: value for name, value in section.items() if name not in own}
        return local, None if online is None else read_settings(
            cls, {**shared, **online}, f"{key}.online"
        )

    generation, online_generation = policy_section(GenerationSettings, "generation")
    context, online_context = policy_section(ContextSettings, "context")
    # Each prompt has its own gateway channel and release version: [prompts] min_version is the
    # offline prompt's, and must never become the online prompt's.
    prompts, online_prompts = policy_section(
        PromptSettings, "prompts", own=("channel", "min_version")
    )
    # What a hybrid chat model's online model is asked; every other model ignores it.
    online = (
        TurnPolicy(
            generation=online_generation or generation,
            context=online_context or context,
            prompts=online_prompts or prompts,
        )
        if (online_generation, online_context, online_prompts) != (None, None, None)
        else None
    )
    policy = TurnPolicy(generation=generation, context=context, prompts=prompts, online=online)
    memory_settings = read_settings(
        MemorySettings, profile.section("memory", required=False), "memory"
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
    memory_model: ChatModel | None = None
    try:
        if memory_settings.enabled and memory_settings.extractor_model:
            chat_settings = profile.section("chat_model")
            primary = (
                chat_settings.get("primary")
                if chat_settings.get("provider") == "hybrid" else chat_settings
            )
            if (
                isinstance(primary, Mapping)
                and primary.get("model") != memory_settings.extractor_model
            ):
                if primary.get("provider") != "openai_compat":
                    raise ProfileError(
                        "memory.extractor_model requires an online OpenAI-compatible model"
                    )
                values = dict(primary)
                values["model"] = memory_settings.extractor_model
                factory = load_factory("llm", "openai_compat", "create_chat_model", section="memory")
                memory_model = factory(values, ProviderContext("memory"))
    except BaseException:
        await chat_model.aclose()
        store.close()
        raise
    memory = (
        MemoryService(
            MemoryStore(store), chat_model, settings=memory_settings, model_override=memory_model
        )
        if memory_settings.enabled else None
    )
    rag: RagComponents | None = None
    remote_prompts: OnlinePrompts | None = None
    offline_prompts: OnlinePrompts | None = None
    try:
        knowledge_base: KnowledgeBase
        if local_settings is not None:
            rag = await asyncio.to_thread(build_rag, rag_settings or RagSettings.from_env())
            rag.retrieval = local_settings
            knowledge_base = LocalKnowledgeBase(rag.knowledge_base, local_settings)
        else:
            knowledge_base = _create(profile, "knowledge_base", "rag", "create_knowledge_base")
        curriculum = Curriculum.load()
        if memory is not None:
            try:
                await memory.start()
            except Exception as error:
                logger.warning("Memory startup failed: %s", type(error).__name__)
                await memory.aclose()
                memory = None
        remote_prompts = _online_prompts(profile, policy, tutor_db)
        offline_prompts = _offline_prompts(profile, policy, tutor_db)
        turns = TurnService(
            chat_model, knowledge_base, sessions, policy, turn_log, curriculum=curriculum,
            memory=memory, online_prompts=remote_prompts, offline_prompts=offline_prompts,
        )
        if remote_prompts is not None:
            remote_prompts.start()
        if offline_prompts is not None:
            offline_prompts.start()
    except BaseException:
        try:
            if remote_prompts is not None:
                await remote_prompts.aclose()
            if offline_prompts is not None:
                await offline_prompts.aclose()
            if memory is not None:
                await memory.aclose()
            await chat_model.aclose()
        finally:
            try:
                if rag is not None:
                    await rag.aclose()
            finally:
                store.close()
        raise
    practice = PracticeService(chat_model)
    return Services(
        profile.name, chat_model, store, profiles, sessions, turns, rag, practice, curriculum,
        ProfileLearner(chat_model, profiles), memory,
        SuggestionService(chat_model, knowledge_base), remote_prompts, offline_prompts,
    )


def _online_prompts(
    profile: Profile, policy: TurnPolicy, tutor_db: Path | str | None
) -> OnlinePrompts | None:
    """The online prompt fetched from the gateway (tutor/remote_prompts.py), when the online
    model is NavGurukul's gateway with this laptop's token and its set is a modular one; None
    otherwise, and the bundled set is used as before. Never fails the build: any problem here
    leaves the bundled set."""
    if policy.online is None or tutor_db is not None:  # tests pass their own database
        return None
    gateway = _gateway(profile)
    if gateway is None:
        return None
    url, token = gateway
    try:
        bundled = TemplateSet.load(policy.online.prompts.template_set)
        if not bundled.interactions:  # an older, single-file set: never in the database
            return None
        return OnlinePrompts(
            bundled, url=url, token=token, cache_dir=tutor_db_path().parent / "prompts",
            channel=policy.online.prompts.channel,
            min_version=policy.online.prompts.min_version,
        )
    except Exception as error:  # noqa: BLE001 - the bundled set is used, as before
        logger.warning("Online prompt fetching is off: %s", error)
        return None


def _offline_prompts(
    profile: Profile, policy: TurnPolicy, tutor_db: Path | str | None
) -> OnlinePrompts | None:
    """The offline (Ollama) prompt fetched from the gateway, as the online one: when this laptop
    has the gateway and its token, whichever model answers. Fetched whenever the laptop has
    internet and kept on disk, so it is used offline too. None otherwise, and the bundled set
    is used as before. Never fails the build."""
    if tutor_db is not None:  # tests pass their own database
        return None
    gateway = _gateway(profile)
    if gateway is None:
        return None
    url, token = gateway
    try:
        return OnlinePrompts(
            TemplateSet.load(policy.prompts.template_set), url=url, token=token,
            cache_dir=tutor_db_path().parent / "prompts", channel=policy.prompts.channel,
            min_version=policy.prompts.min_version, kind="offline",
        )
    except Exception as error:  # noqa: BLE001 - the bundled set is used, as before
        logger.warning("Offline prompt fetching is off: %s", error)
        return None


def _gateway(profile: Profile) -> tuple[str, str] | None:
    """The tutor-prompt URL and this laptop's token, when the online model is NavGurukul's
    gateway; None for any other (a developer's DeepSeek key) or before the laptop enrolled."""
    chat = profile.section("chat_model")
    primary = chat.get("primary") if chat.get("provider") == "hybrid" else chat
    if not isinstance(primary, Mapping) or primary.get("provider") != "openai_compat":
        return None
    url = prompt_url(str(primary.get("base_url") or ""))
    token = os.environ.get(str(primary.get("api_key_env") or "AITUTOR_LLM_API_KEY"))
    if url is None or not token:
        return None
    return url, token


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
    )


def _create(profile: Profile, section: str, component: str, factory: str) -> Any:
    settings = profile.section(section)
    provider = settings.get("provider")
    if not isinstance(provider, str):
        raise ProfileError(f"{section}.provider: required")
    create = load_factory(component, provider, factory, section=section)
    return create(settings, ProviderContext(section))
