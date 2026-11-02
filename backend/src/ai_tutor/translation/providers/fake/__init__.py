"""The FakeTranslator as a provider, so a profile can run Hindi with no models."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.translation.testing import FakeTranslator


@dataclass(frozen=True)
class FakeSettings:
    english: str | None = None
    available: bool = True


def create_translator(settings: Mapping[str, Any], ctx: ProviderContext) -> FakeTranslator:
    fake = read_settings(FakeSettings, settings, ctx.section)
    return FakeTranslator(fake.english, available=fake.available)


__all__ = ["FakeSettings", "create_translator"]
