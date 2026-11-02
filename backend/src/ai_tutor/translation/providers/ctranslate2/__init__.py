"""Hindi and English through HPLT's two small models on CTranslate2 (ADR-0013).

Each direction is a folder in {model_dir}: the int8 model CTranslate2 reads and the SentencePiece
model that cuts text into its tokens. ai_tutor.tools.fetch_translation_models puts them there.

Neither the engine nor a model loads until the first sentence in that direction, so a student who
only uses English gives up no memory for Hindi.
"""

import asyncio
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from ai_tutor.common.errors import TranslationUnavailable
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.types import ComponentHealth

logger = logging.getLogger(__name__)

HINDI_TO_ENGLISH = "hi-en"
ENGLISH_TO_HINDI = "en-hi"
MODEL_FILES = ("config.json", "model.bin", "model.spm", "shared_vocabulary.json")

_BACKEND = Path(__file__).resolve().parents[5]
# What the student sees, which is the detail alone. The hint is for whoever looks after the laptop.
_NOT_READY = (
    "Hindi isn't ready on this laptop yet. You can ask in English for now.",
    "Restart the AI Tutor while connected to the internet, so it can finish downloading.",
)
_FAILED = ("The tutor could not translate this. Please ask again, or switch to English.", None)


@dataclass(frozen=True)
class CTranslate2Settings:
    model_dir: str = "{models}/translation"
    threads: int = 1  # the answer is translated while Ollama is still writing it, on 4 cores
    beam_size: int = 4  # costs about a quarter more than 1, for better Hindi grammar


class _Direction:
    """One model and its tokenizer. Keeps the engine's import out of the module's."""

    def __init__(self, folder: Path, threads: int) -> None:
        import ctranslate2
        import sentencepiece

        self._model = ctranslate2.Translator(
            str(folder), device="cpu", compute_type="int8", inter_threads=1, intra_threads=threads
        )
        self._tokens = sentencepiece.SentencePieceProcessor(model_file=str(folder / "model.spm"))

    def translate(self, text: str, beam_size: int) -> str:
        source = self._tokens.encode(text, out_type=str)
        result = self._model.translate_batch([source], beam_size=beam_size)
        return str(self._tokens.decode(result[0].hypotheses[0])).strip()


class CTranslate2Translator:
    id = "ctranslate2:hplt-opus-int8"

    def __init__(self, folder: Path, *, threads: int = 1, beam_size: int = 4) -> None:
        self._folder = folder
        self._threads = threads
        self._beam_size = beam_size
        self._loaded: dict[str, _Direction] = {}
        self._lock = Lock()

    def health(self) -> ComponentHealth:
        for direction in (HINDI_TO_ENGLISH, ENGLISH_TO_HINDI):
            for name in MODEL_FILES:
                if not (self._folder / direction / name).is_file():
                    return ComponentHealth("unavailable", *_NOT_READY)
        return ComponentHealth("ready")

    async def to_english(self, hindi: str) -> str:
        return await asyncio.to_thread(self._translate, HINDI_TO_ENGLISH, hindi)

    async def to_hindi(self, english: str) -> str:
        return await asyncio.to_thread(self._translate, ENGLISH_TO_HINDI, english)

    def _translate(self, direction: str, text: str) -> str:
        try:
            with self._lock:
                if direction not in self._loaded:
                    self._loaded[direction] = _Direction(self._folder / direction, self._threads)
                return self._loaded[direction].translate(text, self._beam_size)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            logger.exception("Could not translate with the models in %s", self._folder)
            raise TranslationUnavailable(*_FAILED) from error

    async def aclose(self) -> None:
        with self._lock:
            self._loaded.clear()


def create_translator(
    settings: Mapping[str, Any], ctx: ProviderContext
) -> CTranslate2Translator:
    config = read_settings(CTranslate2Settings, settings, ctx.section)
    models = os.environ.get("AITUTOR_MODELS_DIR") or str(_BACKEND / "models")
    return CTranslate2Translator(
        Path(config.model_dir.replace("{models}", models)).resolve(),
        threads=config.threads,
        beam_size=config.beam_size,
    )


__all__ = ["CTranslate2Settings", "CTranslate2Translator", "create_translator"]
