"""Replay labeled PCM WAV fixtures through Sherpa and report WER and latency."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np

from ai_tutor.composition.build import build_speech_service


def normalize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    ref, hyp = normalize(reference), normalize(hypothesis)
    row = list(range(len(hyp) + 1))
    for i, token in enumerate(ref, start=1):
        next_row = [i]
        for j, found in enumerate(hyp, start=1):
            next_row.append(
                min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (token != found))
            )
        row = next_row
    return row[-1], len(ref)


def read_fixture(path: Path) -> bytes:
    with wave.open(str(path), "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2 or source.getframerate() != 16000:
            raise ValueError(f"{path}: expected 16 kHz mono PCM16 WAV")
        return source.readframes(source.getnframes())


async def _evaluate_case(service, case: dict, fixture_root: Path, pace: bool) -> dict:
    audio_path = (fixture_root / case["wav"]).resolve()
    if not audio_path.is_relative_to(fixture_root.resolve()):
        raise ValueError(f"Fixture path escapes evaluation directory: {case['wav']}")
    pcm = read_fixture(audio_path)
    stream = await service.create_stream()
    start = time.perf_counter()
    first_partial_ms = None
    try:
        chunk_bytes = 320 * 2
        for offset in range(0, len(pcm), chunk_bytes):
            frame = memoryview(pcm[offset : offset + chunk_bytes])
            update = await service.accept_audio(stream, frame)
            elapsed = (time.perf_counter() - start) * 1000
            if update and update.text and first_partial_ms is None:
                first_partial_ms = round(elapsed, 1)
            if pace:
                time.sleep(len(frame) / (16000 * 2))
        result = await service.finish(stream)
        final_ms = round((time.perf_counter() - start) * 1000, 1)
    finally:
        await service.close_stream(stream)
    errors, words = word_errors(case["reference"], result.text)
    return {
        "id": case["id"],
        "category": case["category"],
        "reference": case["reference"],
        "hypothesis": result.text,
        "word_errors": errors,
        "reference_words": words,
        "wer": round(errors / words, 4) if words else None,
        "first_partial_ms": first_partial_ms,
        "final_result_ms": final_ms,
        "decode_ms": result.decode_ms,
    }


async def run(manifest_path: Path, pace: bool) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    fixture_root = manifest_path.parent
    cases = manifest.get("cases", [])
    if not cases:
        raise ValueError("Evaluation manifest contains no cases.")
    for case in cases:
        if not case.get("wav") or not case.get("reference"):
            raise ValueError(
                f"Case {case.get('id', '<unknown>')} lacks wav/reference labels; record and label "
                "all cases before calling results an evaluation."
            )
    service = build_speech_service()
    available, hint = service.health()
    if not available:
        raise RuntimeError(f"STT provider unavailable: {hint}")
    try:
        results = [await _evaluate_case(service, case, fixture_root, pace) for case in cases]
    finally:
        service.close()
    total_errors = sum(item["word_errors"] for item in results)
    total_words = sum(item["reference_words"] for item in results)
    return {
        "model_id": service.model_id,
        "model_candidate": True,
        "playback_paced": pace,
        "case_count": len(results),
        "word_errors": total_errors,
        "reference_words": total_words,
        "corpus_wer": round(total_errors / total_words, 4) if total_words else None,
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("cases.json"))
    parser.add_argument("--realtime", action="store_true", help="pace fixture replay like a mic")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    import asyncio

    report = asyncio.run(run(args.manifest, args.realtime))
    encoded = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"STT evaluation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
