"""Speech workflow and lifecycle, independent of the recognition engine."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import logging

from ai_tutor.speech.casing import TranscriptCaseRestorer
from ai_tutor.speech.ports import RecognitionStream, SpeechToText, TranscriptUpdate

logger = logging.getLogger(__name__)


class SpeechStreamBusy(RuntimeError):
    """Raised when another recognition stream owns the local speech engine."""


class SpeechService:
    def __init__(
        self,
        stt: SpeechToText,
        threads: int = 2,
        case_restorer: TranscriptCaseRestorer | None = None,
    ) -> None:
        self.stt = stt
        self._case_restorer = case_restorer
        self._pool = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="speech")
        self._stream_active = False

    @property
    def model_id(self) -> str:
        return self.stt.model_id

    @property
    def provider_id(self) -> str:
        return self.stt.provider_id

    @property
    def case_restoration_available(self) -> bool:
        return self._case_restorer is not None

    @property
    def case_restoration_needed(self) -> bool:
        """False for a model that writes cased text itself."""
        return not self.stt.cased_output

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
        return self._restore_update(stream.accept_audio(samples))

    def _finish(self, stream: RecognitionStream, reason: str) -> TranscriptUpdate:
        return self._restore_update(stream.finish(reason))

    def _restore_update(self, update: TranscriptUpdate | None) -> TranscriptUpdate | None:
        if update is None or not update.text:
            return update
        raw_text = update.text if update.raw_text is None else update.raw_text
        if self._case_restorer is None:
            return replace(update, raw_text=raw_text)
        try:
            text = self._case_restorer.restore(raw_text)
        except Exception as exc:
            logger.warning(
                "stt.case_restoration_failed error=%s; forwarding raw Sherpa transcript",
                type(exc).__name__,
            )
            text = raw_text
        return replace(update, text=text, raw_text=raw_text)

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
