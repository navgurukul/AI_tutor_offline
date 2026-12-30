"""Overhead: the writer queue is fast, a turn is not slowed, and the analytics answer quickly on 20k turns."""

import statistics
import time
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.telemetry.config import TelemetrySettings
from ai_tutor.telemetry.hub import INFO_PRIORITY, Hub, Item
from ai_tutor.telemetry.tests import seed
from ai_tutor.telemetry.tests.harness import QUESTION, harness

U = "/api/v2/telemetry"


def test_enqueue_p99_is_under_a_millisecond(tmp_path: Path) -> None:
    hub = Hub(TelemetrySettings(enabled=True, queue_size=5000), tmp_path / "t")
    hub.start()
    try:
        samples = []
        for n in range(4000):
            started = time.perf_counter_ns()
            hub.submit(Item("event", INFO_PRIORITY, {
                "ts_ms": n, "level": "INFO", "event": "x.y", "profile_id": None, "session_id": None,
                "turn_id": None, "request_id": None, "payload": {"n": n},
            }))
            samples.append(time.perf_counter_ns() - started)
        samples.sort()
        p99 = samples[int(len(samples) * 0.99)] / 1e6
        assert p99 < 1.0, f"p99 {p99:.3f} ms"
    finally:
        hub.stop()


def median_turn_ms(h: Any, turns: int) -> float:
    pid = h.profile()
    sid = h.session(pid)
    times = []
    for _ in range(turns):
        started = time.perf_counter()
        assert h.ask(pid, sid, QUESTION)["turn_id"]
        times.append((time.perf_counter() - started) * 1000)
    return statistics.median(times)


def test_median_added_turn_latency_is_under_five_milliseconds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path / "off", monkeypatch, telemetry=None) as off:
        median_turn_ms(off, 5)  # warm up
        without = median_turn_ms(off, 40)
    with harness(tmp_path / "on", monkeypatch, telemetry={}) as on:
        median_turn_ms(on, 5)
        with_telemetry = median_turn_ms(on, 40)
    added = with_telemetry - without
    print(f"median turn: off {without:.2f} ms, on {with_telemetry:.2f} ms, added {added:.2f} ms")
    assert added < 5.0, added


def test_overview_and_timeseries_answer_in_under_300_ms_on_20k_turns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        seed.big(h.directory, 20_000)
        window = {"from": seed.BASE, "to": seed.BASE + 20 * seed.DAY}
        for path, params in (
            ("/overview", window),
            ("/timeseries", {"metric": "total_p95_ms", "bucket": "hour", "group_by": "mode", **window}),
            ("/timeseries", {"metric": "turns", "bucket": "day", **window}),
            ("/timeseries", {"metric": "cost_shadow_usd", "bucket": "day", **window}),
        ):
            h.client.get(U + path, params=params)  # warm the page cache
            started = time.perf_counter()
            response = h.client.get(U + path, params=params)
            elapsed = (time.perf_counter() - started) * 1000
            assert response.status_code == 200
            print(f"{path} {params.get('metric', '')}: {elapsed:.0f} ms")
            assert elapsed < 300, (path, params, elapsed)
        assert h.client.get(U + "/overview", params=window).json()["turns"] == 20_000
