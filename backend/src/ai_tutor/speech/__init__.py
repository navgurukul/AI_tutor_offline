"""Public API for speech recognition workflows and contracts."""

from . import latency_log
from .factory import create_speech_to_text
from .latency_log import append_latency_record, append_latency_record_async
from .ports import RecognitionStream, SpeechToText, TranscriptUpdate
from .protocol import validate_pcm_frame
from .service import SpeechService, SpeechStreamBusy

__all__ = [
    "RecognitionStream",
    "SpeechService",
    "SpeechStreamBusy",
    "SpeechToText",
    "TranscriptUpdate",
    "append_latency_record",
    "append_latency_record_async",
    "create_speech_to_text",
    "latency_log",
    "validate_pcm_frame",
]
