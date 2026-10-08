"""Small composition root for the speech-first development slice."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from ai_tutor.speech import SpeechService, create_speech_to_text


def build_speech_service() -> SpeechService:
    default_profile = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"
    profile_path = Path(os.environ.get("AITUTOR_PROFILE", str(default_profile))).resolve()
    with profile_path.open("rb") as profile_file:
        profile = tomllib.load(profile_file)
    values = profile.get("speech_to_text", {})

    default_models_dir = Path(__file__).resolve().parents[3] / "models"
    models_dir = Path(os.environ.get("AITUTOR_MODELS_DIR", str(default_models_dir))).resolve()
    stt = create_speech_to_text(values, models_dir)
    return SpeechService(stt, threads=int(values.get("threads", 2)))
