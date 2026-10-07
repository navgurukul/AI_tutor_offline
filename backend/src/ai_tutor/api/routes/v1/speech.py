"""Speech: the microphone stream, one-shot transcription, synthesis and voices (03 §4)."""

import asyncio
import io
import json
import logging
import os
import secrets
import time
import wave
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ai_tutor.api import stubs
from ai_tutor.api.schemas.speech import (
    FinalReason,
    SttFinal,
    SttPartial,
    SttReady,
    SttSpeechStarted,
    SttStart,
    SttStop,
    Transcript,
    TtsRequest,
    VoiceList,
)
from ai_tutor.speech.protocol import validate_pcm_frame
from ai_tutor.speech.latency_log import append_latency_record
from ai_tutor.speech.service import SpeechStreamBusy

# Uvicorn's configured error logger is the terminal sink in the dev/runtime setup.
logger = logging.getLogger("uvicorn.error")

router = APIRouter(prefix="/speech", tags=["speech"])

CLOSE_NORMAL = 1000
CLOSE_BAD_START = 4400
SAMPLE_RATE = stubs.STT_SAMPLE_RATE
_BYTES_PER_MS = stubs.STT_SAMPLE_RATE * 2 // 1000  # 16-bit mono PCM


@router.websocket("/stt/stream")
async def stream_transcription(websocket: WebSocket) -> None:
    """One utterance per connection: `start`, PCM16 frames, then the `final` transcript."""
    if websocket.headers.get("origin") not in _allowed_origins():
        await websocket.close(code=1008, reason="Origin is not allowed")
        return
    await websocket.accept()
    service = websocket.app.state.speech_service
    session_id = secrets.token_hex(4)
    stream = None
    audio_bytes = 0
    frame_count = 0
    ws_open = time.perf_counter()
    session_started_at = datetime.now(timezone.utc)
    first_audio: float | None = None
    speech_start: float | None = None
    first_partial: float | None = None
    final_at: float | None = None
    sherpa_decode_ms: int | None = None
    endpoint_detected_at: float | None = None
    endpoint_trigger: str | None = None
    endpoint_audio_duration_ms: int | None = None
    provider_samples_processed = 0
    decoder_updates = 0
    finish_padding_samples = 0
    partial_updates = 0
    latest_transcript = ""
    vad_speaking: bool | None = None
    speech_seen = False
    samples_since_text_change: int | None = None
    final_reason = "incomplete"
    error_reason: str | None = None
    final_transcript: str | None = None
    completed = False
    _stt_log(logging.INFO, "[STT][WS] connection opened session=%s", session_id)

    async def send_final(
        text: str,
        reason: FinalReason,
        decode_ms: int,
        end_reason: str | None = None,
        sherpa_endpoint: bool = False,
        endpoint_at: float | None = None,
    ) -> None:
        nonlocal completed, final_at, final_reason, endpoint_detected_at
        nonlocal sherpa_decode_ms, final_transcript
        final_at = time.perf_counter()
        completed = True
        final_transcript = text
        if endpoint_at is not None:
            endpoint_detected_at = endpoint_at
        sherpa_decode_ms = decode_ms
        final_reason = end_reason or reason
        _stt_log(
            logging.INFO,
            '[STT][SHERPA] final session=%s final_reason=%s contract_reason=%s '
            'partial_updates=%d transcript_mode=replace pcm_samples_received=%d '
            'sherpa_samples_processed=%d finish_padding_samples=%d decoder_updates=%d text=%r',
            session_id,
            final_reason,
            reason,
            partial_updates,
            audio_bytes // 2,
            provider_samples_processed,
            finish_padding_samples,
            decoder_updates,
            text[:160],
        )
        await _send_final(websocket, text, reason, audio_bytes, decode_ms)
        _stt_log(logging.INFO, "[STT][WS] transcript sent session=%s type=final", session_id)

    try:
        try:
            message = await asyncio.wait_for(websocket.receive(), timeout=10)
        except asyncio.TimeoutError:
            error_reason = "start_timeout"
            await _send_ws_error(websocket, "STT_BAD_START", "Send a start message first.")
            await websocket.close(code=CLOSE_BAD_START)
            return
        if message["type"] == "websocket.disconnect":
            final_reason = "client_disconnect"
            error_reason = "client_disconnect"
            _stt_log(
                logging.INFO,
                "[STT][WS] disconnected session=%s final_reason=client_disconnect",
                session_id,
            )
            return
        try:
            start = SttStart.model_validate_json(message.get("text") or "")
        except ValidationError:
            error_reason = "bad_start"
            await _send_ws_error(websocket, "STT_BAD_START", "Expected start at 16000 Hz.")
            await websocket.close(code=CLOSE_BAD_START)
            return
        if start.language not in {"en", "en-IN"}:
            error_reason = "unsupported_language"
            await _send_ws_error(
                websocket, "STT_LANGUAGE_UNAVAILABLE", "Only Indian English is enabled."
            )
            await websocket.close(code=CLOSE_BAD_START)
            return

        ready, hint = service.health()
        if not ready:
            error_reason = "stt_unavailable"
            await _send_ws_error(websocket, "STT_UNAVAILABLE", hint or "STT is unavailable.")
            await websocket.close(code=4503)
            return
        stream_create_started = time.perf_counter()
        try:
            stream = await service.create_stream()
        except SpeechStreamBusy:
            error_reason = "stt_busy"
            await _send_ws_error(websocket, "STT_BUSY", "Another speech stream is active.")
            await websocket.close(code=1008)
            return
        stream_created_at = time.perf_counter()
        await websocket.send_text(
            SttReady(model=service.model_id, sample_rate=SAMPLE_RATE).model_dump_json()
        )
        _stt_log(
            logging.INFO,
            "[STT][WS] ready sent session=%s stream_create_ms=%d connection_elapsed_ms=%d",
            session_id,
            round((stream_created_at - stream_create_started) * 1000),
            round((time.perf_counter() - ws_open) * 1000),
        )
        config = getattr(getattr(service, "stt", None), "config", None)
        endpoint_rules = getattr(getattr(service, "stt", None), "endpoint_rules", None)
        if config is not None and endpoint_rules is not None:
            _stt_log(
                logging.INFO,
                "[STT][CONFIG] session=%s rule1_min_trailing_silence=%.3fs "
                "rule2_min_trailing_silence=%.3fs rule3_min_utterance_length=%.3fs "
                "vad_silence=%.3fs model=%s",
                session_id,
                endpoint_rules["rule1_min_trailing_silence"],
                endpoint_rules["rule2_min_trailing_silence"],
                endpoint_rules["rule3_min_utterance_length"],
                config.vad_min_silence_ms / 1000,
                service.model_id,
            )

        speech_started = False
        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(), timeout=10 if audio_bytes == 0 else None
                )
            except asyncio.TimeoutError:
                error_reason = "no_audio_timeout"
                await _send_ws_error(
                    websocket, "STT_NO_AUDIO", "No microphone audio arrived within 10 seconds."
                )
                await websocket.close(code=1000)
                return
            if message["type"] == "websocket.disconnect":
                final_reason = "client_disconnect"
                error_reason = "client_disconnect"
                _stt_log(
                    logging.INFO,
                    "[STT][WS] disconnected session=%s final_reason=client_disconnect",
                    session_id,
                )
                return
            if message.get("text") is not None:
                if not _is_stop(message["text"]):
                    error_reason = "bad_message"
                    await _send_ws_error(websocket, "STT_BAD_MESSAGE", "Expected a stop message.")
                    await websocket.close(code=CLOSE_BAD_START)
                    return
                result = await service.finish(stream)
                provider_samples_processed = result.samples_processed
                decoder_updates = result.decoder_updates
                finish_padding_samples = result.finish_padding_samples
                await send_final(
                    result.text, result.reason or "stop", result.decode_ms or 0
                )
                await websocket.close(code=CLOSE_NORMAL)
                return

            frame = message.get("bytes")
            if not _valid_pcm_frame(frame):
                error_reason = "bad_audio"
                await _send_ws_error(
                    websocket,
                    "STT_BAD_AUDIO",
                    "Frames must contain 20-100 ms of mono PCM16LE audio.",
                )
                await websocket.close(code=CLOSE_BAD_START)
                return
            now = time.perf_counter()
            if first_audio is None:
                first_audio = now
                _stt_log(logging.INFO, "[STT][WS] first audio frame received session=%s", session_id)
            frame_count += 1
            audio_bytes += len(frame)
            if audio_bytes > service.stt_max_utterance_bytes:
                result = await service.finish(stream, reason="max_length")
                provider_samples_processed = result.samples_processed
                decoder_updates = result.decoder_updates
                finish_padding_samples = result.finish_padding_samples
                await send_final(
                    result.text, "max_length", result.decode_ms or 0
                )
                await websocket.close(code=CLOSE_NORMAL)
                return

            update = await service.accept_audio(stream, memoryview(frame))
            if update is not None:
                provider_samples_processed = update.samples_processed
                decoder_updates = update.decoder_updates
                finish_padding_samples = update.finish_padding_samples
                vad_speaking = update.vad_speaking
                speech_seen = update.speech_seen
                samples_since_text_change = update.samples_since_text_change
                if update.text or update.final:
                    latest_transcript = update.text
                if update.speech_started and not speech_started:
                    speech_started = True
                    speech_start = time.perf_counter()
                    _stt_log(
                        logging.INFO,
                        "[STT][VAD] speech started session=%s t_ms=%d",
                        session_id,
                        _elapsed_ms(ws_open, speech_start),
                    )
                    await websocket.send_text(
                        SttSpeechStarted(at_ms=_elapsed_ms(ws_open, speech_start) or 0).model_dump_json()
                    )
                if update.final and update.end_reason in {"vad_silence", "sherpa_endpoint"}:
                    endpoint_detected_at = update.endpoint_detected_at or time.perf_counter()
                    endpoint_trigger = (
                        "VAD" if update.end_reason == "vad_silence" else "Sherpa"
                    )
                    endpoint_audio_duration_ms = round(
                        update.samples_processed / SAMPLE_RATE * 1000
                    )
                    ms_since_text_change = (
                        round(update.samples_since_text_change / SAMPLE_RATE * 1000)
                        if update.samples_since_text_change is not None
                        else None
                    )
                    _stt_log(
                        logging.INFO,
                        "[STT][ENDPOINT] session=%s trigger=%s inferred_rule=%s "
                        "speech_detected=%s vad_speaking=%s text_length=%d "
                        "pcm_samples=%d audio_ms=%d ms_since_transcript_change=%s "
                        "decoder_updates=%d sherpa_endpoint=%s",
                        session_id,
                        endpoint_trigger,
                        update.sherpa_endpoint_rule,
                        update.speech_seen,
                        update.vad_speaking,
                        len(update.text),
                        update.samples_processed,
                        endpoint_audio_duration_ms,
                        ms_since_text_change,
                        update.decoder_updates,
                        update.sherpa_endpoint,
                    )
                if frame_count % 50 == 0:
                    ms_since_text_change = (
                        round(samples_since_text_change / SAMPLE_RATE * 1000)
                        if samples_since_text_change is not None
                        else None
                    )
                    _stt_log(
                        logging.INFO,
                        "[STT][AUDIO] progress session=%s trigger=none pcm_blocks=%d "
                        "pcm_samples_received=%d audio_ms=%d speech_seen=%s vad_speaking=%s "
                        "text_length=%d ms_since_transcript_change=%s decoder_updates=%d",
                        session_id,
                        frame_count,
                        audio_bytes // 2,
                        audio_bytes // _BYTES_PER_MS,
                        speech_seen,
                        vad_speaking,
                        len(latest_transcript),
                        ms_since_text_change,
                        decoder_updates,
                    )
                if update.speech_ended:
                    _stt_log(
                        logging.INFO,
                        "[STT][VAD] speech ended session=%s reason=%s "
                        "sherpa_endpoint_also_detected=%s",
                        session_id,
                        update.end_reason or "vad_silence",
                        update.sherpa_endpoint,
                    )
                if update.final:
                    await send_final(
                        update.text,
                        update.reason or "silence",
                        update.decode_ms or 0,
                        update.end_reason,
                        update.sherpa_endpoint,
                        update.endpoint_detected_at,
                    )
                    await websocket.close(code=CLOSE_NORMAL)
                    return
                if update.text:
                    partial_updates += 1
                    if first_partial is None:
                        first_partial = time.perf_counter()
                    _stt_log(
                        logging.INFO,
                        '[STT][SHERPA] partial session=%s revision=%d transcript_mode=replace '
                        'pcm_samples_received=%d sherpa_samples_processed=%d decoder_updates=%d text=%r',
                        session_id,
                        partial_updates,
                        audio_bytes // 2,
                        provider_samples_processed,
                        decoder_updates,
                        update.text[:160],
                    )
                    await websocket.send_text(SttPartial(text=update.text).model_dump_json())
                    _stt_log(logging.INFO, "[STT][WS] transcript sent session=%s type=partial", session_id)
    except WebSocketDisconnect:
        final_reason = "client_disconnect"
        _stt_log(
            logging.INFO,
            "[STT][WS] disconnected session=%s final_reason=client_disconnect",
            session_id,
        )
        return
    except Exception as exc:
        final_reason = "server_error"
        error_reason = type(exc).__name__
        _stt_log(logging.ERROR, "[STT][WS] failed session=%s", session_id, exc_info=True)
        try:
            await _send_ws_error(websocket, "STT_ERROR", "Speech recognition failed.")
            await websocket.close(code=1011)
        except RuntimeError:
            pass
    finally:
        cleanup_error: Exception | None = None
        if stream is not None:
            try:
                await service.close_stream(stream)
            except Exception as exc:
                cleanup_error = exc
                error_reason = error_reason or type(exc).__name__
                if final_reason == "incomplete":
                    final_reason = "stream_cleanup_error"
        closed_at = time.perf_counter()
        timestamps = {
            "websocket_open_ms": 0,
            "first_audio_received_ms": _elapsed_ms(ws_open, first_audio),
            "speech_started_ms": _elapsed_ms(ws_open, speech_start),
            "first_partial_ms": _elapsed_ms(ws_open, first_partial),
            "final_ms": _elapsed_ms(ws_open, final_at),
            "websocket_close_ms": _elapsed_ms(ws_open, closed_at),
        }
        latency = {
            "session": session_id,
            "monotonic_elapsed_ms": timestamps,
            "first_audio_to_speech_start_ms": _elapsed_ms(first_audio, speech_start),
            "speech_start_to_first_partial_ms": _elapsed_ms(speech_start, first_partial),
            "speech_start_to_final_ms": _elapsed_ms(speech_start, final_at),
            "first_audio_to_first_partial_ms": _elapsed_ms(first_audio, first_partial),
            "first_audio_to_final_ms": _elapsed_ms(first_audio, final_at),
            "total_session_duration_ms": _elapsed_ms(ws_open, closed_at),
            "speech_start_to_endpoint_ms": _elapsed_ms(speech_start, endpoint_detected_at),
            "endpoint_wait_ms": _elapsed_ms(endpoint_detected_at, final_at),
            "endpoint_audio_duration_ms": endpoint_audio_duration_ms,
            "endpoint_trigger": endpoint_trigger,
            "sherpa_decode_ms": sherpa_decode_ms,
            "pcm_blocks_received": frame_count,
            "pcm_samples_received": audio_bytes // 2,
            "sherpa_samples_processed": provider_samples_processed,
            "finish_padding_samples": finish_padding_samples,
            "decoder_updates": decoder_updates,
            "partial_updates": partial_updates,
            "final_reason": final_reason,
        }
        _stt_log(logging.INFO, "[STT][LATENCY] %s", latency)
        _stt_log(
            logging.INFO,
            "[STT][WS] connection closed session=%s completed=%s final_reason=%s "
            "pcm_blocks=%d pcm_samples=%d audio_duration_ms=%d monotonic_total_ms=%d",
            session_id,
            completed,
            final_reason,
            frame_count,
            audio_bytes // 2,
            round(audio_bytes // 2 / SAMPLE_RATE * 1000),
            round((closed_at - ws_open) * 1000),
        )
        def elapsed_timestamp(event_at: float | None) -> str | None:
            if event_at is None:
                return None
            return (
                session_started_at + timedelta(seconds=event_at - ws_open)
            ).isoformat()
        provider = getattr(service, "provider_id", None) or getattr(
            getattr(service, "stt", None), "provider_id", None
        )
        if provider is None:
            provider = type(getattr(service, "stt", service)).__name__
        record = {
            "session_id": session_id,
            "timestamp": session_started_at.isoformat(),
            "status": (
                "disconnected"
                if final_reason == "client_disconnect"
                else "error"
                if error_reason
                else "completed"
                if completed
                else "incomplete"
            ),
            "provider": provider,
            "model": getattr(service, "model_id", None),
            "stream_start_timestamp": elapsed_timestamp(ws_open),
            "first_pcm_timestamp": elapsed_timestamp(first_audio),
            "speech_detected_timestamp": elapsed_timestamp(speech_start),
            "first_partial_transcript_timestamp": elapsed_timestamp(first_partial),
            "final_transcript_timestamp": elapsed_timestamp(final_at),
            "sherpa_endpoint_timestamp": elapsed_timestamp(endpoint_detected_at),
            "websocket_close_timestamp": elapsed_timestamp(closed_at),
            "audio_duration_ms": round(audio_bytes // 2 / SAMPLE_RATE * 1000),
            "pcm_frames_received": frame_count,
            "pcm_samples_received": audio_bytes // 2,
            "latency_stream_start_to_first_pcm_ms": _elapsed_ms(ws_open, first_audio),
            "latency_first_pcm_to_speech_detected_ms": _elapsed_ms(first_audio, speech_start),
            "latency_speech_detected_to_first_partial_ms": _elapsed_ms(
                speech_start, first_partial
            ),
            "latency_speech_detected_to_final_transcript_ms": _elapsed_ms(
                speech_start, final_at
            ),
            "total_stream_session_latency_ms": _elapsed_ms(ws_open, closed_at),
            "latency_speech_detected_to_sherpa_endpoint_ms": _elapsed_ms(
                speech_start, endpoint_detected_at
            ),
            "endpoint_finalization_latency_ms": _elapsed_ms(
                endpoint_detected_at, final_at
            ),
            "endpoint_audio_duration_ms": endpoint_audio_duration_ms,
            "endpoint_trigger": endpoint_trigger,
            "sherpa_decode_ms": sherpa_decode_ms,
            "sherpa_samples_processed": provider_samples_processed,
            "decoder_updates": decoder_updates,
            "partial_updates": partial_updates,
            "finalization_reason": final_reason,
            "error_reason": error_reason,
            "final_transcript": final_transcript,
        }
        try:
            append_latency_record(record)
        except (OSError, TypeError, ValueError):
            _stt_log(
                logging.ERROR,
                "[STT][LATENCY] could not append persistent latency record session=%s",
                session_id,
                exc_info=True,
            )
        if cleanup_error is not None:
            raise cleanup_error


@router.post("/stt", operation_id="transcribeClip", response_model=Transcript)
async def transcribe_clip(audio: UploadFile, request: Request):
    """Transcribe a bounded 16 kHz mono PCM WAV clip using the streaming speech provider."""
    service = request.app.state.speech_service
    ready, hint = service.health()
    if not ready:
        return _problem(503, "STT_UNAVAILABLE", hint or "Speech recognition is unavailable.")
    try:
        payload = await audio.read(16000 * 2 * 30 + 1)
        if len(payload) > 16000 * 2 * 30:
            return _problem(400, "BAD_REQUEST", "Audio clips may not exceed 30 seconds.")
        with wave.open(io.BytesIO(payload), "rb") as clip:
            if (
                clip.getnchannels() != 1
                or clip.getsampwidth() != 2
                or clip.getframerate() != SAMPLE_RATE
            ):
                return _problem(400, "BAD_REQUEST", "Expected 16 kHz mono PCM16 WAV audio.")
            frames = clip.readframes(clip.getnframes())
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


def _allowed_origins() -> set[str]:
    defaults = "http://127.0.0.1:8756,http://localhost:8756,http://127.0.0.1:5173"
    return {origin.strip() for origin in os.getenv("AITUTOR_ALLOWED_ORIGINS", defaults).split(",")}

def _valid_pcm_frame(frame: bytes | None) -> bool:
    return validate_pcm_frame(frame) is None


async def _send_ws_error(websocket: WebSocket, code: str, detail: str) -> None:
    await websocket.send_text(json.dumps({"type": "error", "code": code, "detail": detail}))


async def _send_final(
    websocket: WebSocket,
    text: str,
    reason: FinalReason,
    audio_bytes: int,
    decode_ms: int,
) -> None:
    await websocket.send_text(
        SttFinal(
            text=text,
            reason=reason,
            duration_ms=audio_bytes // _BYTES_PER_MS,
            decode_ms=decode_ms,
        ).model_dump_json()
    )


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


def _is_stop(text: str | None) -> bool:
    try:
        SttStop.model_validate_json(text or "")
    except ValidationError:
        return False
    return True


def _elapsed_ms(start: float | None, end: float | None) -> int | None:
    if start is None or end is None:
        return None
    return round((end - start) * 1000)


def _stt_log(level: int, message: str, *args: object, exc_info: bool = False) -> None:
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    logger.log(level, message + " ts=%s", *args, timestamp, exc_info=exc_info)
