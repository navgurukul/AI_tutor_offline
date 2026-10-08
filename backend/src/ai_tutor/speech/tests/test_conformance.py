from ai_tutor.speech.testing import FakeSpeechToText, assert_speech_to_text_conforms


def test_fake_speech_to_text_satisfies_port_conformance() -> None:
    provider = FakeSpeechToText()
    assert_speech_to_text_conforms(provider)
    assert provider.close() is None
