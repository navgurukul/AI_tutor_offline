from ai_tutor.speech.providers.sherpa.recognizer import SherpaRecognitionStream


class FakeVad:
    def __init__(self, states: list[bool]) -> None:
        self._states = iter(states)
        self._speaking = False

    def is_speech_detected(self) -> bool:
        return self._speaking

    def accept_waveform(self, pcm: object) -> None:
        del pcm
        self._speaking = next(self._states, self._speaking)

    def empty(self) -> bool:
        return True


class FakeRecognizerStream:
    def __init__(self) -> None:
        self.input_finished_calls = 0

    def accept_waveform(self, rate: int, pcm: object) -> None:
        del rate, pcm

    def input_finished(self) -> None:
        self.input_finished_calls += 1


class FakeRecognizer:
    def __init__(self, endpoints: list[bool]) -> None:
        self._endpoints = iter(endpoints)
        self._last_endpoint = False
        self.stream = FakeRecognizerStream()

    def create_stream(self) -> FakeRecognizerStream:
        return self.stream

    def is_ready(self, stream: object) -> bool:
        del stream
        return False

    def get_result(self, stream: object) -> str:
        del stream
        return "HELLO"

    def is_endpoint(self, stream: object) -> bool:
        del stream
        self._last_endpoint = next(self._endpoints, self._last_endpoint)
        return self._last_endpoint


def _frame() -> memoryview:
    return memoryview(bytes(320 * 2))


def _stream(states: list[bool], *, endpoints: list[bool] | None = None) -> tuple[
    SherpaRecognitionStream, FakeRecognizer
]:
    recognizer = FakeRecognizer(endpoints or [])
    stream = SherpaRecognitionStream(recognizer, FakeVad(states), 16000)
    return stream, recognizer


def test_leading_silence_does_not_finalize_before_speech() -> None:
    stream, _ = _stream([False] * 70, endpoints=[True])

    for _ in range(70):
        update = stream.accept_audio(_frame())
        assert update is not None
        assert not update.final
        assert not update.speech_seen


def test_leading_silence_then_speech_gap_and_resume_stays_in_same_session() -> None:
    states = [False] * 70 + [True, True, False, False, True]
    endpoints = [True] * 70 + [True, False, False, False, False]
    stream, recognizer = _stream(states, endpoints=endpoints)

    updates = [stream.accept_audio(_frame()) for _ in range(len(states))]

    assert all(update is not None and not update.final for update in updates)
    assert updates[70].speech_started
    assert updates[70].speech_seen
    assert updates[-1].vad_speaking is True
    assert recognizer.stream.input_finished_calls == 0


def test_sustained_vad_silence_still_finalizes() -> None:
    stream, recognizer = _stream([True, False] + [False] * 15)

    assert not stream.accept_audio(_frame()).final
    assert not stream.accept_audio(_frame()).final
    for _ in range(14):
        update = stream.accept_audio(_frame())
        assert update is not None
        assert not update.final

    final = stream.accept_audio(_frame())

    assert final is not None
    assert final.final
    assert final.end_reason == "vad_silence"
    assert final.speech_ended
    assert final.vad_speaking is False
    assert recognizer.stream.input_finished_calls == 1


def test_sherpa_endpoint_does_not_finalize_before_speech_seen() -> None:
    stream, _ = _stream([False], endpoints=[True])

    final = stream.accept_audio(_frame())

    assert final is not None
    assert not final.final
    assert not final.speech_seen
    assert final.vad_speaking is False
