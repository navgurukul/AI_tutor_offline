"""The scripted FakeChatModel as a provider, so a profile can run the app with no engine."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.llm.testing import FakeChatModel


@dataclass(frozen=True)
class FakeSettings:
    reply: str
    delay_ms: int = 0  # between words, so a test can watch the answer stream and stop it
    available: bool = True
    fail_after_words: int | None = None
    answers_online: bool = False  # its answers play the online model's
    refuse_after_words: int | None = None  # then refuse, as DeepSeek's content filter does


def create_chat_model(settings: Mapping[str, Any], ctx: ProviderContext) -> FakeChatModel:
    fake = read_settings(FakeSettings, settings, ctx.section)
    return FakeChatModel(
        fake.reply,
        delay_s=fake.delay_ms / 1000,
        available=fake.available,
        fail_after_words=fake.fail_after_words,
        answers_online=fake.answers_online,
        refuse_after_words=fake.refuse_after_words,
    )


__all__ = ["FakeSettings", "create_chat_model"]
