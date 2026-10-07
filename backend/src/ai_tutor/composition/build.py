"""Small composition root for the speech-first development slice."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from ai_tutor.speech.providers.sherpa.config import SherpaSttConfig
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText
from ai_tutor.speech.service import SpeechService


def build_speech_service() -> SpeechService:
    default_profile = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"
    profile_path = Path(os.environ.get("AITUTOR_PROFILE", str(default_profile))).resolve()
    with profile_path.open("rb") as profile_file:
        profile = tomllib.load(profile_file)
    values = profile.get("speech_to_text", {})
    if values.get("provider") != "sherpa":
        raise ValueError("speech_to_text.provider must be 'sherpa' in this implementation slice")

    default_models_dir = Path(__file__).resolve().parents[3] / "models"
    models_dir = Path(os.environ.get("AITUTOR_MODELS_DIR", str(default_models_dir))).resolve()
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
    return SpeechService(SherpaSpeechToText(config), threads=config.threads)
