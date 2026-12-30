"""HTTP speech endpoints for Sherpa recognition and Piper synthesis."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import urllib.parse
import wave
from typing import cast

from fastapi import APIRouter, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from ai_tutor.api import stubs
from ai_tutor.api.routes.v1.speech_stream import stream_router
from ai_tutor.api.schemas.speech import Transcript, TtsRequest, Voice, VoiceList
from ai_tutor.speech import SpeechStreamBusy
from ai_tutor.speech.tts import SpeechUnavailable, TtsService, normalize_speech_segments
from ai_tutor.telemetry import hooks

router = APIRouter(prefix="/speech", tags=["speech"])
router.include_router(stream_router)
SAMPLE_RATE = stubs.STT_SAMPLE_RATE
_logger = logging.getLogger("uvicorn.error")


@router.post("/stt", operation_id="transcribeClip", response_model=None)
async def transcribe_clip(audio: UploadFile, request: Request) -> Transcript | Response:
    """Transcribe a bounded 16 kHz mono PCM WAV clip using the streaming speech provider."""
    service = getattr(request.app.state, "speech_service", None)
    if service is None:
        return _problem(503, "STT_UNAVAILABLE", "Speech recognition is not configured or ready.")
    ready, hint = service.health()
    if not ready:
        return _problem(503, "STT_UNAVAILABLE", hint or "Speech recognition is unavailable.")
    try:
        max_pcm_bytes = SAMPLE_RATE * 2 * 30
        max_wav_bytes = max_pcm_bytes + 64 * 1024
        payload = await audio.read(max_wav_bytes + 1)
        if len(payload) > max_wav_bytes:
            return _problem(400, "BAD_REQUEST", "Audio clips may not exceed 30 seconds.")
        with wave.open(io.BytesIO(payload), "rb") as clip:
            if (
                clip.getnchannels() != 1
                or clip.getsampwidth() != 2
                or clip.getframerate() != SAMPLE_RATE
            ):
                return _problem(400, "BAD_REQUEST", "Expected 16 kHz mono PCM16 WAV audio.")
            if clip.getnframes() > SAMPLE_RATE * 30:
                return _problem(400, "BAD_REQUEST", "Audio clips may not exceed 30 seconds.")
            frames = clip.readframes(clip.getnframes())
            if len(frames) != clip.getnframes() * 2 or len(frames) > max_pcm_bytes:
                return _problem(400, "BAD_REQUEST", "The uploaded WAV payload is incomplete.")
            duration_ms = clip.getnframes() * 1000 // SAMPLE_RATE
    except (wave.Error, EOFError, OSError):
        return _problem(400, "BAD_REQUEST", "The uploaded file is not a valid PCM WAV.")

    try:
        stream = await service.create_stream()
    except SpeechStreamBusy:
        return _problem(503, "STT_BUSY", "Speech recognition is busy.")
    try:
        decode_ms = 0
        for offset in range(0, len(frames), 640):
            update = await service.accept_audio(stream, memoryview(frames[offset : offset + 640]))
            if update and update.decode_ms is not None:
                decode_ms = update.decode_ms
            if update and update.final:
                break
        final = await service.finish(stream)
        decode_ms = max(decode_ms, final.decode_ms or 0)
        hooks.stt_finished(duration_ms, decode_ms)  # telemetry-hook
        return Transcript(
            text=final.text,
            duration_ms=duration_ms,
            decode_ms=decode_ms,
            model=service.model_id,
        )
    finally:
        await service.close_stream(stream)


@router.post(
    "/tts",
    operation_id="synthesize",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def synthesize(body: TtsRequest, request: Request) -> Response:
    turn_id = request.headers.get("x-turn-id", "").strip() or "unknown"
    chunk_id = request.headers.get("x-chunk-id", "").strip() or "unknown"
    result = None
    try:
        service = _tts_service(request)
        result = await run_in_threadpool(
            service.synthesize, body.text, voice_id=body.voice_id, speed=body.speed
        )
        audio = result.audio
        wav_data = _wav_bytes(
            audio.data, audio.sample_rate, audio.channels, audio.sample_width_bytes
        )
        duration_ms = (
            len(audio.data) * 1000 / (audio.sample_rate * audio.channels * audio.sample_width_bytes)
        )
    except Exception as exc:
        payload = {
            "event": "tts_synthesis",
            "turn_id": turn_id,
            "chunk_id": chunk_id,
            "outcome": "error",
            "text_chars": len(body.text),
            "error_type": type(exc).__name__,
            "error_message": "TTS synthesis request failed; exception details are omitted to protect text privacy",
        }
        if exc.__cause__ is not None:
            payload["cause_type"] = type(exc.__cause__).__name__
        if result is not None:
            payload["synthesis_ms"] = round(result.duration_ms, 3)
        _logger.error("%s", json.dumps(payload, separators=(",", ":"), sort_keys=True))
        hooks.tts_finished(len(body.text), None, None, type(exc).__name__)  # telemetry-hook
        raise

    hooks.tts_finished(  # telemetry-hook
        len(body.text), round(result.duration_ms), round(duration_ms), None
    )
    _logger.debug(
        "%s",
        json.dumps(
            {
                "event": "tts_synthesis",
                "turn_id": turn_id,
                "chunk_id": chunk_id,
                "synthesis_ms": round(result.duration_ms, 3),
                "audio_duration_ms": round(duration_ms, 3),
                "outcome": "success",
                "text_chars": len(body.text),
            },
            separators=(",", ":"),
            sort_keys=True,
        ),
    )
    headers = {
        "X-Audio-Duration-Ms": str(round(duration_ms)),
        "X-Synthesis-Ms": str(round(result.duration_ms)),
        "X-Audio-Sha256": hashlib.sha256(wav_data).hexdigest(),
    }
    segments = normalize_speech_segments(body.text)
    if segments:
        headers["X-Speech-Segments"] = urllib.parse.quote(
            json.dumps(segments, separators=(",", ":"))
        )
    return Response(wav_data, media_type="audio/wav", headers=headers)


@router.get("/voices", operation_id="listVoices")
async def list_voices(request: Request) -> VoiceList:
    service = _tts_service(request)
    voices = await run_in_threadpool(service.list_voices)
    return VoiceList(
        voices=[
            Voice(
                voice_id=voice.voice_id,
                name=voice.name,
                language=voice.language,
                sample_rate=voice.sample_rate,
                default=voice.default,
            )
            for voice in voices
        ]
    )


def _tts_service(request: Request) -> TtsService:
    service = cast(TtsService | None, getattr(request.app.state, "tts_service", None))
    if service is None:
        raise SpeechUnavailable("TTS runtime or model is unavailable")
    return service


def _wav_bytes(data: bytes, sample_rate: int, channels: int, sample_width_bytes: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width_bytes)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(data)
    return buffer.getvalue()


def _problem(status: int, code: str, detail: str) -> Response:
    return Response(
        content=json.dumps(
            {
                "type": f"urn:ai-tutor:error:{code.lower().replace('_', '-')}",
                "title": "Speech request failed",
                "status": status,
                "code": code,
                "detail": detail,
            }
        ),
        status_code=status,
        media_type="application/problem+json",
    )
