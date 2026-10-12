"""HTTP speech endpoints, including one-shot STT and synthesis stubs."""

from __future__ import annotations

import io
import json
import wave

from fastapi import APIRouter, Request, Response, UploadFile
from ai_tutor.api import stubs
from ai_tutor.api.routes.v1.speech_stream import stream_router
from ai_tutor.api.schemas.speech import Transcript, TtsRequest, VoiceList
from ai_tutor.speech import SpeechStreamBusy

router = APIRouter(prefix="/speech", tags=["speech"])
router.include_router(stream_router)
SAMPLE_RATE = stubs.STT_SAMPLE_RATE


@router.post("/stt", operation_id="transcribeClip", response_model=Transcript)
async def transcribe_clip(audio: UploadFile, request: Request):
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
async def synthesize(body: TtsRequest) -> Response:
    audio, duration_ms = stubs.silent_wav(body.text)
    headers = {"X-Audio-Duration-Ms": str(duration_ms), "X-Synthesis-Ms": "0"}
    return Response(audio, media_type="audio/wav", headers=headers)


@router.get("/voices", operation_id="listVoices")
async def list_voices() -> VoiceList:
    return VoiceList(voices=stubs.voices())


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
