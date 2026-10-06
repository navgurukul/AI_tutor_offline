"""Speech: the microphone stream, one-shot transcription, synthesis and voices (03 §4)."""

from fastapi import APIRouter, Response, UploadFile, WebSocket
from pydantic import ValidationError

from ai_tutor.api import stubs
from ai_tutor.api.schemas.speech import (
    FinalReason,
    SttSpeechStarted,
    SttStart,
    SttStop,
    Transcript,
    TtsRequest,
    VoiceList,
)

router = APIRouter(prefix="/speech", tags=["speech"])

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
async def synthesize(body: TtsRequest) -> Response:
    audio, duration_ms = stubs.silent_wav(body.text)
    headers = {"X-Audio-Duration-Ms": str(duration_ms), "X-Synthesis-Ms": "0"}
    return Response(audio, media_type="audio/wav", headers=headers)


@router.get("/voices", operation_id="listVoices")
async def list_voices() -> VoiceList:
    return VoiceList(voices=stubs.voices())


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
