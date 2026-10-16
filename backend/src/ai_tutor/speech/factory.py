"""Construction of the configured speech recognition provider."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from ai_tutor.speech.ports import SpeechToText
from ai_tutor.speech.providers.sherpa.canary import CanarySpeechToText
from ai_tutor.speech.providers.sherpa.config import CanarySttConfig, SherpaSttConfig
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText


def create_speech_to_text(
    values: Mapping[str, object], models_dir: Path
) -> SpeechToText:
    """Build the configured STT provider: NeMo Canary for a `canary-` model, else a Zipformer.

    The model's files are in `{models}/stt/<model>` unless `model_dir` names another folder.
    """
    if values.get("provider") != "sherpa":
        raise ValueError("speech_to_text.provider must be 'sherpa' in this implementation slice")

    model_id = str(values.get("model", "indian-english-zipformer-int8"))
    model_dir_value = str(values.get("model_dir", f"{{models}}/stt/{model_id}"))
    model_dir = Path(model_dir_value.replace("{models}", str(models_dir)))
    if model_id.startswith("canary-"):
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
    config = SherpaSttConfig(
        model_dir=model_dir,
        threads=int(values.get("threads", 2)),
        sample_rate=int(values.get("sample_rate", 16000)),
        feature_dim=int(values.get("feature_dim", 80)),
        max_utterance_s=int(values.get("max_utterance_s", 30)),
        vad_min_silence_ms=int(values.get("vad_min_silence_ms", 1200)),
        model_id=model_id,
    )
    return SherpaSpeechToText(config)
