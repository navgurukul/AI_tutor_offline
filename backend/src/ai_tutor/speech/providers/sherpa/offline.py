"""Offline sherpa-onnx models, with live text while the student speaks.

An offline model transcribes a whole clip, not a stream. Silero VAD finds where speech starts, and
from there the microphone audio is the window. While the student speaks, the window is decoded again
for the live text, as often as the machine keeps up with. When the VAD marks a pause, the window is
decoded up to the end of speech, so if the student stays quiet the transcript is already there when
the dictation ends. Speech after a short pause joins the same window, so a question with a pause in
it is still decoded, and punctuated, as one sentence. A window that grows past _WINDOW_S is cut at
its quietest moment; the part before the cut is decoded once and kept.

Audio the VAD found no speech in is never decoded: sherpa-onnx makes Canary write at least one word
for any audio that is not digital silence (issue 3919), room noise included.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ai_tutor.speech.ports import TranscriptUpdate
from ai_tutor.speech.providers.sherpa.config import OfflineSttConfig

logger = logging.getLogger(__name__)

# Silence before the VAD marks the end of speech. The window is decoded then, so its text is ready
# before the dictation's own end silence (the profile's vad_min_silence_ms) has passed.
_PAUSE_MS = 500
# Silero marks speech about 0.25 s after it begins: audio kept from before, so the first word is
# not clipped.
_PRE_ROLL_MS = 500
# Audio kept after the VAD's end of speech when the window is decoded at a pause.
_TAIL_MS = 300
# Live text waits for this much window audio, pre-roll included, so the first decode holds a word.
_MIN_PARTIAL_MS = 800
# New audio between live decodes, at least, and at least _DECODE_HEADROOM times the last decode's
# duration, so a slow machine updates the text less often instead of falling behind the microphone.
# At 3, live decodes take at most a third of real time; on an M1 Pro they took 31% of a 10.5 s
# dictation.
_PARTIAL_INTERVAL_MS = 600
_DECODE_HEADROOM = 3.0
# Shorter audio is never decoded.
_MIN_DECODE_MS = 300
# A window this long is cut, as decode time grows faster than the audio. On an M1 Pro with two
# threads Canary takes 0.26 s for 4 s of speech, 0.57 s for 8 s and 1.1 s for 12 s.
_WINDOW_S = 8
# The cut is the middle of the quietest _CUT_QUIET_MS stretch from _MIN_PIECE_S into the window to
# _MIN_REST_MS before its end, scanned in frames of _CUT_FRAME_MS.
_MIN_PIECE_S = 4
_MIN_REST_MS = 300
_CUT_FRAME_MS = 20
_CUT_QUIET_MS = 200
# A pause this long closes the window even when the dictation goes on (a profile with a long
# vad_min_silence_ms), so that silence is never decoded.
_CLOSE_PAUSE_MS = 2000


class OfflineRecognitionStream:
    def __init__(
        self, recognizer: Any, vad: Any, rate: int, *, end_silence_ms: int, padding_ms: int
    ) -> None:
        self._recognizer = recognizer
        self._vad = vad
        self._rate = rate
        self._end_silence_samples = rate * end_silence_ms // 1000
        self._padding_samples = rate * padding_ms // 1000
        self._close_pause_samples = rate * _CLOSE_PAUSE_MS // 1000
        self._pre_roll: list[Any] = []
        self._pre_roll_samples = 0
        # The window: audio not yet kept as text, starting at absolute sample _window_start.
        self._window: list[Any] = []
        self._window_samples = 0
        self._window_start: int | None = None
        self._window_text = ""
        self._decoded_span: int | None = None
        self._committed: list[str] = []
        self._speech_end: int | None = None
        self._speech_seen = False
        self._last_text = ""
        self._samples_at_text_change: int | None = None
        self._last_decode_s = 0.0
        self._decode_ms = 0
        self._samples_processed = 0
        self._decoder_updates = 0
        self._closed = False
        self._ended = False

    def accept_audio(self, samples: memoryview) -> TranscriptUpdate | None:
        import numpy as np

        if self._closed:
            raise RuntimeError("recognition stream is closed")
        if self._ended:
            return None
        pcm = np.frombuffer(samples, dtype="<i2").astype(np.float32) / 32768.0
        if pcm.size == 0:
            return None
        self._samples_processed += int(pcm.size)
        was_speaking = self._vad.is_speech_detected()
        self._vad.accept_waveform(pcm)
        is_speaking = self._vad.is_speech_detected()
        speech_started = is_speaking and not was_speaking
        paused = was_speaking and not is_speaking
        while not self._vad.empty():
            segment = self._vad.front
            self._speech_end = int(segment.start) + len(segment.samples)
            self._vad.pop()

        if speech_started:
            self._speech_seen = True
            self._speech_end = None
            if self._window_start is None:
                self._open_window(int(pcm.size))
        if self._window_start is None:
            self._keep_pre_roll(pcm)
        else:
            self._window.append(pcm)
            self._window_samples += int(pcm.size)

        shown = False
        if paused and self._window_start is not None:
            shown = self._show(self._decode_window(self._phrase_samples()))
        elif (
            self._speech_seen
            and not is_speaking
            and self._silence_samples() >= self._end_silence_samples
        ):
            self._ended = True
            if self._window_start is not None:
                self._show(self._decode_window(self._phrase_samples()))
            return self._update(
                text=self._last_text,
                final=True,
                reason="silence",
                speech_ended=True,
                end_reason="vad_silence",
                endpoint_detected_at=time.perf_counter(),
                vad_speaking=False,
            )
        elif (
            not is_speaking
            and self._window_start is not None
            and self._silence_samples() >= self._close_pause_samples
        ):
            self._commit_window()
        elif is_speaking and self._window_samples >= self._rate * _WINDOW_S:
            # Sends nothing: the last live text still shows these words until the next replaces it.
            self._cut_window()
        elif is_speaking and self._partial_due():
            shown = self._show(self._decode_window(self._window_samples))
        return self._update(
            text=self._last_text if shown else "",
            speech_started=speech_started,
            speech_ended=paused,
            vad_speaking=is_speaking,
        )

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        if not self._closed and not self._ended and self._window_start is not None:
            self._show(self._decode_window(self._phrase_samples()))
        self._closed = True
        return self._update(
            text=self._last_text,
            final=True,
            reason=reason,
            vad_speaking=self._vad.is_speech_detected(),
        )

    def close(self) -> None:
        self._closed = True

    def _open_window(self, frame_samples: int) -> None:
        """A window starts with the audio kept from just before the VAD marked speech."""
        self._window_start = self._samples_processed - frame_samples - self._pre_roll_samples
        self._window = self._pre_roll
        self._window_samples = self._pre_roll_samples
        self._pre_roll = []
        self._pre_roll_samples = 0

    def _close_window(self) -> None:
        self._window = []
        self._window_samples = 0
        self._window_start = None
        self._window_text = ""
        self._decoded_span = None

    def _keep_pre_roll(self, pcm: Any) -> None:
        self._pre_roll.append(pcm)
        self._pre_roll_samples += int(pcm.size)
        limit = self._rate * _PRE_ROLL_MS // 1000
        while self._pre_roll_samples - int(self._pre_roll[0].size) >= limit:
            self._pre_roll_samples -= int(self._pre_roll.pop(0).size)

    def _window_audio(self) -> Any:
        import numpy as np

        audio = np.concatenate(self._window) if self._window else np.zeros(0, dtype=np.float32)
        self._window = [audio]
        return audio

    def _silence_samples(self) -> int:
        """Samples since the VAD's last end of speech."""
        if self._speech_end is None:
            return 0
        return self._samples_processed - self._speech_end

    def _phrase_samples(self) -> int:
        """The window up to the VAD's end of speech and a short tail, or all of it while speaking."""
        if (
            self._speech_end is None
            or self._window_start is None
            or self._vad.is_speech_detected()
        ):
            return self._window_samples
        end = self._speech_end - self._window_start + self._rate * _TAIL_MS // 1000
        return max(0, min(self._window_samples, end))

    def _partial_due(self) -> bool:
        if self._window_samples < self._rate * _MIN_PARTIAL_MS // 1000:
            return False
        new_samples = self._window_samples - (self._decoded_span or 0)
        wait = max(
            self._rate * _PARTIAL_INTERVAL_MS // 1000,
            int(self._last_decode_s * _DECODE_HEADROOM * self._rate),
        )
        return new_samples >= wait

    def _decode_window(self, n_samples: int) -> str:
        """The transcript with the first n_samples of the window decoded, reusing the same span."""
        if n_samples != self._decoded_span:
            self._window_text = self._decode(self._window_audio()[:n_samples])
            self._decoded_span = n_samples
        return self._joined(self._window_text)

    def _commit_window(self) -> None:
        self._decode_window(self._phrase_samples())
        if self._window_text:
            self._committed.append(self._window_text)
        self._close_window()
        self._show(self._joined(""))

    def _cut_window(self) -> None:
        """Decode the window up to its quietest moment once, keep the text, drop that audio."""
        audio = self._window_audio()
        cut = self._quietest_cut(audio)
        text = self._decode(audio[:cut])
        if text:
            self._committed.append(text)
        self._window = [audio[cut:]]
        self._window_samples = len(audio) - cut
        if self._window_start is not None:
            self._window_start += cut
        self._window_text = ""
        self._decoded_span = None

    def _quietest_cut(self, audio: Any) -> int:
        import numpy as np

        frame = self._rate * _CUT_FRAME_MS // 1000
        width = _CUT_QUIET_MS // _CUT_FRAME_MS
        n_frames = len(audio) // frame
        energy = np.square(audio[: n_frames * frame].reshape(n_frames, frame)).mean(axis=1)
        quiet = np.convolve(energy, np.ones(width), mode="valid")
        first = self._rate * _MIN_PIECE_S // frame
        last = (len(audio) - self._rate * _MIN_REST_MS // 1000) // frame - width
        if last < first:
            return len(audio)
        return int((first + int(np.argmin(quiet[first : last + 1])) + width // 2) * frame)

    def _decode(self, audio: Any) -> str:
        import numpy as np

        if len(audio) < self._rate * _MIN_DECODE_MS // 1000:
            return ""
        started = time.perf_counter()
        stream = self._recognizer.create_stream()
        padding = np.zeros(self._padding_samples, dtype=np.float32)
        stream.accept_waveform(self._rate, np.concatenate([padding, audio, padding]))
        self._recognizer.decode_stream(stream)
        elapsed = time.perf_counter() - started
        self._last_decode_s = elapsed
        self._decode_ms += round(elapsed * 1000)
        self._decoder_updates += 1
        logger.debug(
            "stt.offline.decode audio_ms=%d decode_ms=%d",
            len(audio) * 1000 // self._rate,
            round(elapsed * 1000),
        )
        return " ".join(stream.result.text.split())

    def _joined(self, window_text: str) -> str:
        return " ".join(text for text in (*self._committed, window_text) if text)

    def _show(self, text: str) -> bool:
        if text == self._last_text:
            return False
        self._last_text = text
        self._samples_at_text_change = self._samples_processed if text else None
        return bool(text)

    def _update(self, *, text: str, **fields: Any) -> TranscriptUpdate:
        return TranscriptUpdate(
            text=text,
            decode_ms=self._decode_ms,
            samples_processed=self._samples_processed,
            decoder_updates=self._decoder_updates,
            speech_seen=self._speech_seen,
            samples_since_text_change=(
                None
                if self._samples_at_text_change is None
                else self._samples_processed - self._samples_at_text_change
            ),
            **fields,
        )


class OfflineSpeechToText:
    """One offline model and its stream. A subclass says how to load the model and how to pad it."""

    blocking = True
    provider_id = "sherpa"
    # Silence put before and after the audio of every decode, which each model needs its own amount of.
    padding_ms: int
    # Whether the model loads with the app, or with the first dictation that needs it.
    preload = True

    def __init__(self, config: OfflineSttConfig) -> None:
        self.config = config
        self.model_id = config.model_id
        self.max_utterance_s = config.max_utterance_s
        self._recognizer: Any | None = None
        self._load_error: str | None = None
        self._verified = False
        if self.preload:
            self._load()

    def _create_recognizer(self) -> Any:
        raise NotImplementedError

    def _load(self) -> None:
        try:
            # The hashes are the slow part, and a model freed and loaded again is the same file.
            if not self._verified:
                self.config.validate()
                self._verified = True
            started = time.perf_counter()
            self._recognizer = self._create_recognizer()
            self._create_vad()
            logger.info(
                "stt.offline.loaded model=%s load_ms=%d",
                self.model_id,
                round((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:
            # Keep the API alive for text-only use; readiness reports voice as unavailable.
            message = str(exc)
            if isinstance(exc, ImportError) or "sherpa_onnx" in message:
                message += " Install backend dependencies with `uv sync --group dev`."
            self._load_error = message

    def _create_vad(self) -> Any:
        import sherpa_onnx

        vad_config = sherpa_onnx.VadModelConfig()
        vad_config.silero_vad.model = str(self.config.vad_model)
        vad_config.silero_vad.min_silence_duration = _PAUSE_MS / 1000.0
        vad_config.silero_vad.max_speech_duration = float(self.config.max_utterance_s)
        vad_config.sample_rate = self.config.sample_rate
        return sherpa_onnx.VoiceActivityDetector(vad_config, buffer_size_in_seconds=60)

    def create_stream(self) -> OfflineRecognitionStream:
        if self._recognizer is None and self._load_error is None:
            self._load()
        if self._recognizer is None:
            raise RuntimeError(self._load_error or "STT model is unavailable")
        return OfflineRecognitionStream(
            self._recognizer,
            self._create_vad(),
            self.config.sample_rate,
            end_silence_ms=self.config.end_silence_ms,
            padding_ms=self.padding_ms,
        )

    def health(self) -> tuple[bool, str | None]:
        if self._load_error is not None:
            return False, self._load_error
        if self._recognizer is None:
            # Not loaded yet, or freed for another model: it can load if its files are there.
            try:
                self.config.check_present()
            except FileNotFoundError as exc:
                return False, str(exc)
        return True, None

    def release(self) -> None:
        self._recognizer = None

    def close(self) -> None:
        self.release()
