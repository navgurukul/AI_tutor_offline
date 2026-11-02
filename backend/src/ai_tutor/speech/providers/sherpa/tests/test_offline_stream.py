"""The live window of an offline model: what is decoded when, with a scripted VAD and a recognizer that reports
which 20 ms frames it was given.

Every frame of test audio holds its own index + 1 in every sample, so the fake transcript "5-94"
means the decode covered frames 5 to 94. At 20 ms a frame, the stream's pre-roll is 25 frames,
its first live text needs a 40-frame window, live decodes are 30 frames apart, the VAD's pause is
25 frames, the tail after speech 15 frames and the default end silence 60 frames.
"""

from types import SimpleNamespace

import numpy as np
import pytest

from ai_tutor.speech.providers.sherpa import offline
from ai_tutor.speech.providers.sherpa.offline import OfflineRecognitionStream

FRAME = 320
RATE = 16000


def said(frames: int) -> list[bool]:
    return [True] * frames


def quiet(frames: int) -> list[bool]:
    return [False] * frames


class FakeVad:
    """Silero as the stream sees it: it keeps reporting speech through its 25-frame pause, then
    queues a segment that ends where the speech did."""

    def __init__(self, states: list[bool], pause_frames: int = 25) -> None:
        self._states = iter(states)
        self._pause = pause_frames * FRAME
        self._speaking = False
        self._samples = 0
        self._speech_start = 0
        self._segments: list[SimpleNamespace] = []

    def is_speech_detected(self) -> bool:
        return self._speaking

    def accept_waveform(self, pcm: object) -> None:
        speaking = next(self._states, self._speaking)
        if speaking and not self._speaking:
            self._speech_start = self._samples
        if self._speaking and not speaking:
            end = max(self._speech_start, self._samples - self._pause)
            self._segments.append(
                SimpleNamespace(start=self._speech_start, samples=[0.0] * (end - self._speech_start))
            )
        self._samples += len(pcm)  # type: ignore[arg-type]
        self._speaking = speaking

    def empty(self) -> bool:
        return not self._segments

    @property
    def front(self) -> SimpleNamespace:
        return self._segments[0]

    def pop(self) -> None:
        self._segments.pop(0)


class FakeOfflineStream:
    def __init__(self) -> None:
        self.audio = np.zeros(0, dtype=np.float32)
        self.result = SimpleNamespace(text="")

    def accept_waveform(self, rate: int, audio: np.ndarray) -> None:
        assert rate == RATE
        self.audio = audio


class FakeRecognizer:
    """Writes the first and last frame it was given; `decode_s` is how long each decode takes."""

    def __init__(self, clock: "FakeClock | None" = None, decode_s: float = 0.0) -> None:
        self.decoded: list[np.ndarray] = []
        self._clock = clock
        self._decode_s = decode_s

    def create_stream(self) -> FakeOfflineStream:
        return FakeOfflineStream()

    def decode_stream(self, stream: FakeOfflineStream) -> None:
        if self._clock is not None:
            self._clock.now += self._decode_s
        self.decoded.append(stream.audio)
        frames = np.unique(np.rint(stream.audio * 32768).astype(int))
        frames = frames[frames > 0] - 1
        stream.result.text = f" {frames.min()}-{frames.max()} " if frames.size else ""


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def perf_counter(self) -> float:
        return self.now


def frame(index: int) -> memoryview:
    return memoryview(np.full(FRAME, index + 1, dtype="<i2").tobytes())


def run(
    states: list[bool], *, end_silence_ms: int = 1200, recognizer: FakeRecognizer | None = None
) -> tuple[OfflineRecognitionStream, FakeRecognizer, list[tuple[int, str]], tuple[int, str] | None]:
    """Feed one frame per state; returns the live texts and the final, each with its frame."""
    recognizer = recognizer or FakeRecognizer()
    stream = OfflineRecognitionStream(
        recognizer, FakeVad(states), RATE, end_silence_ms=end_silence_ms, padding_ms=500
    )
    live: list[tuple[int, str]] = []
    for index in range(len(states)):
        update = stream.accept_audio(frame(index))
        assert update is not None
        if update.final:
            return stream, recognizer, live, (index, update.text)
        if update.text:
            live.append((index, update.text))
    return stream, recognizer, live, None


def test_silence_is_never_decoded_and_never_ends_the_dictation() -> None:
    stream, recognizer, live, final = run(quiet(200))

    assert live == [] and final is None
    finished = stream.finish()
    assert finished.final and finished.text == "" and finished.reason == "stop"
    assert recognizer.decoded == []


def test_live_text_grows_with_the_window_from_the_pre_roll() -> None:
    # Speech from frame 30: the window opens with frames 5-29 kept from before the VAD fired.
    _, _, live, final = run(quiet(30) + said(75))

    assert final is None
    assert live == [(44, "5-44"), (74, "5-74"), (104, "5-104")]


def test_a_pause_decodes_to_the_end_of_speech_and_the_end_silence_adds_no_decode() -> None:
    # Speech in frames 30-79; the VAD reports the pause at frame 105.
    _, recognizer, live, final = run(quiet(30) + said(50) + said(25) + quiet(100))

    assert live[-1] == (105, "5-94")  # up to the end of speech and its 15-frame tail
    assert final == (139, "5-94")  # 60 frames of silence after frame 79
    assert len(recognizer.decoded) == 4  # three live decodes and the one at the pause


def test_speech_after_a_short_pause_is_decoded_with_what_came_before() -> None:
    states = quiet(30) + said(50) + said(25) + quiet(10) + said(50) + said(25) + quiet(100)

    _, _, live, final = run(states)

    assert (105, "5-94") in live
    assert final == (224, "5-179")  # one decode from the first pre-roll, not two pieces


def test_a_long_window_is_cut_once_and_both_parts_kept_in_order() -> None:
    # Ten seconds of speech: the window reaches 400 frames once, at frame 404.
    _, _, _, final = run(quiet(30) + said(500) + said(25) + quiet(100))

    assert final is not None
    first, second = final[1].split(" ")
    head_start, head_end = map(int, first.split("-"))
    rest_start, rest_end = map(int, second.split("-"))
    assert head_start == 5 and rest_start == head_end + 1
    assert 5 + 200 <= head_end < 5 + 400 - 15  # between _MIN_PIECE_S and _MIN_REST_MS from the end
    assert rest_end == 544  # speech ended after frame 529, plus the tail


def test_a_long_pause_keeps_the_text_and_closes_the_window() -> None:
    # A dictation that only ends after 5 s of silence: the 2 s pause closes the first window.
    states = quiet(30) + said(50) + said(25) + quiet(110) + said(50) + said(25) + quiet(300)

    _, _, _, final = run(states, end_silence_ms=5000)

    assert final == (514, "5-94 190-279")


def test_stop_while_speaking_decodes_the_whole_window() -> None:
    stream, _, _, final = run(quiet(30) + said(60))

    assert final is None
    finished = stream.finish()
    assert finished.final and finished.text == "5-89" and finished.reason == "stop"


def test_every_decode_has_the_model_s_silence_on_each_side() -> None:
    stream, recognizer, _, _ = run(quiet(30) + said(30))
    stream.finish()

    audio = recognizer.decoded[-1]
    assert len(audio) == 55 * FRAME + 2 * 8000  # frames 5-59 and the padding
    assert not audio[:8000].any() and not audio[-8000:].any()
    assert audio[8000:-8000].all()


def test_audio_too_short_to_hold_a_word_is_not_decoded() -> None:
    stream, recognizer, _, _ = run(said(5))

    assert stream.finish().text == ""
    assert recognizer.decoded == []


def test_a_slow_machine_gets_fewer_live_decodes(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock()
    monkeypatch.setattr(offline, "time", clock)

    # Each decode takes 1 s, so the next waits for 3 s (150 frames) of new audio.
    _, recognizer, live, _ = run(
        quiet(30) + said(250), recognizer=FakeRecognizer(clock, decode_s=1.0)
    )

    assert [index for index, _ in live] == [44, 194]
    assert len(recognizer.decoded) == 2


def test_the_stream_ends_with_its_final_and_refuses_audio_once_closed() -> None:
    stream, _, _, final = run(quiet(30) + said(50) + said(25) + quiet(100))

    assert final is not None
    assert stream.accept_audio(frame(0)) is None
    assert stream.finish().text == "5-94"
    stream.close()
    with pytest.raises(RuntimeError, match="closed"):
        stream.accept_audio(frame(0))


def test_the_cut_falls_in_the_middle_of_the_quietest_stretch() -> None:
    stream = OfflineRecognitionStream(
        FakeRecognizer(), FakeVad([]), RATE, end_silence_ms=1200, padding_ms=500
    )
    audio = np.full(8 * RATE, 0.5, dtype=np.float32)
    audio[6 * RATE : 6 * RATE + 4000] = 0.01  # 250 ms of near silence at 6 s

    cut = stream._quietest_cut(audio)

    assert 6 * RATE < cut < 6 * RATE + 4000
