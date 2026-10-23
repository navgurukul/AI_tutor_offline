"""Speech workflow and lifecycle, independent of the recognition engine."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

from ai_tutor.speech.ports import RecognitionStream, SpeechToText, TranscriptUpdate


class SpeechStreamBusy(RuntimeError):
    """Raised when another recognition stream owns the local speech engine."""


class SpeechService:
    def __init__(
        self,
        stt: SpeechToText,
        threads: int = 2,
    ) -> None:
        self.stt = stt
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

    async def create_stream(self) -> RecognitionStream:
        if self._stream_active:
            raise SpeechStreamBusy
        self._stream_active = True
        try:
            return await asyncio.get_running_loop().run_in_executor(
                self._pool, self.stt.create_stream
            )
        except Exception:
            self._stream_active = False
            raise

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

    def health(self) -> tuple[bool, str | None]:
        return self.stt.health()

    def close(self) -> None:
        self._pool.shutdown(wait=True, cancel_futures=True)
        self.stt.close()

    async def aclose(self) -> None:
        """Shut down native speech resources without blocking the event loop."""
        await asyncio.to_thread(self.close)
