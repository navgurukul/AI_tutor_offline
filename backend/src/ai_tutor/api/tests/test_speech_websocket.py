import io
import json
import time
import wave

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from ai_tutor.api.routes.v1 import router as v1_router
from ai_tutor.speech import latency_log
from ai_tutor.speech.ports import TranscriptUpdate


class FixtureStream:
    def __init__(self) -> None:
        self.audio: list[bytes] = []
        self.closed = False
        self.error_on_audio = False
        self.finalize_on_audio_reason: str | None = None

    def accept_audio(self, samples: memoryview) -> TranscriptUpdate:
        if self.error_on_audio:
            raise RuntimeError("fixture recognition failure")
        self.audio.append(bytes(samples))
        if self.finalize_on_audio_reason == "silence":
            return TranscriptUpdate(
                text="good morning teacher",
                final=True,
                reason="silence",
                speech_started=True,
                end_reason="vad_silence",
                endpoint_detected_at=time.perf_counter(),
                samples_processed=320,
            )
        return TranscriptUpdate(text="good morning", speech_started=True)

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        return TranscriptUpdate(
            text="good morning teacher", final=True, reason=reason, decode_ms=4
        )

    def close(self) -> None:
        self.closed = True


class FixtureService:
    provider_id = "fixture"
    model_id = "fixture-model"
    stt_max_utterance_bytes = 16000 * 2 * 30

    def __init__(self) -> None:
        self.stream = FixtureStream()
        self.active = False
        self.fail_on_audio = False
        self.finalize_on_audio_reason: str | None = None

    def health(self) -> tuple[bool, str | None]:
        return True, None

    async def create_stream(self) -> FixtureStream:
        assert not self.active
        self.active = True
        self.stream.error_on_audio = self.fail_on_audio
        self.stream.finalize_on_audio_reason = self.finalize_on_audio_reason
        return self.stream

    async def accept_audio(self, stream: FixtureStream, samples: memoryview) -> TranscriptUpdate:
        return stream.accept_audio(samples)

    async def finish(self, stream: FixtureStream, reason: str = "stop") -> TranscriptUpdate:
        return stream.finish(reason)

    async def close_stream(self, stream: FixtureStream) -> None:
        stream.close()
        self.active = False


def make_client(service: FixtureService) -> TestClient:
    app = FastAPI()
    app.state.speech_service = service
    app.include_router(v1_router)
    return TestClient(app)


@pytest.fixture(autouse=True)
def isolate_latency_log(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "stt_latency.jsonl"
    monkeypatch.setattr(latency_log, "LOG_PATH", path)
    return path


def read_latency_records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_websocket_start_pcm_partial_stop_final_and_cleanup() -> None:
    service = FixtureService()
    log_path = latency_log.LOG_PATH
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(b"\x01\x00" * 320)
        assert socket.receive_json()["type"] == "speech_started"
        partial = socket.receive_json()
        assert partial == {"type": "partial", "text": "good morning"}
        socket.send_json({"type": "stop"})
        final = socket.receive_json()
        assert final["type"] == "final"
        assert final["text"] == "good morning teacher"
        assert final["decode_ms"] == 4
    assert service.stream.audio == [b"\x01\x00" * 320]
    assert service.stream.closed
    assert not service.active
    [record] = read_latency_records(log_path)
    assert record["status"] == "completed"
    assert record["provider"] == "fixture"
    assert record["model"] == "fixture-model"
    assert record["pcm_frames_received"] == 1
    assert record["pcm_samples_received"] == 320
    assert record["audio_duration_ms"] == 20
    assert record["first_partial_transcript_timestamp"] is not None
    assert record["final_transcript_timestamp"] is not None
    assert record["latency_speech_detected_to_first_partial_ms"] is not None
    assert record["latency_speech_detected_to_final_transcript_ms"] is not None
    assert record["final_transcript"] == "good morning teacher"
    assert "audio" not in record


def test_websocket_silence_finalization_is_logged(isolate_latency_log) -> None:
    service = FixtureService()
    service.finalize_on_audio_reason = "silence"
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(b"\x01\x00" * 320)
        assert socket.receive_json()["type"] == "speech_started"
        assert socket.receive_json()["type"] == "final"

    [record] = read_latency_records(isolate_latency_log)
    assert record["status"] == "completed"
    assert record["finalization_reason"] == "vad_silence"
    assert record["sherpa_endpoint_timestamp"] is not None
    assert record["endpoint_finalization_latency_ms"] is not None


def test_websocket_manual_stop_is_logged_with_missing_optional_timings(
    isolate_latency_log,
) -> None:
    with make_client(FixtureService()).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_json({"type": "stop"})
        assert socket.receive_json()["type"] == "final"

    [record] = read_latency_records(isolate_latency_log)
    assert record["status"] == "completed"
    assert record["finalization_reason"] == "stop"
    assert record["first_pcm_timestamp"] is None
    assert record["speech_detected_timestamp"] is None
    assert record["first_partial_transcript_timestamp"] is None
    assert record["latency_stream_start_to_first_pcm_ms"] is None
    assert record["latency_first_pcm_to_speech_detected_ms"] is None


def test_websocket_error_session_is_logged(isolate_latency_log) -> None:
    service = FixtureService()
    service.fail_on_audio = True
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(b"\x01\x00" * 320)
        assert socket.receive_json()["code"] == "STT_ERROR"

    [record] = read_latency_records(isolate_latency_log)
    assert record["status"] == "error"
    assert record["error_reason"] == "RuntimeError"
    assert record["final_transcript"] is None


def test_websocket_disconnect_session_is_logged(isolate_latency_log) -> None:
    with make_client(FixtureService()).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.close()

    [record] = read_latency_records(isolate_latency_log)
    assert record["status"] == "disconnected"
    assert record["error_reason"] == "client_disconnect"
    assert record["final_transcript"] is None


def test_websocket_rejects_malformed_pcm_and_closes_stream() -> None:
    service = FixtureService()
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(bytes(320 * 2 - 2))
        assert socket.receive_json()["code"] == "STT_BAD_AUDIO"
    assert service.stream.closed
    assert not service.active


def test_websocket_rejects_wrong_sample_rate() -> None:
    with make_client(FixtureService()).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 44100, "language": "en"})
        assert socket.receive_json()["code"] == "STT_BAD_START"


def test_websocket_max_length_final_uses_contract_reason() -> None:
    service = FixtureService()
    service.stt_max_utterance_bytes = 100
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(bytes(320 * 2))
        final = socket.receive_json()
        assert final["type"] == "final"
        assert final["reason"] == "max_length"
    assert service.stream.closed
    assert not service.active


def test_one_shot_transcription_uses_the_same_service() -> None:
    service = FixtureService()
    clip_data = io.BytesIO()
    with wave.open(clip_data, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(16000)
        clip.writeframes(bytes(640))

    response = make_client(service).post(
        "/api/v1/speech/stt",
        files={"audio": ("sample.wav", clip_data.getvalue(), "audio/wav")},
    )

    assert response.status_code == 200
    assert response.json() == {
        "text": "good morning teacher",
        "duration_ms": 20,
        "decode_ms": 4,
        "model": "fixture-model",
    }
    assert service.stream.closed
