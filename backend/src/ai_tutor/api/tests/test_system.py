from collections.abc import Callable

from fastapi.testclient import TestClient

from ai_tutor.speech import SpeechService, SpeechUnavailable, TtsService, Voice
from ai_tutor.speech.testing.fakes import FakeSpeechToText, FakeTextToSpeech

INFO = "/api/v1/system/info"


class UnloadedSpeechToText(FakeSpeechToText):
    def health(self) -> tuple[bool, str | None]:
        return False, "STT model files are missing"


def _with_speech(
    client: TestClient, stt: SpeechService | None, tts: TtsService | None
) -> TestClient:
    client.app.state.speech_service = stt  # type: ignore[attr-defined]
    client.app.state.tts_service = tts  # type: ignore[attr-defined]
    return client


def test_info_names_the_loaded_speech_models(client_with: Callable[..., TestClient]) -> None:
    voices = (
        Voice("en_US-other", "Other", "en-US", 22050),
        Voice("en_IN-indian_accent_60", "Indian English", "en-IN", 22050, default=True),
    )
    client = _with_speech(
        client_with(),
        SpeechService(FakeSpeechToText()),
        TtsService(FakeTextToSpeech(voices=voices)),
    )
    client.app.state.rag = object()  # type: ignore[attr-defined]  # as when the library was built

    info = client.get(INFO).json()

    assert info["api_version"] == "v1"
    assert info["packaged"] is False
    assert info["app_version"]
    assert info["models"] == {
        "llm": "fake:scripted",
        "embedder": "e5-small",
        "stt": "fake",
        "stt_hindi": None,
        "tts_voice": "en_IN-indian_accent_60",
        "translator": None,
    }


def test_speech_that_did_not_load_is_null(client_with: Callable[..., TestClient]) -> None:
    client = _with_speech(
        client_with(),
        SpeechService(UnloadedSpeechToText()),
        TtsService(FakeTextToSpeech(failure=SpeechUnavailable("Piper is not installed"))),
    )

    models = client.get(INFO).json()["models"]

    assert (models["stt"], models["tts_voice"]) == (None, None)


def test_no_speech_services_at_all_is_null(client_with: Callable[..., TestClient]) -> None:
    client = _with_speech(client_with(), None, None)

    models = client.get(INFO).json()["models"]

    assert (models["stt"], models["tts_voice"]) == (None, None)


def test_info_names_the_translator_only_when_its_models_are_there(
    client_with: Callable[..., TestClient],
) -> None:
    ready = client_with(translation={"provider": "fake"})
    missing = client_with(translation={"provider": "fake", "available": False})

    assert ready.get(INFO).json()["models"]["translator"] == "fake:scripted"
    assert missing.get(INFO).json()["models"]["translator"] is None


def test_info_names_the_hindi_model_only_when_its_files_are_there(
    client_with: Callable[..., TestClient],
) -> None:
    ready = FakeSpeechToText()
    ready.model_id = "indic-conformer-int8"
    client = _with_speech(client_with(), SpeechService(FakeSpeechToText(), hindi_stt=ready), None)
    assert client.get(INFO).json()["models"]["stt_hindi"] == "indic-conformer-int8"

    client = _with_speech(
        client_with(), SpeechService(FakeSpeechToText(), hindi_stt=UnloadedSpeechToText()), None
    )
    assert client.get(INFO).json()["models"]["stt_hindi"] is None
