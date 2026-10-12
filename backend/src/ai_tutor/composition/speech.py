"""Speech provider composition for the API process."""

from ai_tutor.speech import SpeechService
from ai_tutor.speech.providers.piper import PiperConfig, PiperProvider


def create_speech_service() -> SpeechService:
    return SpeechService(PiperProvider(PiperConfig.from_environment()))
