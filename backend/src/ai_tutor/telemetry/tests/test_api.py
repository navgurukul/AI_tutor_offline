"""The API against a seeded dataset: numbers match independent arithmetic, enums answer 422, every route is documented."""

import json
import statistics
from collections import Counter
from typing import Any

import pytest

from ai_tutor.telemetry import queries
from ai_tutor.telemetry.tests import seed
from ai_tutor.telemetry.tests.harness import Harness, harness

ROWS = seed.hand_made()
U = "/api/v2/telemetry"


@pytest.fixture(scope="module")
def api(tmp_path_factory: pytest.TempPathFactory) -> Any:
    tmp_path = tmp_path_factory.mktemp("api")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    pricing = tmp_path / "pricing.toml"
    pricing.write_text(
        '[[model]]\nname = "deepseek-flash"\neffective = "2025-01-01"\ninput = 0.50\noutput = 2.00\ncache_hit = 0.05\n'
        '[[model]]\nname = "unused"\neffective = "2030-01-01"\ninput = 9\noutput = 9\n', encoding="utf-8")
    try:
        with harness(tmp_path, monkeypatch, telemetry={"pricing_file": str(pricing), "shadow_model": "deepseek-flash"}) as h:
            seed.write(h.directory, ROWS, events=[
                {"ts_ms": seed.BASE + 9 * seed.HOUR + 5000, "level": "INFO", "event": "memory.job_finished", "turn_id": "t000001", "payload": {"accepted": 2, "rejected": 1}},
                {"ts_ms": seed.BASE + 9 * seed.HOUR + 65_000, "level": "INFO", "event": "memory.job_finished", "turn_id": "t000002", "payload": {"accepted": 1, "rejected": 0}},
                {"ts_ms": seed.BASE + 2 * seed.DAY + 1, "level": "INFO", "event": "turn.refused", "payload": {"code": "TURN_IN_PROGRESS"}},
            ])
            yield h
    finally:
        monkeypatch.undo()


def get(h: Harness, path: str, **params: Any) -> Any:
    response = h.client.get(U + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def approx(value: float | None) -> Any:
    return None if value is None else pytest.approx(value, abs=1e-3)


# --- independent expectations ----------------------------------------------------------------


def mean(values: list[float]) -> float | None:
    data = [v for v in values if v is not None]
    return statistics.fmean(data) if data else None


def total(values: list[float]) -> float | None:
    data = [v for v in values if v is not None]
    return sum(data) if data else None


def completed_pct(rows: list[dict[str, Any]], column: str, q: float) -> float | None:
    return seed.percentile([r[column] for r in rows if r["status"] == "completed"], q)


EXPECT = {
    "turns": lambda r: len(r),
    "sessions": lambda r: len({x["session_id"] for x in r}),
    "profiles": lambda r: len({x["profile_id"] for x in r}),
    "completed": lambda r: sum(x["status"] == "completed" for x in r),
    "failed": lambda r: sum(x["status"] == "failed" for x in r),
    "interrupted": lambda r: sum(x["status"] == "cancelled" for x in r),
    "refused": lambda r: sum(x["guardrail_output"] in ("refused", "withdrawn") for x in r),
    "fallbacks": lambda r: sum(x["mode"] == "hybrid_fallback" for x in r),
    "error_rate": lambda r: sum(x["status"] == "failed" for x in r) / len(r),
    "fallback_rate": lambda r: sum(x["mode"] == "hybrid_fallback" for x in r) / len(r),
    "ttft_p50_ms": lambda r: completed_pct(r, "ttft_ms", 0.5),
    "ttft_p95_ms": lambda r: completed_pct(r, "ttft_ms", 0.95),
    "total_p50_ms": lambda r: completed_pct(r, "total_ms", 0.5),
    "total_p95_ms": lambda r: completed_pct(r, "total_ms", 0.95),
    "ttft_avg_ms": lambda r: mean([x["ttft_ms"] for x in r]),
    "tokens_per_sec_avg": lambda r: mean([x["tokens_per_sec"] for x in r]),
    "prompt_tokens": lambda r: total([x["prompt_tokens"] for x in r]),
    "completion_tokens": lambda r: total([x["completion_tokens"] for x in r]),
    "cache_hit_tokens": lambda r: total([x["cache_hit_tokens"] for x in r]),
    "retrieval_ms_avg": lambda r: mean([x["retrieval_ms"] for x in r]),
    "passages_sent_avg": lambda r: mean([x["passages_sent"] for x in r]),
    "history_messages_avg": lambda r: mean([x["history_messages"] for x in r]),
    "memories_injected": lambda r: total([x["memories_injected"] for x in r]),
}


def cost(row: dict[str, Any], model: str = "deepseek-flash") -> float | None:
    tokens_in, tokens_out = row["prompt_tokens"], row["completion_tokens"]
    if tokens_in is None or tokens_out is None:
        return None
    cached = row["cache_hit_tokens"] or 0
    return ((tokens_in - cached) * 0.50 + cached * 0.05 + tokens_out * 2.00) / 1e6


BUCKETS = {"minute": 60_000, "hour": seed.HOUR, "day": seed.DAY}


def test_the_catalog_lists_every_metric_with_its_meaning(api: Harness) -> None:
    catalog = get(api, "/metrics")
    assert {m["id"] for m in catalog} == set(queries.METRIC_IDS)
    assert set(EXPECT) | {"cost_billed_usd", "cost_shadow_usd"} == set(queries.METRIC_IDS)
    for metric in catalog:
        assert metric["label"] and metric["unit"] and metric["aggregation"] and metric["description"]
        assert metric["group_by"] == ["mode", "model", "profile"]


@pytest.mark.parametrize("bucket", ["minute", "hour", "day"])
@pytest.mark.parametrize("metric", sorted(EXPECT))
def test_every_metric_and_bucket_returns_the_right_points(api: Harness, metric: str, bucket: str) -> None:
    size = BUCKETS[bucket]
    start, end = seed.BASE, seed.BASE + 3 * seed.DAY
    body = get(api, "/timeseries", metric=metric, bucket=bucket, **{"from": start, "to": end})
    assert (body["metric"], body["bucket"]) == (metric, bucket)
    points = body["points"]
    assert len(points) == (end - 1) // size - start // size + 1
    by_bucket: dict[int, list[dict[str, Any]]] = {}
    for row in ROWS:
        by_bucket.setdefault(row["started_ms"] // size * size, []).append(row)
    for point in points:
        rows = by_bucket.get(point["t_ms"], [])
        assert point["count"] == len(rows)
        if not rows:
            assert point["value"] is None  # fill=null by default: an empty bucket is not a zero
        else:
            assert point["value"] == approx(EXPECT[metric](rows)), (metric, bucket, point["t_ms"])
    assert sum(p["count"] for p in points) == len(ROWS)


def test_fill_zero_and_grouping(api: Harness) -> None:
    body = get(api, "/timeseries", metric="turns", bucket="day", group_by="mode", fill="zero", **{"from": seed.BASE, "to": seed.BASE + 3 * seed.DAY})
    groups = {p["group"] for p in body["points"]}
    assert groups == {"online", "offline", "hybrid_fallback"}
    for group in groups:
        expected = Counter(r["started_ms"] // seed.DAY * seed.DAY for r in ROWS if r["mode"] == group)
        got = {p["t_ms"]: p["value"] for p in body["points"] if p["group"] == group}
        assert got == {t: expected.get(t, 0) for t in got}
    by_profile = get(api, "/timeseries", metric="turns", bucket="day", group_by="profile", **{"from": seed.BASE, "to": seed.BASE + 3 * seed.DAY})
    assert {p["group"] for p in by_profile["points"]} == set(seed.PROFILES)


def test_cost_is_billed_online_shadow_local_and_null_without_a_price(api: Harness) -> None:
    billed = get(api, "/timeseries", metric="cost_billed_usd", bucket="day", **{"from": seed.BASE, "to": seed.BASE + 3 * seed.DAY})
    shadow = get(api, "/timeseries", metric="cost_shadow_usd", bucket="day", **{"from": seed.BASE, "to": seed.BASE + 3 * seed.DAY})
    online = [r for r in ROWS if r["answered_by"] == "online" and cost(r) is not None]
    local = [r for r in ROWS if r["answered_by"] == "local" and cost(r) is not None]
    assert sum(p["value"] or 0 for p in billed["points"]) == pytest.approx(sum(cost(r) for r in online), rel=1e-6)
    assert sum(p["value"] or 0 for p in shadow["points"]) == pytest.approx(sum(cost(r) for r in local), rel=1e-6)
    overview = get(api, "/overview")
    assert overview["cost"]["shadow_note"] == "estimated, not billed"
    assert overview["cost"]["billed_usd"] == pytest.approx(sum(cost(r) for r in online), rel=1e-5)
    turn = get(api, "/turns/t000003")  # local: shadow only
    assert turn["cost"]["billed_usd"] is None and turn["cost"]["shadow_usd"] == pytest.approx(cost(ROWS[2]), rel=1e-6)
    failed = get(api, "/turns/t000004")  # online but no tokens: unknown, not 0
    assert failed["cost"] == {"billed_usd": None, "shadow_usd": None, "shadow_note": None}


def test_overview_counts_are_exact(api: Harness) -> None:
    body = get(api, "/overview")
    assert body["turns"] == 12 and body["sessions"] == 4 and body["profiles"] == 3
    assert (body["completed"], body["failed"], body["interrupted"], body["refused"]) == (9, 2, 1, 1)
    assert body["completed"] + body["failed"] + body["interrupted"] == body["turns"]
    assert body["fallbacks"] == {"total": 3, "by_reason": {"network": 1, "paused": 1, "timeout": 1}}
    assert body["refused_requests"] == 1
    assert body["error_rate"] == pytest.approx(2 / 12, abs=1e-4)
    assert body["tokens"] == {
        "prompt": sum(r["prompt_tokens"] or 0 for r in ROWS), "completion": sum(r["completion_tokens"] or 0 for r in ROWS),
        "cache_hit": sum(r["cache_hit_tokens"] or 0 for r in ROWS),
    }
    assert body["latency_ms"]["total_p50"] == approx(completed_pct(ROWS, "total_ms", 0.5))
    assert body["latency_ms"]["ttft_p95"] == approx(completed_pct(ROWS, "ttft_ms", 0.95))
    one = get(api, "/overview", profile_id="p-ravi")
    assert (one["turns"], one["sessions"], one["profiles"]) == (4, 1, 1)
    window = get(api, "/overview", **{"from": seed.BASE + seed.DAY, "to": seed.BASE + 2 * seed.DAY})
    assert window["turns"] == sum(seed.BASE + seed.DAY <= r["started_ms"] < seed.BASE + 2 * seed.DAY for r in ROWS)
    assert get(api, "/overview", mode="offline")["turns"] == 2


def test_session_summary_matches_hand_arithmetic(api: Harness) -> None:
    s = get(api, "/sessions/sA")
    assert s["turns"] == 4 and (s["completed"], s["failed"], s["cancelled"], s["fallbacks"]) == (3, 1, 0, 1)
    assert s["duration_ms"] == (180_000 + 9000) - 0  # last turn's end minus first turn's start
    assert s["follow_up_rate"] == pytest.approx(1 / 4)
    assert s["prompt_tokens"] == 300 and s["completion_tokens"] == 150
    assert s["ttft_p50_ms"] == approx(seed.percentile([1000, 500, 2000], 0.5))
    assert s["total_p95_ms"] == approx(seed.percentile([3000, 1000, 5000], 0.95))
    assert s["memories_extracted"] == 3 and s["memories_injected"] == 3
    assert s["interaction_mix"] == {"learning": 3, "follow_up": 1}
    assert s["fallback_reasons"] == {"network": 1} and s["failure_codes"] == {"LLM_TIMEOUT": 1}
    assert sorted(s["models_used"]) == ["ollama:qwen", "openai_compat:deepseek-flash"]
    assert [t["seq"] for t in s["timeline"]] == [1, 2, 3, 4]
    assert s["avg_history_messages"] == 2 and s["avg_passages_sent"] == 3


def test_profile_summary_and_patterns(api: Harness) -> None:
    p = get(api, "/profiles/p-ravi", tz_offset_minutes=330)
    assert (p["sessions"], p["turns"], p["active_days"]) == (1, 4, 2)
    assert p["fallbacks"] == 1 and p["failed"] == 0
    assert p["usage_by_hour"]["15"] == 2 and p["usage_by_hour"]["16"] == 2  # 10:00 and 11:00 UTC + 5:30
    assert p["usage_by_hour"]["10"] == 0
    assert p["usage_by_weekday"]["3"] == 2 and p["usage_by_weekday"]["4"] == 2  # Wed (day 2) and Thu (day 3)
    assert [d["turns"] for d in p["daily"]] == [2, 2]
    assert p["fallback_reasons"] == {"paused": 1}
    assert len(p["sessions_detail"]) == 1 and p["sessions_detail"][0]["session_id"] == "sC"
    asha = get(api, "/profiles/p-asha")
    assert asha["memory_growth"] == [{"day": "2025-12-23", "accepted": 3, "cumulative": 3}]
    assert asha["active_days"] == 2 and asha["sessions"] == 2
    listing = get(api, "/profiles")
    assert [x["profile_id"] for x in listing["items"]] == ["p-meena", "p-ravi", "p-asha"]  # most recent first


def test_turn_detail_has_hits_memories_events_and_no_text(api: Harness) -> None:
    api.flush()
    import sqlite3

    conn = sqlite3.connect(api.directory / "telemetry.db")
    conn.execute("INSERT INTO retrieval_hits VALUES ('t000001', 1, 'c1', 'b1', 0.1, 1), ('t000001', 2, 'c2', 'b1', 0.3, 0)")
    conn.execute("INSERT INTO turn_memory_used VALUES ('t000001', 'm1')")
    conn.commit()
    conn.close()
    t = get(api, "/turns/t000001")
    assert [h["rank"] for h in t["retrieval_hits"]] == [1, 2] and t["retrieval_hits"][0]["sent_in_prompt"] is True
    assert t["memory_ids"] == ["m1"]
    assert [e["event"] for e in t["events"]] == ["memory.job_finished"] and t["events"][0]["payload"]["accepted"] == 2
    assert t["trace"] is None and t["trace_status"]["captured"] is False
    assert api.client.get(f"{U}/turns/nope-not-here").status_code == 404


def test_turn_list_filters_and_cursor_pagination(api: Harness) -> None:
    seen: list[str] = []
    cursor = None
    while True:
        page = get(api, "/turns", limit=5, **({"cursor": cursor} if cursor else {}))
        seen += [t["turn_id"] for t in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == [r["turn_id"] for r in sorted(ROWS, key=lambda r: (r["started_ms"], r["turn_id"]), reverse=True)]
    oldest = get(api, "/turns", order="oldest", limit=3)
    assert [t["turn_id"] for t in oldest["items"]] == ["t000001", "t000002", "t000003"]
    assert {t["turn_id"] for t in get(api, "/turns", status="failed")["items"]} == {"t000004", "t000012"}
    assert len(get(api, "/turns", mode="offline")["items"]) == 2
    assert len(get(api, "/turns", model="ollama:qwen")["items"]) == 4
    assert len(get(api, "/turns", session_id="sC", interaction="follow_up")["items"]) == 1
    assert len(get(api, "/turns", error_code="LLM_TIMEOUT")["items"]) == 2
    assert api.client.get(f"{U}/turns", params={"cursor": "garbage"}).status_code == 422


@pytest.mark.parametrize(
    ("path", "params", "valid"),
    [
        ("/timeseries", {"metric": "nope"}, "turns"),
        ("/timeseries", {"metric": "turns", "bucket": "week"}, "minute"),
        ("/timeseries", {"metric": "turns", "group_by": "colour"}, "profile"),
        ("/timeseries", {"metric": "turns", "fill": "one"}, "zero"),
        ("/overview", {"mode": "fast"}, "hybrid_fallback"),
        ("/turns", {"status": "ok"}, "completed"),  # `ok` is not a status: the code says completed
        ("/turns", {"answered_by": "cloud"}, "local"),
        ("/export", {"scope": "everything"}, "redacted"),
    ],
)
def test_invalid_enum_values_are_422_and_name_the_valid_ones(api: Harness, path: str, params: dict[str, str], valid: str) -> None:
    response = api.client.get(U + path, params=params)
    assert response.status_code == 422
    assert valid in json.dumps(response.json()["errors"])


def test_a_range_with_too_many_buckets_and_a_backwards_range_are_422(api: Harness) -> None:
    too_big = api.client.get(U + "/timeseries", params={"metric": "turns", "bucket": "minute", "from": 0, "to": seed.DAY * 30})
    assert too_big.status_code == 422 and too_big.json()["code"] == "RANGE_TOO_LARGE"
    backwards = api.client.get(U + "/overview", params={"from": 10, "to": 5})
    assert backwards.status_code == 422 and backwards.json()["code"] == "INVALID_RANGE"


def test_every_telemetry_route_is_documented(api: Harness) -> None:
    spec = api.app.openapi()
    paths = {p: item for p, item in spec["paths"].items() if p.startswith(U)}
    assert len(paths) == 11
    for path, item in paths.items():
        for method, op in item.items():
            where = f"{method.upper()} {path}"
            assert op.get("summary") and op.get("description") and op.get("tags") == ["telemetry"], where
            for parameter in op.get("parameters", []):
                assert parameter.get("description"), f"{where}: parameter {parameter['name']} has no description"
            ok = op["responses"]["200"]
            assert ok.get("description"), where
            content = ok.get("content", {})
            assert content and all("example" in c or "examples" in c for c in content.values()), f"{where}: no example"
    schema = spec["components"]["schemas"]["TurnRow"]["properties"]
    assert all(prop.get("description") for prop in schema.values())


def test_the_telemetry_routes_are_loopback_only(api: Harness) -> None:
    from fastapi.testclient import TestClient

    outside = TestClient(api.app, client=("203.0.113.9", 5555))
    response = outside.get(U + "/overview")
    assert response.status_code == 403 and response.json()["code"] == "LOOPBACK_ONLY"
