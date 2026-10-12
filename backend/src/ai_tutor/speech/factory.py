"""Construction of the configured speech recognition provider."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from ai_tutor.speech.ports import SpeechToText
from ai_tutor.speech.providers.sherpa.config import SherpaSttConfig
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText


def create_speech_to_text(
    values: Mapping[str, object], models_dir: Path
) -> SpeechToText:
    """Build the configured STT provider using the current Sherpa implementation."""
    if values.get("provider") != "sherpa":
        raise ValueError("speech_to_text.provider must be 'sherpa' in this implementation slice")

    model_dir_value = str(values.get("model_dir", "{models}/stt/indian-english-zipformer-int8"))
    model_dir = Path(model_dir_value.replace("{models}", str(models_dir)))
    config = SherpaSttConfig(
        model_dir=model_dir,
        threads=int(values.get("threads", 2)),
        sample_rate=int(values.get("sample_rate", 16000)),
        feature_dim=int(values.get("feature_dim", 80)),
        max_utterance_s=int(values.get("max_utterance_s", 30)),
        vad_min_silence_ms=int(values.get("vad_min_silence_ms", 1200)),
        model_id=str(values.get("model", "indian-english-zipformer-int8")),
    )
    return SherpaSpeechToText(config)
