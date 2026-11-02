"""WebSocket transport and lifecycle for streamed STT sessions."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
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
)
from ai_tutor.api.settings import ApiSettings
from ai_tutor.speech.metrics import SttSessionMetrics
from ai_tutor.speech import SpeechStreamBusy, append_latency_record_async, validate_pcm_frame
from ai_tutor.tutor.hindi import is_hindi

logger = logging.getLogger("uvicorn.error")
stream_router = APIRouter()
CLOSE_NORMAL = 1000
CLOSE_BAD_START = 4400
SAMPLE_RATE = stubs.STT_SAMPLE_RATE
_BYTES_PER_MS = SAMPLE_RATE * 2 // 1000
# Shown to the student as it is: the language control offers Hindi whatever this laptop holds.
HINDI_SPEECH_NOT_READY = "Hindi speech isn’t ready yet. Please type for now."


@stream_router.websocket("/stt/stream")
async def stream_transcription(websocket: WebSocket) -> None:
    """Validate the browser origin and hand the accepted socket to its session."""
    settings = websocket.app.state.settings
    if websocket.headers.get("origin") not in settings.allowed_origins:
        await websocket.close(code=1008, reason="Origin is not allowed")
        return
    await websocket.accept()
    service = getattr(websocket.app.state, "speech_service", None)
    if service is None:
        await _send_ws_error(websocket, "STT_UNAVAILABLE", "Speech recognition is not configured or ready.")
        await websocket.close(code=4503)
        return
    await SttWebSocketSession(websocket, settings).run()


class SttWebSocketSession:
    """Own protocol coordination, recognition lifecycle, and metrics for one socket."""

    def __init__(self, websocket: WebSocket, settings: ApiSettings) -> None:
        self.websocket = websocket
        self.settings = settings
        self.service = websocket.app.state.speech_service
        self.session_id = secrets.token_hex(4)
        self.metrics = SttSessionMetrics()
        self.language = "en-IN"

    async def run(self) -> None:
        websocket = self.websocket
        settings = self.settings
        service = self.service
        session_id = self.session_id
        metrics = self.metrics
        stream = None
        _stt_log(logging.INFO, "[STT][WS] connection opened session=%s", session_id)

        async def send_final(
            text: str,
            reason: FinalReason,
            decode_ms: int,
            end_reason: str | None = None,
            sherpa_endpoint: bool = False,
            endpoint_at: float | None = None,
        ) -> None:
            metrics.final_at = time.perf_counter()
            metrics.completed = True
            if endpoint_at is not None:
                metrics.endpoint_detected_at = endpoint_at
            metrics.sherpa_decode_ms = decode_ms
            metrics.finalization_reason = end_reason or reason
            _stt_log(
                logging.INFO,
                '[STT][SHERPA] final session=%s final_reason=%s contract_reason=%s '
                'partial_updates=%d pcm_samples_received=%d '
                'sherpa_samples_processed=%d finish_padding_samples=%d decoder_updates=%d',
                session_id,
                metrics.finalization_reason,
                reason,
                metrics.partial_updates,
                metrics.audio_bytes // 2,
                metrics.provider_samples_processed,
                metrics.finish_padding_samples,
                metrics.decoder_updates,
            )
            await _send_final(websocket, text, reason, metrics.audio_bytes, decode_ms)
            _stt_log(logging.INFO, "[STT][WS] transcript sent session=%s type=final", session_id)

        try:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(), timeout=settings.stt_start_timeout_seconds
                )
            except asyncio.TimeoutError:
                metrics.error_reason = "start_timeout"
                await _send_ws_error(websocket, "STT_BAD_START", "Send a start message first.")
                await websocket.close(code=CLOSE_BAD_START)
                return
            if message["type"] == "websocket.disconnect":
                metrics.finalization_reason = "client_disconnect"
                metrics.error_reason = "client_disconnect"
                _stt_log(
                    logging.INFO,
                    "[STT][WS] disconnected session=%s final_reason=client_disconnect",
                    session_id,
                )
                return
            try:
                start = SttStart.model_validate_json(message.get("text") or "")
            except ValidationError:
                metrics.error_reason = "bad_start"
                await _send_ws_error(websocket, "STT_BAD_START", "Expected start at 16000 Hz.")
                await websocket.close(code=CLOSE_BAD_START)
                return
            hindi = is_hindi(start.language)
            if not service.speaks(start.language):
                metrics.error_reason = "unsupported_language"
                await _send_ws_error(
                    websocket,
                    "STT_LANGUAGE_UNAVAILABLE",
                    HINDI_SPEECH_NOT_READY if hindi else "Only English and Hindi are enabled.",
                )
                await websocket.close(code=CLOSE_BAD_START)
                return
            self.language = start.language

            ready, hint = service.health(start.language)
            if not ready:
                metrics.error_reason = "stt_unavailable"
                if hindi:
                    _stt_log(
                        logging.WARNING,
                        "[STT][WS] hindi model unavailable session=%s hint=%s",
                        session_id,
                        hint,
                    )
                    await _send_ws_error(
                        websocket, "STT_LANGUAGE_UNAVAILABLE", HINDI_SPEECH_NOT_READY
                    )
                    await websocket.close(code=CLOSE_BAD_START)
                    return
                await _send_ws_error(websocket, "STT_UNAVAILABLE", hint or "STT is unavailable.")
                await websocket.close(code=4503)
                return
            stream_create_started = time.perf_counter()
            try:
                stream = await service.create_stream(start.language)
            except SpeechStreamBusy:
                metrics.error_reason = "stt_busy"
                await _send_ws_error(websocket, "STT_BUSY", "Another speech stream is active.")
                await websocket.close(code=1008)
                return
            stream_created_at = time.perf_counter()
            await websocket.send_text(
                SttReady(
                    model=service.model_for(start.language), sample_rate=SAMPLE_RATE
                ).model_dump_json()
            )
            _stt_log(
                logging.INFO,
                "[STT][WS] ready sent session=%s stream_create_ms=%d connection_elapsed_ms=%d",
                session_id,
                round((stream_created_at - stream_create_started) * 1000),
                round((time.perf_counter() - metrics.opened_at) * 1000),
            )
            while True:
                try:
                    message = await asyncio.wait_for(
                        websocket.receive(), timeout=settings.stt_idle_timeout_seconds
                    )
                except asyncio.TimeoutError:
                    metrics.finalization_reason = "idle_timeout"
                    metrics.error_reason = "idle_timeout"
                    await _send_ws_error(
                        websocket,
                        "STT_IDLE_TIMEOUT",
                        "No microphone audio or stop message arrived before the idle timeout.",
                    )
                    await websocket.close(code=1000)
                    return
                if message["type"] == "websocket.disconnect":
                    metrics.finalization_reason = "client_disconnect"
                    metrics.error_reason = "client_disconnect"
                    _stt_log(
                        logging.INFO,
                        "[STT][WS] disconnected session=%s final_reason=client_disconnect",
                        session_id,
                    )
                    return
                if message.get("text") is not None:
                    if not _is_stop(message["text"]):
                        metrics.error_reason = "bad_message"
                        await _send_ws_error(websocket, "STT_BAD_MESSAGE", "Expected a stop message.")
                        await websocket.close(code=CLOSE_BAD_START)
                        return
                    result = await service.finish(stream)
                    metrics.observe_finish(result)
                    await send_final(
                        result.text, result.reason or "stop", result.decode_ms or 0
                    )
                    await websocket.close(code=CLOSE_NORMAL)
                    return

                frame = message.get("bytes")
                if not _valid_pcm_frame(frame):
                    metrics.error_reason = "bad_audio"
                    await _send_ws_error(
                        websocket,
                        "STT_BAD_AUDIO",
                        "Frames must contain 20-100 ms of mono PCM16LE audio.",
                    )
                    await websocket.close(code=CLOSE_BAD_START)
                    return
                now = time.perf_counter()
                if metrics.first_audio is None:
                    _stt_log(logging.INFO, "[STT][WS] first audio frame received session=%s", session_id)
                metrics.audio_received(frame, now)
                if metrics.audio_bytes > service.stt_max_utterance_bytes:
                    result = await service.finish(stream, reason="max_length")
                    metrics.observe_finish(result)
                    await send_final(
                        result.text, "max_length", result.decode_ms or 0
                    )
                    await websocket.close(code=CLOSE_NORMAL)
                    return

                update = await service.accept_audio(stream, memoryview(frame))
                if update is not None:
                    metrics.observe_provider_result(update)
                    if update.speech_started and not metrics.speech_started_event_sent:
                        metrics.speech_started_event_sent = True
                        _stt_log(
                            logging.INFO,
                            "[STT][VAD] speech started session=%s t_ms=%d",
                            session_id,
                            metrics.elapsed_ms(metrics.opened_at, metrics.speech_start),
                        )
                        await websocket.send_text(
                            SttSpeechStarted(at_ms=metrics.elapsed_ms(metrics.opened_at, metrics.speech_start) or 0).model_dump_json()
                        )
                    if update.final and update.end_reason in {"vad_silence", "sherpa_endpoint"}:
                        ms_since_text_change = (
                            round(update.samples_since_text_change / SAMPLE_RATE * 1000)
                            if update.samples_since_text_change is not None
                            else None
                        )
                        _stt_log(
                            logging.INFO,
                            "[STT][ENDPOINT] session=%s trigger=%s inferred_rule=%s "
                            "speech_detected=%s vad_speaking=%s "
                            "pcm_samples=%d audio_ms=%d ms_since_transcript_change=%s "
                            "decoder_updates=%d sherpa_endpoint=%s",
                            session_id,
                            metrics.endpoint_trigger,
                            update.sherpa_endpoint_rule,
                            update.speech_seen,
                            update.vad_speaking,
                            update.samples_processed,
                            metrics.endpoint_audio_duration_ms,
                            ms_since_text_change,
                            update.decoder_updates,
                            update.sherpa_endpoint,
                        )
                    if metrics.frame_count % 50 == 0:
                        ms_since_text_change = (
                            round(metrics.samples_since_text_change / SAMPLE_RATE * 1000)
                            if metrics.samples_since_text_change is not None
                            else None
                        )
                        _stt_log(
                            logging.INFO,
                            "[STT][AUDIO] progress session=%s trigger=none pcm_blocks=%d "
                            "pcm_samples_received=%d audio_ms=%d speech_seen=%s vad_speaking=%s "
                            "ms_since_transcript_change=%s decoder_updates=%d",
                            session_id,
                            metrics.frame_count,
                            metrics.audio_bytes // 2,
                            metrics.audio_bytes // _BYTES_PER_MS,
                            metrics.speech_seen,
                            metrics.vad_speaking,
                            ms_since_text_change,
                            metrics.decoder_updates,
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
                        metrics.partial_updates += 1
                        _stt_log(
                            logging.INFO,
                            '[STT][SHERPA] partial session=%s revision=%d '
                            'pcm_samples_received=%d sherpa_samples_processed=%d decoder_updates=%d',
                            session_id,
                            metrics.partial_updates,
                            metrics.audio_bytes // 2,
                            metrics.provider_samples_processed,
                            metrics.decoder_updates,
                        )
                        await websocket.send_text(SttPartial(text=update.text).model_dump_json())
                        _stt_log(logging.INFO, "[STT][WS] transcript sent session=%s type=partial", session_id)
        except WebSocketDisconnect:
            metrics.finalization_reason = "client_disconnect"
            _stt_log(
                logging.INFO,
                "[STT][WS] disconnected session=%s final_reason=client_disconnect",
                session_id,
            )
            return
        except Exception as exc:
            metrics.finalization_reason = "server_error"
            metrics.error_reason = type(exc).__name__
            _stt_log(
                logging.ERROR,
                "[STT][WS] failed session=%s error=%s",
                session_id,
                metrics.error_reason,
            )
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
                    metrics.error_reason = metrics.error_reason or type(exc).__name__
                    if metrics.finalization_reason == "incomplete":
                        metrics.finalization_reason = "stream_cleanup_error"
            closed_at = time.perf_counter()
            _stt_log(
                logging.INFO,
                "[STT][WS] connection closed session=%s completed=%s final_reason=%s "
                "pcm_blocks=%d pcm_samples=%d audio_duration_ms=%d monotonic_total_ms=%d",
                session_id,
                metrics.completed,
                metrics.finalization_reason,
                metrics.frame_count,
                metrics.audio_bytes // 2,
                round(metrics.audio_bytes // 2 / SAMPLE_RATE * 1000),
                round((closed_at - metrics.opened_at) * 1000),
            )
            record = metrics.latency_record(
                session_id=session_id,
                provider=service.provider_id,
                model=service.model_for(self.language),
                closed_at=closed_at,
            )
            try:
                await append_latency_record_async(record)
            except Exception as exc:
                _stt_log(
                    logging.ERROR,
                    "[STT][LATENCY] could not append persistent latency record session=%s error=%s",
                    session_id,
                    type(exc).__name__,
                )
            if cleanup_error is not None:
                raise cleanup_error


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


def _is_stop(text: str | None) -> bool:
    try:
        SttStop.model_validate_json(text or "")
    except ValidationError:
        return False
    return True


def _stt_log(level: int, message: str, *args: object, exc_info: bool = False) -> None:
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    logger.log(level, message + " ts=%s", *args, timestamp, exc_info=exc_info)
