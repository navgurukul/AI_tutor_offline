"""Speech: the microphone stream, one-shot transcription, synthesis and voices (03 §4)."""

import io
import json
import logging
import wave

from fastapi import APIRouter, Request, Response, UploadFile, WebSocket
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from ai_tutor.api import stubs
from ai_tutor.api.schemas.speech import (
    FinalReason,
    SttSpeechStarted,
    SttStart,
    SttStop,
    Transcript,
    TtsRequest,
    Voice,
    VoiceList,
)
from ai_tutor.speech import SpeechService, SpeechUnavailable

router = APIRouter(prefix="/speech", tags=["speech"])
# Uvicorn configures this logger at INFO with its terminal handler; app-specific
# logger names are otherwise filtered by Uvicorn's default logging configuration.
_logger = logging.getLogger("uvicorn.error")

CLOSE_NORMAL = 1000
CLOSE_BAD_START = 4400
_BYTES_PER_MS = stubs.STT_SAMPLE_RATE * 2 // 1000  # 16-bit mono PCM


@router.websocket("/stt/stream")
async def stream_transcription(websocket: WebSocket) -> None:
    """One utterance per connection: `start`, PCM16 frames, then the `final` transcript."""
    # The Origin check (09 §3) belongs to the security middleware, which does not exist yet.
    await websocket.accept()
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        return
    try:
        SttStart.model_validate_json(message.get("text") or "")
    except ValidationError:
        await websocket.close(code=CLOSE_BAD_START)
        return
    await websocket.send_text(stubs.stt_ready().model_dump_json())

    utterance = await _receive_utterance(websocket)
    if utterance is None:
        return
    reason, audio_ms = utterance
    await websocket.send_text(stubs.stt_final(reason, audio_ms).model_dump_json())
    await websocket.close(code=CLOSE_NORMAL)


@router.post("/stt", operation_id="transcribeClip")
async def transcribe_clip(audio: UploadFile) -> Transcript:
    return stubs.transcript()


@router.post(
    "/tts",
    operation_id="synthesize",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def synthesize(body: TtsRequest, request: Request) -> Response:
    turn_id = _correlation_id(request, "x-turn-id")
    chunk_id = _correlation_id(request, "x-chunk-id")
    result = None
    try:
        service = _speech_service(request)
        result = await run_in_threadpool(
            service.synthesize,
            body.text,
            voice_id=body.voice_id,
            speed=body.speed,
        )
        audio = result.audio
        wav_data = _wav_bytes(
            audio.data, audio.sample_rate, audio.channels, audio.sample_width_bytes
        )
        duration_ms = len(audio.data) * 1000 / (
            audio.sample_rate * audio.channels * audio.sample_width_bytes
        )
    except Exception as exc:
        payload = {
            "event": "tts_synthesis",
            "turn_id": turn_id,
            "chunk_id": chunk_id,
            "outcome": "error",
            "text_chars": len(body.text),
            "error_type": type(exc).__name__,
            "error_message": _safe_error_message(),
        }
        if exc.__cause__ is not None:
            payload["cause_type"] = type(exc.__cause__).__name__
        if result is not None:
            payload["synthesis_ms"] = round(result.duration_ms, 3)
        _logger.error("%s", json.dumps(payload, separators=(",", ":"), sort_keys=True))
        raise

    _logger.info(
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
    }
    return Response(wav_data, media_type="audio/wav", headers=headers)


def _correlation_id(request: Request, header_name: str) -> str:
    return request.headers.get(header_name, "").strip() or "unknown"


def _safe_error_message() -> str:
    # Avoid echoing exception strings, which can include provider input in edge cases.
    return "TTS synthesis request failed; exception details are omitted to protect text privacy"


@router.get("/voices", operation_id="listVoices")
async def list_voices(request: Request) -> VoiceList:
    service = _speech_service(request)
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


def _speech_service(request: Request) -> SpeechService:
    service = getattr(request.app.state, "speech_service", None)
    if service is None:
        raise SpeechUnavailable("TTS runtime or model is unavailable") from getattr(
            request.app.state, "speech_error", None
        )
    return service


def _wav_bytes(data: bytes, sample_rate: int, channels: int, sample_width_bytes: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width_bytes)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(data)
    return buffer.getvalue()


async def _receive_utterance(websocket: WebSocket) -> tuple[FinalReason, int] | None:
    """Reads audio until the student taps Send or the stub's utterance length is reached.

    Returns why it ended and how many milliseconds of audio arrived, or None if the UI left.
    """
    audio_bytes = 0
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return None
        frame = message.get("bytes")
        if frame is None:
            if _is_stop(message.get("text")):
                return "stop", audio_bytes // _BYTES_PER_MS
            continue
        if audio_bytes == 0:
            await websocket.send_text(SttSpeechStarted(at_ms=0).model_dump_json())
        audio_bytes += len(frame)
        if audio_bytes // _BYTES_PER_MS >= stubs.UTTERANCE_MS:
            return "silence", audio_bytes // _BYTES_PER_MS


def _is_stop(text: str | None) -> bool:
    try:
        SttStop.model_validate_json(text or "")
    except ValidationError:
        return False
    return True
