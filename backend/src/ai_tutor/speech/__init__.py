"""Provider-independent text-to-speech interfaces and service."""

from ai_tutor.speech.ports import AudioClip, SpeechUnavailable, TextToSpeech, Voice
from ai_tutor.speech.service import SpeechService, SynthesisResult, TextChunker

__all__ = [
    "AudioClip",
    "SpeechService",
    "SpeechUnavailable",
    "SynthesisResult",
    "TextChunker",
    "TextToSpeech",
    "Voice",
]
