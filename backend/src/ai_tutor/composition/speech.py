"""Speech provider composition for the API process."""

from ai_tutor.speech.providers.piper import PiperConfig, PiperProvider
from ai_tutor.speech.tts import TtsService


def create_tts_service() -> TtsService:
    return TtsService(PiperProvider(PiperConfig.from_environment()))
