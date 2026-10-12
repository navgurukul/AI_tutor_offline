"""Reusable fakes and helpers for speech component tests."""

from .conformance import assert_speech_to_text_conforms
from .fakes import FakeRecognitionStream, FakeSpeechToText

__all__ = [
    "FakeRecognitionStream",
    "FakeSpeechToText",
    "assert_speech_to_text_conforms",
]
