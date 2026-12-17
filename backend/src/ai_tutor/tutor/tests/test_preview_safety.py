"""Regression cases for previews built from the streaming filters."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from dataclasses import replace

import pytest

from ai_tutor.common.errors import ModelTimeout
from ai_tutor.guardrails.output import OutputFilter
from ai_tutor.llm import ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.tutor import AnswerDelta, AnswerFinished, AnswerProvisional, AnswerRetract
from ai_tutor.tutor.tests.test_turns import Tutor


class ScriptedChat(FakeChatModel):
    def __init__(self, chunks: list[str], *, online: bool = False) -> None:
        super().__init__("".join(chunks))
        self.chunks = chunks
        self.online = online

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        for chunk in self.chunks:
            await asyncio.sleep(0)
            yield TextDelta(chunk)
        yield Completed(UsageReport(0, len(self.chunks), None, None, None), "stop",
                        online=self.online)


async def run_reply(chunks: list[str], *, online: bool = False) -> list[object]:
    tutor = Tutor(chat=ScriptedChat(chunks, online=online))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    return [event async for event in tutor.service.run(turn)]


def previews(events: list[object]) -> list[str]:
    return [event.text for event in events if isinstance(event, AnswerProvisional)]


def answer_texts(events: list[object]) -> list[str]:
    return [
        event.answer if isinstance(event, AnswerFinished) else event.text
        for event in events if isinstance(event, AnswerProvisional | AnswerDelta | AnswerFinished)
    ]


async def test_online_support_marker_never_reaches_a_preview() -> None:
    events = await run_reply([
        "<<<SUPPORT>>>\nI'm really sorry you are feeling this way and you deserve support today."
    ], online=True)
    assert previews(events)
    assert all("SUPPORT" not in text and "<" not in text for text in previews(events))


@pytest.mark.parametrize("reply", [
    '<<<APP {"practice_question": null, "excerpts_used": []}',
    '<<<APP {"practice_question": null, "excerpts_used": []}\nजड़त्व गति का विरोध है।',
])
async def test_online_app_marker_never_reaches_any_answer_event(reply: str) -> None:
    events = await run_reply([reply], online=True)
    assert all("<<<" not in text and "practice_question" not in text
               for text in answer_texts(events))


async def test_offline_practice_heading_is_not_previewed() -> None:
    events = await run_reply(["Practice question: Why do moving objects continue to move?"])
    assert all("Practice question" not in text for text in previews(events))


async def test_opener_is_not_previewed_or_replaced_after_display() -> None:
    events = await run_reply([
        "Great question! Inertia keeps objects moving until a force changes their motion."
    ])
    verified = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert previews(events)
    assert all("Great question" not in text and verified.startswith(text.rstrip())
               for text in previews(events))


@pytest.mark.parametrize("tail", [
    '\n```json\n<<<APP {"practice_question": null}',
    '\n{"practice_question": null, "excerpts_used": []}',
    " <<<SUPPORT>>> and here is support",
])
async def test_partial_and_fenced_markers_are_never_previewed(tail: str) -> None:
    prefix = "Objects resist changes in motion because of inertia and their mass "
    events = await run_reply([prefix + tail[:4], tail[4:]], online=True)
    assert previews(events)
    assert all("<" not in text and "SUPPORT" not in text and "`" not in text
               and "{" not in text and "practice_question" not in text
               for text in previews(events))


@pytest.mark.parametrize("delimiter", ["?", "!", "।", "\n"])
async def test_preview_stops_before_later_sentence(delimiter: str) -> None:
    first = "Objects move because of inertia when forces do not change their movement"
    events = await run_reply([first + delimiter + " Later words must not appear in the preview"])
    assert previews(events)
    assert all("Later" not in text for text in previews(events))


async def test_dropped_second_sentence_is_never_previewed() -> None:
    events = await run_reply([
        "Want to know about inertia? Please call this number 98765 43210 for more help."
    ])
    assert all("98765" not in text and "43210" not in text for text in previews(events))
    assert all("98765" not in text and "43210" not in text
               for text in answer_texts(events) if text not in previews(events))


async def test_model_failure_keeps_checked_partial_answer() -> None:
    reply = "Inertia is the tendency of an object to keep doing what it is doing until a force acts."
    tutor = Tutor(chat=FakeChatModel(reply, fail_after_words=12))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    events: list[object] = []
    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            events.append(event)
    assert previews(events)
    assert "".join(event.text for event in events if isinstance(event, AnswerDelta)).strip()


async def test_model_failure_retracts_a_partial_answer_the_filter_drops() -> None:
    reply = "Please remember this carefully and call 98765 43210 for help with this lesson."
    tutor = Tutor(chat=FakeChatModel(reply, fail_after_words=9))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    events: list[object] = []
    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            events.append(event)
    assert previews(events)
    assert [event.reason for event in events if isinstance(event, AnswerRetract)] == ["error"]
    assert not any(isinstance(event, AnswerDelta) for event in events)


async def test_withdrawal_logs_preview_size_without_text(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ai_tutor.tutor.turns"):
        events = await run_reply(["The topic is vagina and the explanation continues for a long time."])
    assert previews(events)
    records = [record.fields for record in caplog.records
               if getattr(record, "event", None) == "guardrail.withdrawn"]
    assert records and records[-1]["shown_chars"] >= len(previews(events)[-1])
    assert records[-1]["matched"] == "curriculum"
    assert all("The topic" not in str(record.fields) for record in caplog.records
               if hasattr(record, "fields"))


async def test_retraction_logs_only_reason_and_preview_size(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ai_tutor.tutor.turns"):
        events = await run_reply([
            "Please remember these details carefully before adding 98765 43210 for help. "
            "Inertia resists change."
        ])
    assert any(isinstance(event, AnswerRetract) for event in events)
    records = [record.fields for record in caplog.records
               if getattr(record, "event", None) == "turn.preview_retracted"]
    assert records == [{"reason": "dropped", "preview_chars_shown": len(previews(events)[-1])}]


async def test_checked_preview_mismatch_is_logged_without_text(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = OutputFilter.feed

    def different(self: OutputFilter, text: str) -> str:
        return original(self, text).replace("Inertia", "Momentum")

    monkeypatch.setattr(OutputFilter, "feed", different)
    with caplog.at_level(logging.INFO, logger="ai_tutor.tutor.turns"):
        events = await run_reply([
            "Inertia keeps objects moving until a force changes their motion. More follows."
        ])
    assert previews(events)
    records = [record.fields for record in caplog.records
               if getattr(record, "event", None) == "turn.preview_mismatch"]
    assert records == [{
        "reason": "checked_text_differs", "preview_chars_shown": len(previews(events)[-1])
    }]
