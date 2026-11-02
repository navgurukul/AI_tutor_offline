"""Construction of the configured speech recognition provider."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ai_tutor.speech.ports import SpeechToText
from ai_tutor.speech.providers.sherpa.canary import CanarySpeechToText
from ai_tutor.speech.providers.sherpa.config import CanarySttConfig, IndicConformerSttConfig
from ai_tutor.speech.providers.sherpa.indic_conformer import IndicConformerSpeechToText


def create_speech_to_text(
    values: Mapping[str, Any], models_dir: Path
) -> SpeechToText:
    """Build the configured NeMo Canary STT provider.

    The model's files are in `{models}/stt/<model>` unless `model_dir` names another folder.
    """
    if values.get("provider") != "sherpa":
        raise ValueError("speech_to_text.provider must be 'sherpa' in this implementation slice")

    model_id = str(values.get("model", "canary-180m-flash-int8"))
    if not model_id.startswith("canary-"):
        raise ValueError(f"Unsupported speech_to_text.model: {model_id!r}; expected a Canary model")
    model_dir_value = str(values.get("model_dir", f"{{models}}/stt/{model_id}"))
    model_dir = Path(model_dir_value.replace("{models}", str(models_dir)))
    return CanarySpeechToText(
        CanarySttConfig(
            model_dir=model_dir,
            threads=int(values.get("threads", 2)),
            sample_rate=int(values.get("sample_rate", 16000)),
            max_utterance_s=int(values.get("max_utterance_s", 30)),
            end_silence_ms=int(values.get("vad_min_silence_ms", 1200)),
            model_id=model_id,
        )
    )


def create_hindi_speech_to_text(
    values: Mapping[str, Any], models_dir: Path
) -> SpeechToText | None:
    """The profile's `hindi_model`, in `{models}/stt/<model>`, or None if it names none.

    Nothing loads here: the model loads with the first dictation in Hindi.
    """
    model_id = values.get("hindi_model")
    if model_id is None:
        return None
    model_id = str(model_id)
    if not model_id.startswith("indic-conformer-"):
        raise ValueError(
            f"Unsupported speech_to_text.hindi_model: {model_id!r}; expected an IndicConformer model"
        )
    return IndicConformerSpeechToText(
        IndicConformerSttConfig(
            model_dir=models_dir / "stt" / model_id,
            threads=int(values.get("threads", 2)),
            sample_rate=int(values.get("sample_rate", 16000)),
            max_utterance_s=int(values.get("max_utterance_s", 30)),
            end_silence_ms=int(values.get("vad_min_silence_ms", 1200)),
            model_id=model_id,
        )
    )
