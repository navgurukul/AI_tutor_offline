"""Speech workflow and lifecycle, independent of the recognition engine."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

from ai_tutor.speech.ports import RecognitionStream, SpeechToText, TranscriptUpdate

ENGLISH = "en-IN"


class SpeechStreamBusy(RuntimeError):
    """Raised when another recognition stream owns the local speech engine."""


class SpeechService:
    def __init__(
        self,
        stt: SpeechToText,
        threads: int = 2,
        hindi_stt: SpeechToText | None = None,
    ) -> None:
        self.stt = stt
        self.hindi_stt = hindi_stt
        self._pool = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="speech")
        self._stream_active = False

    @property
    def model_id(self) -> str:
        return self.stt.model_id

    @property
    def provider_id(self) -> str:
        return self.stt.provider_id

    @property
    def stt_max_utterance_bytes(self) -> int:
        return self.stt.max_utterance_s * 16000 * 2

    def _provider(self, language: str) -> SpeechToText | None:
        """The model that hears `language`, a BCP 47 tag: "hi" and "hi-IN" alike."""
        code = language.split("-")[0].lower()
        if code == "en":
            return self.stt
        return self.hindi_stt if code == "hi" else None

    def speaks(self, language: str) -> bool:
        return self._provider(language) is not None

    def model_for(self, language: str) -> str:
        provider = self._provider(language)
        return provider.model_id if provider is not None else self.model_id

    def health(self, language: str = ENGLISH) -> tuple[bool, str | None]:
        provider = self._provider(language)
        if provider is None:
            return False, f"No speech model for {language}."
        return provider.health()

    async def create_stream(self, language: str = ENGLISH) -> RecognitionStream:
        if self._stream_active:
            raise SpeechStreamBusy
        self._stream_active = True
        try:
            return await asyncio.get_running_loop().run_in_executor(
                self._pool, self._open_stream, language
            )
        except Exception:
            self._stream_active = False
            raise

    def _open_stream(self, language: str) -> RecognitionStream:
        """Only the model this dictation needs stays in memory: two do not fit on an 8 GB laptop.

        A student rarely changes language, and with no stream active nothing is using the other one.
        """
        provider = self._provider(language)
        if provider is None:
            raise ValueError(f"No speech model for {language}.")
        for other in (self.stt, self.hindi_stt):
            if other is not None and other is not provider:
                other.release()
        return provider.create_stream()

    async def accept_audio(
        self, stream: RecognitionStream, samples: memoryview
    ) -> TranscriptUpdate | None:
        return await asyncio.get_running_loop().run_in_executor(
            self._pool, self._accept_audio, stream, samples
        )

    async def finish(self, stream: RecognitionStream, reason: str = "stop") -> TranscriptUpdate:
        return await asyncio.get_running_loop().run_in_executor(
            self._pool, self._finish, stream, reason
        )

    def _accept_audio(
        self, stream: RecognitionStream, samples: memoryview
    ) -> TranscriptUpdate | None:
        return stream.accept_audio(samples)

    def _finish(self, stream: RecognitionStream, reason: str) -> TranscriptUpdate:
        return stream.finish(reason)

    async def close_stream(self, stream: RecognitionStream) -> None:
        try:
            await asyncio.get_running_loop().run_in_executor(self._pool, stream.close)
        finally:
            self._stream_active = False

    def close(self) -> None:
        self._pool.shutdown(wait=True, cancel_futures=True)
        self.stt.close()
        if self.hindi_stt is not None:
            self.hindi_stt.close()

    async def aclose(self) -> None:
        """Shut down native speech resources without blocking the event loop."""
        await asyncio.to_thread(self.close)
