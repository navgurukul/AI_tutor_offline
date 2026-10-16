from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from ai_tutor.speech import TranscriptUpdate
from ai_tutor.tools import compare_stt


def test_words_ignore_case_punctuation_hyphens_and_british_spelling() -> None:
    assert compare_stt.words("Mohenjo-daro's civilisation, Gandhiji!") == [
        "mohenjo",
        "daro's",
        "civilization",
        "gandhiji",
    ]


def test_word_errors_count_substitutions_insertions_and_deletions() -> None:
    said = compare_stt.words("Why did Gandhiji start the movement")

    assert compare_stt.word_errors(said, said) == 0
    assert compare_stt.word_errors(said, compare_stt.words("Why Gandhi started the movement")) == 3
    assert compare_stt.word_errors(said, []) == len(said)


def _write_wav(path: Path, samples: np.ndarray, rate: int, channels: int) -> None:
    with wave.open(str(path), "wb") as target:
        target.setnchannels(channels)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(samples.astype("<i2").tobytes())


def test_a_stereo_recording_at_another_rate_is_read_as_16_khz_mono(tmp_path: Path) -> None:
    path = tmp_path / "phone.wav"
    left_right = np.tile(np.array([8192, 0], dtype=np.int16), 8000)  # 1 s at 8 kHz
    _write_wav(path, left_right, 8000, 2)

    audio = compare_stt.read_wav(path)

    assert len(audio) == 16000
    assert np.allclose(audio, 0.125)


class _Stream:
    def accept_audio(self, samples: memoryview) -> TranscriptUpdate:
        del samples
        return TranscriptUpdate(text="Why did Gandhi start?", final=True, decode_ms=12)

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        return TranscriptUpdate(text="", final=True, reason=reason)

    def close(self) -> None:
        return None


class _Provider:
    def create_stream(self) -> _Stream:
        return _Stream()

    def health(self) -> tuple[bool, str | None]:
        return True, None

    def close(self) -> None:
        return None


def test_each_model_is_scored_against_what_was_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = tmp_path / "profile.toml"
    profile.write_text('[speech_to_text]\nprovider = "sherpa"\n', encoding="utf-8")
    monkeypatch.setenv("AITUTOR_PROFILE", str(profile))
    asked: list[str] = []

    def create(values: dict[str, object], models_dir: Path) -> _Provider:
        asked.append(str(values["model"]))
        assert values["model_dir"] == f"{{models}}/stt/{values['model']}"
        return _Provider()

    monkeypatch.setattr(compare_stt, "create_speech_to_text", create)
    recording = tmp_path / "gandhiji.wav"
    _write_wav(recording, np.zeros(16000, dtype=np.int16), 16000, 1)
    recording.with_suffix(".txt").write_text("Why did Gandhiji start?\n", encoding="utf-8")

    assert compare_stt.main([str(recording), "--models", "first", "second"]) == 0

    out = capsys.readouterr().out
    assert asked == ["first", "second"]
    assert "said    Why did Gandhiji start?" in out
    assert "first   Why did Gandhi start?  (12 ms of decoding, 1 word wrong)" in out
    assert "Word error rate over 4 words said:" in out
    assert "second  25.0%" in out
