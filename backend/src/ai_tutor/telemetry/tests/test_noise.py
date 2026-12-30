"""Noise: what the app logs when nothing is going on, and which request lines earn INFO."""

import logging
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.telemetry import http_policy
from ai_tutor.telemetry.tests.harness import QUESTION, Harness, harness


@pytest.fixture
def h(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    with harness(tmp_path, monkeypatch, telemetry={}, logging={"slow_ms": 150}) as instance:
        yield instance


def info_lines(h: Harness, since: int = 0) -> list[dict[str, Any]]:
    h.flush()
    import time

    time.sleep(0.3)  # the log queue's thread
    return [line for line in h.log_lines()[since:] if line["level"] not in ("DEBUG",)]


def test_a_hundred_polls_of_the_online_switch_make_no_info_line_and_no_event(h: Harness) -> None:
    before = len(info_lines(h))
    events_before = h.rows("SELECT COUNT(*) AS n FROM events")[0]["n"]
    for _ in range(100):
        assert h.client.get("/api/v2/online").status_code == 200
    for _ in range(20):
        assert h.client.get("/health").status_code == 200
    assert info_lines(h)[before:] == []
    assert h.rows("SELECT COUNT(*) AS n FROM events")[0]["n"] == events_before
    debug = [line for line in h.log_lines("debug.log") if line.get("event") == "http.request"]
    assert len([d for d in debug if d["route"] == "/api/v2/online"]) == 100  # still there, at DEBUG


def test_telemetry_api_traffic_is_quiet_and_never_becomes_an_event(h: Harness) -> None:
    pid = h.profile()
    h.ask(pid, None)
    h.flush()
    events = h.rows("SELECT COUNT(*) AS n FROM events")[0]["n"]
    before = len(info_lines(h))
    for path in ("/overview", "/turns", "/profiles", "/health", "/metrics", "/sessions"):
        assert h.client.get("/api/v2/telemetry" + path).status_code == 200
    assert info_lines(h)[before:] == []
    assert h.rows("SELECT COUNT(*) AS n FROM events")[0]["n"] == events
    assert not [e for e in h.rows("SELECT event FROM events") if e["event"].startswith("http.")]


def test_errors_slow_requests_and_writes_to_turns_are_info(h: Harness) -> None:
    async def boom() -> None:
        raise RuntimeError("kaboom")

    async def slow() -> dict[str, str]:
        import asyncio

        await asyncio.sleep(0.25)
        return {"ok": "1"}

    h.app.add_api_route("/boom", boom)
    h.app.add_api_route("/slow", slow)
    before = len(info_lines(h))
    assert h.client.get("/boom").status_code == 500
    assert h.client.get("/slow").status_code == 200
    assert h.client.get("/api/v2/profiles/" + "0" * 32).status_code == 404  # a 404 that matched a route
    pid = h.profile()  # POST /profiles
    h.ask(pid, None)  # POST .../turns
    lines = [line for line in info_lines(h)[before:] if line.get("event") == "http.request"]
    seen = {(line["method"], line["route"], line["status"]) for line in lines}
    assert ("GET", "/boom", 500) in seen
    assert ("GET", "/slow", 200) in seen
    assert ("GET", "/api/v2/profiles/{profile_id}", 404) in seen
    assert ("POST", "/api/v2/profiles", 201) in seen
    assert ("POST", "/api/v2/profiles/{profile_id}/turns", 200) in seen
    assert not [line for line in lines if line["method"] == "GET" and line["status"] == 200 and line["route"] != "/slow"]


def test_unmatched_404s_make_one_warning_per_path_per_ten_minutes_with_the_suppressed_count(h: Harness) -> None:
    clock = [1000.0]
    http_policy.reset_unmatched(lambda: clock[0])
    before = len(info_lines(h))
    for _ in range(5):
        assert h.client.get("/wp-login.php").status_code == 404
    assert h.client.get("/other.php").status_code == 404
    warnings = [line for line in info_lines(h)[before:] if line.get("event") == "http.unmatched_route"]
    assert [(w["path"], w["suppressed"]) for w in warnings] == [("/wp-login.php", 0), ("/other.php", 0)]
    clock[0] += 601
    before = len(info_lines(h))
    assert h.client.get("/wp-login.php").status_code == 404
    again = [line for line in info_lines(h)[before:] if line.get("event") == "http.unmatched_route"]
    assert [(w["path"], w["suppressed"]) for w in again] == [("/wp-login.php", 4)]
    assert all(line.get("route") != "/wp-login.php" for line in h.log_lines() if line.get("event") == "http.request")


def test_the_unmatched_path_memory_is_bounded() -> None:
    policy = http_policy._Unmatched()
    for i in range(10_000):
        policy.allow("GET", f"/scan/{i}")
    assert len(policy._seen) <= http_policy.UNMATCHED_MAX_KEYS


def test_idle_volume_is_far_below_ten_info_lines_a_minute(h: Harness) -> None:
    """A UI idles by polling the switch and health; five seconds of that, scaled to a minute."""
    import time

    h.flush()
    before = len(info_lines(h))
    start = time.time()
    while time.time() - start < 5:
        h.client.get("/api/v2/online")
        h.client.get("/health")
        h.client.get("/api/v2/telemetry/health")
        time.sleep(0.05)
    per_minute = len(info_lines(h)[before:]) * 60 / (time.time() - start)
    assert per_minute < 10, per_minute


def test_one_turn_is_a_handful_of_info_lines_and_stage_detail_is_debug(h: Harness) -> None:
    pid = h.profile()
    before = len(info_lines(h))
    turn_id = h.ask(pid, None, QUESTION)["turn_id"]
    mine = [line for line in info_lines(h)[before:] if line.get("turn_id") == turn_id]
    assert [line["event"] for line in mine if line["level"] == "INFO"].count("turn.completed") == 1
    assert len(mine) <= 3
    stages = [line for line in h.log_lines("debug.log") if line.get("turn_id") == turn_id and line.get("event") == "turn.stage"]
    assert {s["stage"] for s in stages} >= {"accepted", "retrieved", "streaming", "done"}
    assert all(line["level"] == "DEBUG" for line in stages)


def test_unknown_event_fields_are_dropped_in_production_and_raise_under_test(h: Harness) -> None:
    from ai_tutor.common.logs import log_event
    from ai_tutor.telemetry import registry, runtime

    logger = logging.getLogger("ai_tutor.test")
    with pytest.raises(registry.UnknownEventField):
        log_event(logger, "profile.deleted", student_question="leak")
    runtime.state.strict = False
    try:
        log_event(logger, "profile.deleted", profile_id="p1", student_question="leak-canary")
    finally:
        runtime.state.strict = True
    h.flush()
    import time

    time.sleep(0.3)
    text = (h.log_dir / "backend.log").read_text(encoding="utf-8") + (h.log_dir / "debug.log").read_text(encoding="utf-8")
    assert "leak-canary" not in text
