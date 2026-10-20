"""Streaming Indian-English Zipformer adapter for sherpa-onnx."""

from __future__ import annotations

import time
from typing import Any

from ai_tutor.speech.ports import TranscriptUpdate
from ai_tutor.speech.providers.sherpa.config import SherpaSttConfig

_VAD_END_DEBOUNCE_MS = 300


class SherpaRecognitionStream:
    def __init__(self, recognizer: Any, vad: Any, rate: int) -> None:
        self._recognizer = recognizer
        self._vad = vad
        self._stream = recognizer.create_stream()
        self._rate = rate
        self._last_text = ""
        self._closed = False
        self._ended = False
        self._speech_seen = False
        self._pending_vad_end_samples: int | None = None
        self._sherpa_endpoint_armed = False
        self._samples_at_text_change: int | None = None
        self._decode_ms = 0
        self._samples_processed = 0
        self._decoder_updates = 0
        self._finish_padding_samples = 0

    def accept_audio(self, samples: memoryview) -> TranscriptUpdate | None:
        import numpy as np

        if self._closed:
            raise RuntimeError("recognition stream is closed")
        pcm = np.frombuffer(samples, dtype="<i2").astype(np.float32) / 32768.0
        if pcm.size == 0:
            return None
        self._samples_processed += int(pcm.size)
        was_speaking = self._vad.is_speech_detected()
        self._vad.accept_waveform(pcm)
        is_speaking = self._vad.is_speech_detected()
        speech_started = not was_speaking and is_speaking
        speech_ended = was_speaking and not is_speaking
        self._speech_seen = self._speech_seen or speech_started
        while not self._vad.empty():
            self._vad.pop()
        self._stream.accept_waveform(self._rate, pcm)
        resumed_after_vad_gap = (
            is_speaking and self._pending_vad_end_samples is not None
        )
        if is_speaking:
            self._pending_vad_end_samples = None
        elif speech_ended and self._speech_seen:
            self._pending_vad_end_samples = self._samples_processed
        vad_silence_confirmed = (
            self._pending_vad_end_samples is not None
            and self._samples_processed - self._pending_vad_end_samples
            >= self._rate * _VAD_END_DEBOUNCE_MS // 1000
        )
        if vad_silence_confirmed:
            self._stream.input_finished()
        self._decode_ready()
        text = self._recognizer.get_result(self._stream).strip()
        sherpa_endpoint = self._recognizer.is_endpoint(self._stream)
        if speech_started:
            self._sherpa_endpoint_armed = False
        elif self._speech_seen and not sherpa_endpoint:
            self._sherpa_endpoint_armed = True
        text_changed = bool(text and text != self._last_text)
        if text_changed:
            self._last_text = text
            self._samples_at_text_change = self._samples_processed
        end_reason = "vad_silence" if vad_silence_confirmed else None
        if (
            end_reason is None
            and sherpa_endpoint
            and self._speech_seen
            and self._sherpa_endpoint_armed
            and self._pending_vad_end_samples is None
            and not resumed_after_vad_gap
        ):
            end_reason = "sherpa_endpoint"
        if end_reason is not None:
            endpoint_detected_at = time.perf_counter()
            self._ended = True
            if text != self._last_text:
                self._last_text = text
                self._samples_at_text_change = (
                    self._samples_processed if text else None
                )
            return TranscriptUpdate(
                text=text,
                final=True,
                reason="silence",
                speech_started=speech_started,
                speech_ended=vad_silence_confirmed,
                end_reason=end_reason,
                sherpa_endpoint=sherpa_endpoint,
                decode_ms=self._decode_ms,
                samples_processed=self._samples_processed,
                decoder_updates=self._decoder_updates,
                finish_padding_samples=self._finish_padding_samples,
                endpoint_detected_at=endpoint_detected_at,
                vad_speaking=is_speaking,
                speech_seen=self._speech_seen,
                samples_since_text_change=self._samples_since_text_change(),
                sherpa_endpoint_rule=(
                    "INFERRED: matched rule unknown" if sherpa_endpoint else None
                ),
            )
        if text_changed:
            return TranscriptUpdate(
                text=text,
                speech_started=speech_started,
                speech_ended=vad_silence_confirmed,
                decode_ms=self._decode_ms,
                samples_processed=self._samples_processed,
                decoder_updates=self._decoder_updates,
                finish_padding_samples=self._finish_padding_samples,
                vad_speaking=is_speaking,
                speech_seen=self._speech_seen,
                samples_since_text_change=self._samples_since_text_change(),
                sherpa_endpoint_rule=None,
            )
        return TranscriptUpdate(
            text="",
            speech_started=speech_started,
            speech_ended=vad_silence_confirmed,
            decode_ms=self._decode_ms,
            samples_processed=self._samples_processed,
            decoder_updates=self._decoder_updates,
            finish_padding_samples=self._finish_padding_samples,
            vad_speaking=is_speaking,
            speech_seen=self._speech_seen,
            samples_since_text_change=self._samples_since_text_change(),
            sherpa_endpoint_rule=(
                "INFERRED: matched rule unknown" if sherpa_endpoint else None
            ),
        )

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        import numpy as np

        if not self._closed and not self._ended:
            self._finish_padding_samples = int(0.3 * self._rate)
            self._stream.accept_waveform(
                self._rate,
                np.zeros(self._finish_padding_samples, dtype=np.float32),
            )
            self._stream.input_finished()
            self._decode_ready()
        text = self._recognizer.get_result(self._stream).strip()
        if text != self._last_text:
            self._samples_at_text_change = self._samples_processed if text else None
        self._last_text = text
        self._closed = True
        return TranscriptUpdate(
            text=self._last_text,
            final=True,
            reason=reason,
            decode_ms=self._decode_ms,
            samples_processed=self._samples_processed,
            decoder_updates=self._decoder_updates,
            finish_padding_samples=self._finish_padding_samples,
            vad_speaking=self._vad.is_speech_detected(),
            speech_seen=self._speech_seen,
            samples_since_text_change=self._samples_since_text_change(),
        )

    def _samples_since_text_change(self) -> int | None:
        if self._samples_at_text_change is None:
            return None
        return self._samples_processed - self._samples_at_text_change

    def _decode_ready(self) -> None:
        while self._recognizer.is_ready(self._stream):
            started = time.perf_counter()
            self._recognizer.decode_stream(self._stream)
            self._decoder_updates += 1
            self._decode_ms += round((time.perf_counter() - started) * 1000)

    def close(self) -> None:
        self._closed = True


class SherpaSpeechToText:
    blocking = True
    provider_id = "sherpa"
    cased_output = False

    def __init__(self, config: SherpaSttConfig) -> None:
        self.config = config
        self.model_id = config.model_id
        self.max_utterance_s = config.max_utterance_s
        self._recognizer: Any | None = None
        self._load_error: str | None = None
        self.endpoint_rules = {
            "rule1_min_trailing_silence": config.vad_min_silence_ms / 1000.0,
            "rule2_min_trailing_silence": 1.2,
            "rule3_min_utterance_length": 20.0,
        }
        try:
            config.validate()
            self._recognizer = self._create_recognizer()
            self._create_vad()
        except Exception as exc:
            # Keep the API alive for text-only use; readiness reports voice as unavailable.
            message = str(exc)
            if isinstance(exc, ImportError) or "sherpa_onnx" in message:
                message += " Install backend dependencies with `uv sync --group dev`."
            self._load_error = message

    def _create_recognizer(self) -> Any:
        import sherpa_onnx

        return sherpa_onnx.OnlineRecognizer.from_transducer(
            encoder=str(self.config.encoder),
            decoder=str(self.config.decoder),
            joiner=str(self.config.joiner),
            tokens=str(self.config.tokens),
            num_threads=self.config.threads,
            sample_rate=self.config.sample_rate,
            feature_dim=self.config.feature_dim,
            decoding_method="greedy_search",
            provider="cpu",
            enable_endpoint_detection=True,
            **self.endpoint_rules,
        )

    def _create_vad(self) -> Any:
        import sherpa_onnx

        vad_config = sherpa_onnx.VadModelConfig()
        vad_config.silero_vad.model = str(self.config.vad_model)
        vad_config.silero_vad.min_silence_duration = self.config.vad_min_silence_ms / 1000.0
        vad_config.silero_vad.max_speech_duration = float(self.config.max_utterance_s)
        vad_config.sample_rate = self.config.sample_rate
        return sherpa_onnx.VoiceActivityDetector(vad_config, buffer_size_in_seconds=30)

    def create_stream(self) -> SherpaRecognitionStream:
        if self._recognizer is None:
            raise RuntimeError(self._load_error or "STT model is unavailable")
        vad = self._create_vad()
        return SherpaRecognitionStream(self._recognizer, vad, self.config.sample_rate)

    def health(self) -> tuple[bool, str | None]:
        return self._recognizer is not None, self._load_error

    def close(self) -> None:
        self._recognizer = None
