"""Public API for speech recognition workflows and contracts."""

from . import latency_log
from .factory import create_hindi_speech_to_text, create_speech_to_text
from .latency_log import append_latency_record, append_latency_record_async
from .ports import RecognitionStream, SpeechToText, TranscriptUpdate
from .protocol import validate_pcm_frame
from .service import SpeechService, SpeechStreamBusy
from .tts import AudioClip, SpeechUnavailable, TextChunker, TtsService, Voice

__all__ = [
    "AudioClip",
    "RecognitionStream",
    "SpeechService",
    "SpeechStreamBusy",
    "SpeechToText",
    "SpeechUnavailable",
    "TextChunker",
    "TranscriptUpdate",
    "TtsService",
    "Voice",
    "append_latency_record",
    "append_latency_record_async",
    "create_hindi_speech_to_text",
    "create_speech_to_text",
    "latency_log",
    "validate_pcm_frame",
]
