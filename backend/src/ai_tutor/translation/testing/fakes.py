from ai_tutor.common.errors import TranslationUnavailable
from ai_tutor.common.types import ComponentHealth

UNAVAILABLE = ("Hindi isn't ready on this laptop yet.", "This is the test translator, switched off.")
FAILED = ("The tutor could not translate this.", None)


class FakeTranslator:
    """Marks text with the language it went to, with no engine, and records what it was given."""

    id = "fake:scripted"

    def __init__(
        self,
        english: str | None = None,
        available: bool = True,
        fail_to_hindi_after: int | None = None,
    ) -> None:
        self.english = english  # every question's translation; None marks the text "[en]"
        self.available = available
        self.fail_to_hindi_after = fail_to_hindi_after  # sentences, then TranslationUnavailable
        self.to_english_calls: list[str] = []
        self.to_hindi_calls: list[str] = []

    def health(self) -> ComponentHealth:
        if not self.available:
            return ComponentHealth("unavailable", *UNAVAILABLE)
        return ComponentHealth("ready")

    async def to_english(self, hindi: str) -> str:
        self.to_english_calls.append(hindi)
        return self.english if self.english is not None else f"[en] {hindi}"

    async def to_hindi(self, english: str) -> str:
        if len(self.to_hindi_calls) == self.fail_to_hindi_after:
            raise TranslationUnavailable(*FAILED)
        self.to_hindi_calls.append(english)
        return f"[hi] {english}"

    async def aclose(self) -> None:
        pass
