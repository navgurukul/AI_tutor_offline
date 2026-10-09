"""Timing and aggregate counters for one streamed STT session."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ai_tutor.speech.ports import TranscriptUpdate


SAMPLE_RATE = 16000


@dataclass(slots=True)
class SttSessionMetrics:
    opened_at: float = field(default_factory=time.perf_counter)
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    audio_bytes: int = 0
    frame_count: int = 0
    first_audio: float | None = None
    speech_start: float | None = None
    speech_started_event_sent: bool = False
    first_partial: float | None = None
    final_at: float | None = None
    endpoint_detected_at: float | None = None
    endpoint_audio_duration_ms: int | None = None
    endpoint_trigger: str | None = None
    sherpa_decode_ms: int | None = None
    provider_samples_processed: int = 0
    decoder_updates: int = 0
    finish_padding_samples: int = 0
    partial_updates: int = 0
    vad_speaking: bool | None = None
    speech_seen: bool = False
    samples_since_text_change: int | None = None
    finalization_reason: str = "incomplete"
    error_reason: str | None = None
    completed: bool = False

    def elapsed_ms(self, start: float | None, end: float | None) -> int | None:
        if start is None or end is None:
            return None
        return round((end - start) * 1000)

    def timestamp(self, event_at: float | None) -> str | None:
        if event_at is None:
            return None
        return (self.started_at + timedelta(seconds=event_at - self.opened_at)).isoformat()

    def audio_received(self, frame: bytes, at: float | None = None) -> None:
        if self.first_audio is None:
            self.first_audio = at if at is not None else time.perf_counter()
        self.frame_count += 1
        self.audio_bytes += len(frame)

    def observe_provider_result(self, update: TranscriptUpdate) -> None:
        self.provider_samples_processed = update.samples_processed
        self.decoder_updates = update.decoder_updates
        self.finish_padding_samples = update.finish_padding_samples
        self.vad_speaking = update.vad_speaking
        self.speech_seen = update.speech_seen
        self.samples_since_text_change = update.samples_since_text_change
        if update.speech_started and self.speech_start is None:
            self.speech_start = time.perf_counter()
        if update.text and not update.final and self.first_partial is None:
            self.first_partial = time.perf_counter()
        if update.final and update.end_reason in {"vad_silence", "sherpa_endpoint"}:
            self.endpoint_detected_at = update.endpoint_detected_at or time.perf_counter()
            self.endpoint_audio_duration_ms = round(
                update.samples_processed / SAMPLE_RATE * 1000
            )
            self.endpoint_trigger = "VAD" if update.end_reason == "vad_silence" else "Sherpa"

    def observe_finish(self, update: TranscriptUpdate) -> None:
        self.provider_samples_processed = update.samples_processed
        self.decoder_updates = update.decoder_updates
        self.finish_padding_samples = update.finish_padding_samples
        self.sherpa_decode_ms = update.decode_ms

    def latency_record(
        self,
        *,
        session_id: str,
        provider: str,
        model: str,
        closed_at: float,
    ) -> dict[str, object]:
        samples_received = self.audio_bytes // 2
        return {
            "session_id": session_id,
            "timestamp": self.started_at.isoformat(),
            "status": (
                "disconnected"
                if self.finalization_reason == "client_disconnect"
                else "error"
                if self.error_reason
                else "completed"
                if self.completed
                else "incomplete"
            ),
            "provider": provider,
            "model": model,
            "stream_start_timestamp": self.timestamp(self.opened_at),
            "first_pcm_timestamp": self.timestamp(self.first_audio),
            "speech_detected_timestamp": self.timestamp(self.speech_start),
            "first_partial_transcript_timestamp": self.timestamp(self.first_partial),
            "final_transcript_timestamp": self.timestamp(self.final_at),
            "sherpa_endpoint_timestamp": self.timestamp(self.endpoint_detected_at),
            "websocket_close_timestamp": self.timestamp(closed_at),
            "audio_duration_ms": round(samples_received / SAMPLE_RATE * 1000),
            "pcm_frames_received": self.frame_count,
            "pcm_samples_received": samples_received,
            "latency_stream_start_to_first_pcm_ms": self.elapsed_ms(self.opened_at, self.first_audio),
            "latency_first_pcm_to_speech_detected_ms": self.elapsed_ms(self.first_audio, self.speech_start),
            "latency_speech_detected_to_first_partial_ms": self.elapsed_ms(
                self.speech_start, self.first_partial
            ),
            "latency_speech_detected_to_final_transcript_ms": self.elapsed_ms(
                self.speech_start, self.final_at
            ),
            "total_stream_session_latency_ms": self.elapsed_ms(self.opened_at, closed_at),
            "latency_speech_detected_to_sherpa_endpoint_ms": self.elapsed_ms(
                self.speech_start, self.endpoint_detected_at
            ),
            "endpoint_finalization_latency_ms": self.elapsed_ms(
                self.endpoint_detected_at, self.final_at
            ),
            "endpoint_audio_duration_ms": self.endpoint_audio_duration_ms,
            "endpoint_trigger": self.endpoint_trigger,
            "sherpa_decode_ms": self.sherpa_decode_ms,
            "sherpa_samples_processed": self.provider_samples_processed,
            "decoder_updates": self.decoder_updates,
            "partial_updates": self.partial_updates,
            "finalization_reason": self.finalization_reason,
            "error_reason": self.error_reason,
        }
