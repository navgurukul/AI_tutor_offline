"""Compare speech-to-text models on recordings, through the live stream the app uses.

    uv run python -m ai_tutor.tools.compare_stt recordings/*.wav

Each WAV is fed to every model in 20 ms frames, as the browser sends it, then 2 s of silence, so
the dictation ends the way it does in the app. A .txt file of the same name beside a WAV, holding
what was said, gives each model's word error rate. The decoding time is all of a model's decodes
for a recording, its live text included: the processor time it took. Nothing leaves the machine.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np

from ai_tutor.common.profile import load_profile
from ai_tutor.speech import create_speech_to_text

RATE = 16000
FRAME_BYTES = 320 * 2  # 20 ms of PCM16
MODELS = ("canary-180m-flash-int8", "indian-english-zipformer-int8")
_BACKEND = Path(__file__).resolve().parents[3]


def read_wav(path: Path) -> Any:
    """A PCM16 WAV of any rate and channel count, as 16 kHz mono float samples."""
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit PCM audio")
        channels, rate = source.getnchannels(), source.getframerate()
        pcm = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
    audio = pcm.reshape(-1, channels).mean(axis=1) / 32768.0
    if rate != RATE:
        times = np.arange(int(len(audio) * RATE / rate)) / RATE
        audio = np.interp(times, np.arange(len(audio)) / rate, audio)
    return audio.astype(np.float32)


def words(text: str) -> list[str]:
    """Lower case without punctuation; the textbooks' -isation and Canary's -ization are equal."""
    text = re.sub(r"isation\b", "ization", text.lower().replace("-", " "))
    return re.sub(r"[^a-z0-9' ]", " ", text).split()


def word_errors(said: list[str], heard: list[str]) -> int:
    """Words substituted, inserted or dropped: the edit distance between the two lists."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(said, 1):
        diagonal, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (word != other))
    return row[-1]


def transcribe(provider: Any, audio: Any) -> tuple[str, int]:
    """The final transcript of `audio` and the milliseconds spent decoding it."""
    padded = np.concatenate([audio, np.zeros(2 * RATE, dtype=np.float32)])
    pcm = (np.clip(padded, -1, 1) * 32767).astype("<i2").tobytes()
    stream = provider.create_stream()
    try:
        for offset in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
            update = stream.accept_audio(memoryview(pcm[offset : offset + FRAME_BYTES]))
            if update is not None and update.final:
                return update.text, update.decode_ms or 0
        final = stream.finish()
        return final.text, final.decode_ms or 0
    finally:
        stream.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("recordings", nargs="+", type=Path, help="PCM16 WAV files")
    parser.add_argument(
        "--models", nargs="+", default=list(MODELS), help="model ids (default: %(default)s)"
    )
    args = parser.parse_args(argv)

    profile = Path(os.environ.get("AITUTOR_PROFILE", _BACKEND / "profiles" / "dev.toml"))
    values = dict(load_profile(profile).section("speech_to_text"))
    models_dir = Path(os.environ.get("AITUTOR_MODELS_DIR", _BACKEND / "models")).resolve()
    providers = {}
    for model in args.models:
        provider = create_speech_to_text(
            {**values, "model": model, "model_dir": f"{{models}}/stt/{model}"}, models_dir
        )
        ready, hint = provider.health()
        if not ready:
            print(f"{model} is unavailable: {hint}", file=sys.stderr)
            return 1
        providers[model] = provider

    width = max(len(name) for name in (*providers, "said"))
    errors = dict.fromkeys(providers, 0)
    said_words = 0
    try:
        for path in args.recordings:
            audio = read_wav(path)
            reference = path.with_suffix(".txt")
            said = reference.read_text(encoding="utf-8").strip() if reference.is_file() else ""
            print(f"\n{path.name} ({len(audio) / RATE:.1f} s)")
            if said:
                print(f"  {'said':<{width}}  {said}")
                said_words += len(words(said))
            for model, provider in providers.items():
                text, decode_ms = transcribe(provider, audio)
                detail = f"{decode_ms} ms of decoding"
                if said:
                    wrong = word_errors(words(said), words(text))
                    errors[model] += wrong
                    detail += f", {wrong} word{'s' if wrong != 1 else ''} wrong"
                print(f"  {model:<{width}}  {text}  ({detail})")
    finally:
        for provider in providers.values():
            provider.close()
    if said_words:
        print(f"\nWord error rate over {said_words} words said:")
        for model, wrong in errors.items():
            print(f"  {model:<{width}}  {wrong / said_words:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
