"""Official Piper Python runtime adapter for the provider-independent speech port."""

import time
from collections.abc import Callable, Iterable
from typing import Protocol, cast

from ai_tutor.speech.providers.piper.config import PiperConfig
from ai_tutor.speech.tts import AudioClip, SpeechUnavailable, Voice


class _PiperAudioChunk(Protocol):
    sample_rate: int
    sample_width: int
    sample_channels: int
    audio_int16_bytes: bytes


class PiperProvider:
    """Loads one Piper voice and reuses its resident ONNX session for each request."""

    def __init__(self, config: PiperConfig) -> None:
        self.config = config
        if not config.model_path.is_file():
            raise SpeechUnavailable(f"TTS model file is missing: {config.model_path}")
        if not config.config_path.is_file():
            raise SpeechUnavailable(f"TTS model config file is missing: {config.config_path}")

        started = time.monotonic()
        try:
            from piper import PiperVoice
        except ImportError as exc:
            raise SpeechUnavailable(
                "Piper runtime is not installed; install the speech-piper extra"
            ) from exc

        try:
            self._voice = PiperVoice.load(
                model_path=config.model_path,
                config_path=config.config_path,
            )
        except Exception as exc:
            raise SpeechUnavailable("Piper could not load the configured model and config") from exc
        self.initialization_ms = (time.monotonic() - started) * 1000
        self.last_first_audio_ms: float | None = None

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> AudioClip:
        if voice_id is not None and voice_id != self.config.voice_id:
            raise ValueError(f"voice_id is not available: {voice_id}")
        if not 0.5 <= speed <= 2.0:
            raise ValueError("speed must be between 0.5 and 2.0")

        try:
            from piper import SynthesisConfig

            synthesis_config = SynthesisConfig(length_scale=1.0 / speed)
            synthesis_started = time.monotonic()
            self.last_first_audio_ms = None
            chunks = self._voice.synthesize(text, syn_config=synthesis_config)
            return _audio_clip(
                chunks,
                on_first_chunk=lambda: setattr(
                    self, "last_first_audio_ms", (time.monotonic() - synthesis_started) * 1000
                ),
            )
        except ValueError:
            raise
        except Exception as exc:
            raise SpeechUnavailable("Piper synthesis failed") from exc

    def list_voices(self) -> tuple[Voice, ...]:
        return (
            Voice(
                voice_id=self.config.voice_id,
                name=self.config.voice_name,
                language=self.config.language,
                sample_rate=self._voice.config.sample_rate,
                default=True,
            ),
        )


def _audio_clip(
    chunks: Iterable[object], *, on_first_chunk: Callable[[], None] | None = None
) -> AudioClip:
    data = bytearray()
    sample_rate: int | None = None
    sample_width: int | None = None
    channels: int | None = None
    try:
        for item in chunks:
            chunk = cast(_PiperAudioChunk, item)
            if on_first_chunk is not None and sample_rate is None:
                on_first_chunk()
            chunk_rate = int(chunk.sample_rate)
            chunk_width = int(chunk.sample_width)
            chunk_channels = int(chunk.sample_channels)
            chunk_data = bytes(chunk.audio_int16_bytes)
            if sample_rate is None:
                sample_rate, sample_width, channels = chunk_rate, chunk_width, chunk_channels
            elif (chunk_rate, chunk_width, chunk_channels) != (
                sample_rate,
                sample_width,
                channels,
            ):
                raise SpeechUnavailable("Piper returned inconsistent audio metadata")
            data.extend(chunk_data)
    except SpeechUnavailable:
        raise
    except Exception as exc:
        raise SpeechUnavailable("Piper returned invalid audio data") from exc

    if not data or sample_rate is None or sample_width is None or channels is None:
        raise SpeechUnavailable("Piper returned no audio")
    return AudioClip(
        data=bytes(data),
        sample_rate=sample_rate,
        channels=channels,
        sample_width_bytes=sample_width,
    )
