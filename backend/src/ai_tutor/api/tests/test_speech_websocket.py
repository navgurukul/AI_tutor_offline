import io
import json
import hashlib
import time
import wave

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from ai_tutor.api.routes.v1 import router as v1_router
from ai_tutor.api.routes.v1.speech_stream import HINDI_SPEECH_NOT_READY
from ai_tutor.api.settings import ApiSettings, DEFAULT_ALLOWED_ORIGINS
from ai_tutor.speech import latency_log
from ai_tutor.speech import TranscriptUpdate


class FixtureStream:
    def __init__(self) -> None:
        self.audio: list[bytes] = []
        self.closed = False
        self.error_on_audio = False
        self.finalize_on_audio_reason: str | None = None
        self.final_text = "good morning teacher"
        self.partial_text = "good morning"

    def accept_audio(self, samples: memoryview) -> TranscriptUpdate:
        if self.error_on_audio:
            raise RuntimeError("fixture recognition failure")
        self.audio.append(bytes(samples))
        if self.finalize_on_audio_reason == "silence":
            return TranscriptUpdate(
                text=self.final_text,
                final=True,
                reason="silence",
                speech_started=True,
                end_reason="vad_silence",
                endpoint_detected_at=time.perf_counter(),
                samples_processed=320,
            )
        return TranscriptUpdate(text=self.partial_text, speech_started=True)

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        return TranscriptUpdate(
            text=self.final_text, final=True, reason=reason, decode_ms=4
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
        self.final_text = "good morning teacher"
        self.partial_text = "good morning"
        self.languages = {"en", "en-IN", "hi-IN"}
        self.hindi_hint: str | None = None
        self.opened_for: str | None = None

    def speaks(self, language: str) -> bool:
        return language in self.languages

    def model_for(self, language: str) -> str:
        return "fixture-hindi-model" if language == "hi-IN" else self.model_id

    def health(self, language: str = "en-IN") -> tuple[bool, str | None]:
        if language == "hi-IN" and self.hindi_hint:
            return False, self.hindi_hint
        return True, None

    async def create_stream(self, language: str = "en-IN") -> FixtureStream:
        assert not self.active
        self.active = True
        self.opened_for = language
        self.stream.error_on_audio = self.fail_on_audio
        self.stream.finalize_on_audio_reason = self.finalize_on_audio_reason
        self.stream.final_text = self.final_text
        self.stream.partial_text = self.partial_text
        return self.stream

    async def accept_audio(self, stream: FixtureStream, samples: memoryview) -> TranscriptUpdate:
        return stream.accept_audio(samples)

    async def finish(self, stream: FixtureStream, reason: str = "stop") -> TranscriptUpdate:
        return stream.finish(reason)

    async def close_stream(self, stream: FixtureStream) -> None:
        stream.close()
        self.active = False


def make_client(
    service: FixtureService, settings: ApiSettings | None = None
) -> TestClient:
    app = FastAPI()
    app.state.speech_service = service
    app.state.settings = settings or ApiSettings()
    app.include_router(v1_router)
    return TestClient(app)


@pytest.fixture(autouse=True)
def isolate_latency_log(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "stt_latency.jsonl"
    real_path = latency_log.DEFAULT_LOG_DIR / "stt_latency.jsonl"
    before = hashlib.sha256(real_path.read_bytes()).digest() if real_path.exists() else None
    monkeypatch.setenv("AITUTOR_LOG_DIR", str(path.parent))
    yield path
    after = hashlib.sha256(real_path.read_bytes()).digest() if real_path.exists() else None
    assert after == before, "API tests must not modify the repository's real latency log"


def read_latency_records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_websocket_start_pcm_partial_stop_final_and_cleanup(caplog) -> None:
    service = FixtureService()
    service.final_text = "private test transcript 7f3a"
    service.partial_text = "private partial 2b91"
    log_path = latency_log.default_log_path()
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(b"\x01\x00" * 320)
        assert socket.receive_json()["type"] == "speech_started"
        partial = socket.receive_json()
        assert partial == {"type": "partial", "text": "private partial 2b91"}
        socket.send_json({"type": "stop"})
        final = socket.receive_json()
        assert final["type"] == "final"
        assert final["text"] == "private test transcript 7f3a"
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
    assert "final_transcript" not in record
    assert "audio" not in record
    assert "private test transcript 7f3a" not in caplog.text
    assert "private partial 2b91" not in caplog.text
    assert "private test transcript 7f3a" not in log_path.read_text()
    assert "private partial 2b91" not in log_path.read_text()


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
    assert "final_transcript" not in record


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
    assert "final_transcript" not in record


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_websocket_accepts_both_local_development_origins(origin) -> None:
    with make_client(FixtureService()).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": origin}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_json({"type": "stop"})
        assert socket.receive_json()["type"] == "final"


def test_configured_websocket_origins_remain_restrictive() -> None:
    settings = ApiSettings.from_env(
        {"AITUTOR_ALLOWED_ORIGINS": "https://tutor.example"}
    )
    assert settings.allowed_origins == frozenset({"https://tutor.example"})


def test_api_settings_defaults_include_local_origins() -> None:
    settings = ApiSettings.from_env({})
    assert settings.allowed_origins == DEFAULT_ALLOWED_ORIGINS
    assert "http://localhost:5173" in settings.allowed_origins
    assert "http://127.0.0.1:5173" in settings.allowed_origins
    assert settings.stt_start_timeout_seconds == 10
    assert settings.stt_idle_timeout_seconds == 5


def test_api_settings_read_timeout_overrides() -> None:
    settings = ApiSettings.from_env(
        {
            "AITUTOR_ALLOWED_ORIGINS": "https://tutor.example, https://admin.example",
            "AITUTOR_STT_START_TIMEOUT_SECONDS": "3.5",
            "AITUTOR_STT_IDLE_TIMEOUT_SECONDS": "2",
        }
    )
    assert settings.allowed_origins == frozenset(
        {"https://tutor.example", "https://admin.example"}
    )
    assert settings.stt_start_timeout_seconds == 3.5
    assert settings.stt_idle_timeout_seconds == 2


@pytest.mark.parametrize(
    "origins",
    ["*", "https://example.test/path", "https://example.test:bad", "javascript://example.test"],
)
def test_api_settings_reject_non_origin_values(origins: str) -> None:
    with pytest.raises(ValueError, match=r"explicit HTTP\(S\) origins"):
        ApiSettings.from_env({"AITUTOR_ALLOWED_ORIGINS": origins})


def test_websocket_rejects_origin_outside_configured_allowlist() -> None:
    client = make_client(
        FixtureService(),
        ApiSettings(allowed_origins=frozenset({"https://tutor.example"})),
    )
    with pytest.raises(WebSocketDisconnect) as disconnect:
        with client.websocket_connect(
            "/api/v1/speech/stt/stream",
            headers={"origin": "https://untrusted.example"},
        ) as socket:
            socket.receive_text()
    assert disconnect.value.code == 1008


def test_idle_timeout_releases_stream_and_allows_next_client(
    isolate_latency_log
) -> None:
    service = FixtureService()
    settings = ApiSettings(stt_idle_timeout_seconds=0.05)
    client = make_client(service, settings)
    with client.websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(b"\x01\x00" * 320)
        assert socket.receive_json()["type"] == "speech_started"
        assert socket.receive_json()["type"] == "partial"
        assert socket.receive_json()["code"] == "STT_IDLE_TIMEOUT"

    assert service.stream.closed
    assert not service.active
    [record] = read_latency_records(isolate_latency_log)
    assert record["finalization_reason"] == "idle_timeout"
    with client.websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://localhost:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "en-IN"})
        assert socket.receive_json()["type"] == "ready"
        socket.send_json({"type": "stop"})
        assert socket.receive_json()["type"] == "final"
    assert not service.active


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


@pytest.mark.parametrize("duration_seconds, expected_status", [(30, 200), (31, 400)])
def test_one_shot_wav_duration_limit_applies_to_pcm_payload(
    duration_seconds, expected_status
) -> None:
    service = FixtureService()
    clip_data = io.BytesIO()
    with wave.open(clip_data, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(16000)
        clip.writeframes(bytes(16000 * 2 * duration_seconds))

    response = make_client(service).post(
        "/api/v1/speech/stt",
        files={"audio": ("duration.wav", clip_data.getvalue(), "audio/wav")},
    )
    assert response.status_code == expected_status
    if duration_seconds == 30:
        assert response.json()["duration_ms"] == 30000
        assert service.stream.closed
    else:
        assert not service.active


def test_a_hindi_dictation_is_heard_by_the_hindi_model(isolate_latency_log) -> None:
    service = FixtureService()
    service.final_text = "अपवर्तन क्या होता है"
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "hi-IN"})
        ready = socket.receive_json()
        assert ready == {"type": "ready", "model": "fixture-hindi-model", "sample_rate": 16000}
        socket.send_json({"type": "stop"})
        assert socket.receive_json()["text"] == "अपवर्तन क्या होता है"

    assert service.opened_for == "hi-IN"
    assert service.stream.closed
    [record] = read_latency_records(isolate_latency_log)
    assert record["model"] == "fixture-hindi-model"


def test_with_no_hindi_model_the_student_is_told_to_type(isolate_latency_log) -> None:
    service = FixtureService()
    service.languages = {"en", "en-IN"}
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "hi-IN"})
        error = socket.receive_json()

    assert error["code"] == "STT_LANGUAGE_UNAVAILABLE"
    assert error["detail"] == HINDI_SPEECH_NOT_READY
    assert service.opened_for is None


def test_with_the_hindi_files_missing_the_student_sees_no_setup_command(
    isolate_latency_log, caplog
) -> None:
    service = FixtureService()
    service.hindi_hint = "Run `python -m ai_tutor.tools.fetch_stt_model indic-conformer-int8`"
    with make_client(service).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "hi-IN"})
        error = socket.receive_json()

    assert error["code"] == "STT_LANGUAGE_UNAVAILABLE"
    assert error["detail"] == HINDI_SPEECH_NOT_READY
    assert service.opened_for is None
    assert "fetch_stt_model indic-conformer-int8" in caplog.text


def test_a_language_with_no_model_is_refused(isolate_latency_log) -> None:
    with make_client(FixtureService()).websocket_connect(
        "/api/v1/speech/stt/stream", headers={"origin": "http://127.0.0.1:5173"}
    ) as socket:
        socket.send_json({"type": "start", "sample_rate": 16000, "language": "ta-IN"})
        error = socket.receive_json()

    assert error["code"] == "STT_LANGUAGE_UNAVAILABLE"
    assert error["detail"] == "Only English and Hindi are enabled."
