"""The translation component's port. Standard library only: engine types stay in providers."""

from typing import Protocol

from ai_tutor.common.types import ComponentHealth


class Translator(Protocol):
    id: str  # such as "ctranslate2:hplt-opus-int8", reported by /api/v1/system/info

    def health(self) -> ComponentHealth:
        """"unavailable" when the models are not on this laptop. Reads no large file."""
        ...

    async def to_english(self, hindi: str) -> str:
        """One sentence of Hindi as English. Failures raise TranslationUnavailable."""
        ...

    async def to_hindi(self, english: str) -> str:
        """One sentence of English as Hindi. Failures raise TranslationUnavailable."""
        ...

    async def aclose(self) -> None:
        """Releases the models when the app stops."""
        ...
