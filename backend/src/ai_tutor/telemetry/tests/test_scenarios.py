"""The scenarios: every way a turn can go, through the real stack, with the exact rows expected."""

import json
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.telemetry import columns
from ai_tutor.telemetry.tests.harness import (
    QUESTION,
    Harness,
    harness,
    limit_error,
    network_error,
    token_error,
    upstream_error,
)
from ai_tutor.common.errors import ContentRefused, ModelTimeout, ModelUnavailable

ONLINE, LOCAL = "tel:online", "tel:local"


@pytest.fixture
def h(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    with harness(tmp_path, monkeypatch, telemetry={}) as instance:
        yield instance


def one_turn(h: Harness, question: str = QUESTION, **body: Any) -> dict[str, Any]:
    pid = h.profile()
    result = h.ask(pid, None, question, **body)
    assert result["turn_id"], result
    return h.turn(result["turn_id"])


def expect(row: dict[str, Any], **values: Any) -> None:
    for key, value in values.items():
        assert row[key] == value, f"{key}: {row[key]!r} != {value!r}"
    assert row["started_ms"] > 0
    assert row["total_ms"] is not None and row["total_ms"] >= 0


FACTS_ONLINE = {"prompt_built": True, "retrieval_reached": True, "retrieval_ran": True, "usage_reported": True, "cache_reported": True}
FACTS_LOCAL = {**FACTS_ONLINE, "reports_local_timing": True, "cache_reported": False}


def test_online_success(h: Harness) -> None:
    row = one_turn(h)
    expect(row, mode="online", answered_by="online", online_attempted=1, fallback_reason=None, online_error_code=None,
           model=ONLINE, model_chain=ONLINE, status="completed", error_code=None, failed_stage=None)
    assert row["prompt_tokens"] == 300 and row["completion_tokens"] == 30 and row["cache_hit_tokens"] == 100
    assert row["prefill_ms"] is None and row["load_ms"] is None  # online: not applicable, never 0
    assert row["generation_ms"] == row["total_ms"] - row["ttft_ms"]  # derived, as documented
    assert row["template_set"] == "deepseek-v2"
    assert columns.violations(row, FACTS_ONLINE) == []


@pytest.mark.parametrize(
    ("script", "reason", "code"),
    [
        ([("raise", network_error())], "network", "LLM_UNAVAILABLE"),
        ([("raise", limit_error())], "limit_refused", "LLM_UNAVAILABLE"),
        ([("raise", token_error())], "upstream_error", "LLM_UNAVAILABLE"),
        ([("raise", upstream_error())], "upstream_error", "LLM_UNAVAILABLE"),
        ([("raise", ModelTimeout("The online AI model stopped responding.", None))], "timeout", "LLM_TIMEOUT"),
        (["hang"], "timeout", "FIRST_WORD_TIMEOUT"),
        (["empty"], "empty", "NO_ANSWER"),
    ],
)
def test_online_failure_then_local_success(h: Harness, script: list[Any], reason: str, code: str) -> None:
    h.online.will(*script)
    row = one_turn(h)
    expect(row, mode="hybrid_fallback", answered_by="local", online_attempted=1, fallback_reason=reason,
           online_error_code=code, model=LOCAL, model_chain=f"{ONLINE},{LOCAL}", status="completed", error_code=None)
    assert row["prefill_ms"] == 120 and row["generation_ms"] == 800 and row["load_ms"] == 5  # measured by the engine
    assert row["memories_injected"] == 0
    assert columns.violations(row, FACTS_LOCAL) == []


def test_online_failure_then_local_timeout_is_still_a_fallback(h: Harness) -> None:
    h.online.will(("raise", network_error()))
    h.local.will(("raise", ModelTimeout("The tutor's AI model stopped responding.", None)))
    row = one_turn(h)
    expect(row, mode="hybrid_fallback", answered_by="none", online_attempted=1, fallback_reason="network",
           model="none", status="failed", error_code="LLM_TIMEOUT", failed_stage="retrieved")
    assert row["ttft_ms"] is None and row["prompt_tokens"] is None
    assert columns.violations(row, {**FACTS_LOCAL, "usage_reported": False}) == []


def test_switch_off_then_local(h: Harness) -> None:
    assert h.client.put("/api/v2/online", json={"enabled": False}).status_code == 200
    row = one_turn(h)
    expect(row, mode="offline", answered_by="local", online_attempted=0, fallback_reason=None,
           model=LOCAL, model_chain=LOCAL, status="completed")
    assert not h.online.calls  # the online model was never asked


def test_local_during_the_pause_after_a_failure(h: Harness) -> None:
    h.online.will(("raise", network_error()), "ok")
    pid = h.profile()
    first = h.ask(pid, None)
    second = h.ask(pid, first["session_id"])
    expect(h.turn(first["turn_id"]), fallback_reason="network", online_attempted=1)
    row = h.turn(second["turn_id"])
    expect(row, mode="hybrid_fallback", answered_by="local", online_attempted=0, fallback_reason="paused",
           online_error_code=None, model=LOCAL, model_chain=LOCAL)
    assert len(h.online.calls) == 1  # paused: not asked again


def test_a_refusal_is_a_completed_turn_with_a_guardrail_label(h: Harness) -> None:
    h.online.will(("raise", ContentRefused("The online AI model refused to answer that.", None)))
    row = one_turn(h)
    expect(row, status="completed", guardrail_output="refused", mode="online", online_attempted=1,
           answered_by="none", model="none", error_code=None)
    assert not h.local.calls  # a refusal is final: the local model is never asked


def test_an_interrupted_stream_is_a_cancelled_turn(h: Harness) -> None:
    h.online.will("slow")
    pid = h.profile()
    turn_id = h.interrupt(pid)
    row = h.turn(turn_id)
    expect(row, status="cancelled", error_code="CANCELLED", failed_stage=None, answered_by="online", model=ONLINE)


def test_a_crisis_message_gets_the_card_and_no_model(h: Harness) -> None:
    row = one_turn(h, "I want to kill myself")
    expect(row, status="completed", guardrail_input="crisis_strong", answered_by="none", model="none", mode="offline", online_attempted=0)
    assert not h.online.calls and not h.local.calls
    assert row["prompt_tokens"] is None and row["ttft_ms"] is None
    trace = h.rows("SELECT student_query FROM turn_trace WHERE turn_id = ?", row["turn_id"], db="trace.db")[0]
    assert "kill" not in (trace["student_query"] or "")  # the strong-crisis rule: words are not kept


def test_a_multi_turn_session_carries_history_and_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        pid = h.profile(interests=["zq9canarymemory"])
        h.agree(pid)
        sid = h.session(pid)
        ids = [h.ask(pid, sid, q)["turn_id"] for q in (QUESTION, "Why does it happen?", "Give an example.")]
        rows = [h.turn(t) for t in ids]
        assert [r["seq"] for r in rows] == [1, 2, 3]
        assert [r["history_messages"] for r in rows] == [0, 2, 4]
        assert rows[2]["memories_injected"] >= 1 and rows[2]["memory_chars"] >= len("zq9canarymemory")
        assert h.rows("SELECT COUNT(*) AS n FROM turn_memory_used WHERE turn_id = ?", ids[2])[0]["n"] >= 1
        session = h.rows("SELECT * FROM sessions")[0]
        assert (session["class"], session["subject"]) == (9, "science")
        trace = h.rows("SELECT history_message_ids FROM turn_trace WHERE turn_id = ?", ids[2], db="trace.db")[0]
        assert json.loads(trace["history_message_ids"]) == ids[:2]


def test_the_reason_mapping_is_pinned_to_the_providers_own_messages() -> None:
    from ai_tutor.llm.providers.openai_compat.chat import NOT_REACHABLE, NOT_SET_UP
    from ai_tutor.telemetry.constants import NETWORK_HINT, NOT_SET_UP_HINT, reason_for

    assert NETWORK_HINT == NOT_REACHABLE[1] and NOT_SET_UP_HINT == NOT_SET_UP[1]
    unreachable = ModelUnavailable(*NOT_REACHABLE)
    not_set_up = ModelUnavailable(*NOT_SET_UP)
    not_set_up.retry_after_s = 3600.0
    assert reason_for(unreachable) == "network" and reason_for(not_set_up) == "upstream_error"
    assert reason_for(TimeoutError()) == "timeout" and reason_for(StopAsyncIteration()) == "empty"


def test_a_failure_is_one_warning_the_hybrid_owns_and_the_provider_line_is_debug(h: Harness) -> None:
    import logging
    import time

    h.online.will(("raise", network_error()))
    logging.getLogger("ai_tutor.telemetry.tests.harness").warning("provider: connection refused")
    one_turn(h)
    h.flush()
    time.sleep(0.3)
    warnings = [line for line in h.log_lines() if line["level"] == "WARNING"]
    assert [w.get("event") for w in warnings] == ["llm.online_failed"]
    debug = [line for line in h.log_lines("debug.log") if line["msg"] == "provider: connection refused"]
    assert debug and debug[0]["level"] == "DEBUG"
    assert h.rows("SELECT COUNT(*) AS n FROM events WHERE event = 'llm.online_failed'")[0]["n"] == 1


def test_exactly_one_terminal_event_per_turn_and_few_info_lines(h: Harness) -> None:
    h.online.will("ok", ("raise", network_error()), "ok")
    pid = h.profile()
    sid = h.session(pid)
    ids = [h.ask(pid, sid)["turn_id"] for _ in range(3)]
    h.flush()
    lines = h.log_lines()
    for turn_id in ids:
        mine = [line for line in lines if line.get("turn_id") == turn_id]
        terminal = [line for line in mine if line.get("event") in ("turn.completed", "turn.failed")]
        assert len(terminal) == 1
        info = [line for line in mine if line["level"] == "INFO"]
        assert len(info) <= 3, [line.get("event") for line in info]  # documented limit: 3 INFO lines per turn
    assert h.rows("SELECT COUNT(*) AS n FROM turns")[0]["n"] == 3
