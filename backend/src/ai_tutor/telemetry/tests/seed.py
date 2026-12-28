"""A seeded multi-day dataset written straight into telemetry.db, and its independent expectations.

The rows are plain Python dicts; the tests compute what the API must say from these dicts with their
own arithmetic (not from the SQL), so a wrong view cannot agree with a wrong test.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any

from ai_tutor.telemetry import store
from ai_tutor.telemetry.columns import NAMES

DAY = 24 * 3600 * 1000
HOUR = 3600 * 1000
BASE = 1_766_448_000_000  # 2025-12-23T00:00:00Z, a Tuesday
PROFILES = ("p-asha", "p-ravi", "p-meena")


def turn(i: int, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = dict.fromkeys(NAMES)
    row.update(
        turn_id=f"t{i:06d}", session_id="s0", profile_id="p-asha", device_id="dev", seq=1, started_ms=BASE,
        mode="online", answered_by="online", online_attempted=1, model="openai_compat:deepseek-flash",
        model_chain="openai_compat:deepseek-flash", status="completed", template_set="deepseek-v2",
        question_chars=30, answer_chars=300, interaction="learning", total_ms=2000, ttft_ms=800,
        generation_ms=1200, prompt_tokens=100, completion_tokens=50, cache_hit_tokens=20, tokens_per_sec=41.7,
        passages_found=4, passages_sent=3, context_chars=900, retrieval_ms=20, top1_distance=0.1,
        history_messages=2, history_chars=100, history_truncated=0, memories_injected=1, memory_chars=10,
        prompt_build_ms=2,
    )
    row.update(over)
    return row


def hand_made() -> list[dict[str, Any]]:
    """Twelve turns in three sessions of two profiles over three days, each fact chosen by hand."""
    d1, d2, d3 = BASE, BASE + DAY, BASE + 2 * DAY
    return [
        # session sA (asha, day 1, 09:00 UTC): 4 turns, one local fallback, one follow-up
        turn(1, session_id="sA", seq=1, started_ms=d1 + 9 * HOUR, total_ms=3000, ttft_ms=1000),
        turn(2, session_id="sA", seq=2, started_ms=d1 + 9 * HOUR + 60_000, interaction="follow_up", total_ms=1000, ttft_ms=500),
        turn(3, session_id="sA", seq=3, started_ms=d1 + 9 * HOUR + 120_000, mode="hybrid_fallback", answered_by="local",
             model="ollama:qwen", model_chain="openai_compat:deepseek-flash,ollama:qwen", fallback_reason="network",
             online_error_code="LLM_UNAVAILABLE", total_ms=5000, ttft_ms=2000, generation_ms=3000, prefill_ms=900,
             load_ms=10, cache_hit_tokens=None, memories_injected=0, memory_chars=0, template_set="poc-v1"),
        turn(4, session_id="sA", seq=4, started_ms=d1 + 9 * HOUR + 180_000, status="failed", error_code="LLM_TIMEOUT",
             failed_stage="streaming", answered_by="online", total_ms=9000, ttft_ms=None, generation_ms=None,
             prompt_tokens=None, completion_tokens=None, cache_hit_tokens=None, tokens_per_sec=None, answer_chars=None),
        # session sB (asha, day 2, 20:00 UTC): 2 turns, one cancelled
        turn(5, session_id="sB", seq=1, started_ms=d2 + 20 * HOUR, total_ms=4000, ttft_ms=1500),
        turn(6, session_id="sB", seq=2, started_ms=d2 + 20 * HOUR + 30_000, status="cancelled", error_code="CANCELLED",
             total_ms=700, ttft_ms=300, generation_ms=400, tokens_per_sec=None, prompt_tokens=None, completion_tokens=None,
             cache_hit_tokens=None),
        # session sC (ravi, day 2 and 3): 4 turns
        turn(7, session_id="sC", profile_id="p-ravi", seq=1, started_ms=d2 + 10 * HOUR, mode="offline", answered_by="local",
             model="ollama:qwen", model_chain="ollama:qwen", online_attempted=0, total_ms=6000, ttft_ms=2500,
             generation_ms=3500, prefill_ms=800, load_ms=0, cache_hit_tokens=None, memories_injected=0, memory_chars=0,
             template_set="poc-v1"),
        turn(8, session_id="sC", profile_id="p-ravi", seq=2, started_ms=d2 + 10 * HOUR + 90_000, mode="offline",
             answered_by="local", model="ollama:qwen", model_chain="ollama:qwen", online_attempted=0, total_ms=8000,
             ttft_ms=3000, generation_ms=5000, prefill_ms=1000, load_ms=0, cache_hit_tokens=None, memories_injected=0,
             memory_chars=0, template_set="poc-v1", interaction="follow_up"),
        turn(9, session_id="sC", profile_id="p-ravi", seq=3, started_ms=d3 + 11 * HOUR, guardrail_output="withdrawn",
             total_ms=2500, ttft_ms=900),
        turn(10, session_id="sC", profile_id="p-ravi", seq=4, started_ms=d3 + 11 * HOUR + 45_000, mode="hybrid_fallback",
             answered_by="local", model="ollama:qwen", model_chain="openai_compat:deepseek-flash,ollama:qwen",
             fallback_reason="paused", online_attempted=0, total_ms=7000, ttft_ms=2800, generation_ms=4200, prefill_ms=700,
             load_ms=0, cache_hit_tokens=None, memories_injected=0, memory_chars=0, template_set="poc-v1"),
        # a profile with one turn
        turn(11, session_id="sD", profile_id="p-meena", seq=1, started_ms=d3 + 15 * HOUR, total_ms=1500, ttft_ms=600),
        turn(12, session_id="sD", profile_id="p-meena", seq=2, started_ms=d3 + 15 * HOUR + 20_000, mode="hybrid_fallback",
             answered_by="none", model="none", model_chain=None, status="failed", error_code="LLM_TIMEOUT",
             failed_stage="retrieved", fallback_reason="timeout", online_error_code="FIRST_WORD_TIMEOUT", total_ms=11000,
             ttft_ms=None, generation_ms=None, prompt_tokens=None, completion_tokens=None, cache_hit_tokens=None,
             tokens_per_sec=None, answer_chars=None, memories_injected=None, memory_chars=None),
    ]


SESSIONS = {
    "sA": ("p-asha", BASE + 9 * HOUR - 1000), "sB": ("p-asha", BASE + DAY + 20 * HOUR - 1000),
    "sC": ("p-ravi", BASE + DAY + 10 * HOUR - 1000), "sD": ("p-meena", BASE + 2 * DAY + 15 * HOUR - 1000),
}


def write(directory: Path, rows: list[dict[str, Any]], extra_sessions: dict[str, tuple[str, int]] | None = None,
          events: list[dict[str, Any]] | None = None) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    conn = store.open_writer(directory / "telemetry.db", store.TELEMETRY_MIGRATIONS)
    try:
        conn.execute("BEGIN")
        names = ", ".join(NAMES)
        marks = ", ".join(f":{n}" for n in NAMES)
        conn.executemany(f"INSERT OR REPLACE INTO turns ({names}) VALUES ({marks})", rows)
        for sid, (pid, created) in {**SESSIONS, **(extra_sessions or {})}.items():
            conn.execute("INSERT OR IGNORE INTO sessions VALUES (?, ?, 'dev', ?, 9, 'science', 'en')", (sid, pid, created))
        for event in events or []:
            conn.execute(
                "INSERT INTO events (ts_ms, level, event, profile_id, session_id, turn_id, request_id, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
                (event["ts_ms"], event["level"], event["event"], event.get("profile_id"), event.get("session_id"),
                 event.get("turn_id"), json.dumps(event.get("payload", {}))),
            )
        conn.execute("COMMIT")
    finally:
        conn.close()


def big(directory: Path, count: int) -> None:
    """`count` pseudo-random turns over 20 days, for the speed tests."""
    import random

    rng = random.Random(7)
    rows = []
    for i in range(count):
        status = rng.choices(["completed", "failed", "cancelled"], [90, 6, 4])[0]
        mode = rng.choice(["online", "online", "hybrid_fallback", "offline"])
        rows.append(turn(
            100_000 + i, session_id=f"b{i // 5}", profile_id=PROFILES[i % 3], seq=i % 5 + 1,
            started_ms=BASE + rng.randrange(20 * DAY), status=status, mode=mode,
            total_ms=rng.randrange(500, 15000), ttft_ms=rng.randrange(200, 5000),
            model=("openai_compat:deepseek-flash" if mode == "online" else "ollama:qwen"),
            answered_by="online" if mode == "online" else "local",
        ))
    sessions = {f"b{i // 5}": (PROFILES[(i // 5 * 5) % 3], BASE) for i in range(count)}
    write(directory, rows, sessions)


def percentile(values: list[float], q: float) -> float | None:
    """Independent of the code under test: linear interpolation between closest ranks."""
    data = sorted(v for v in values if v is not None)
    if not data:
        return None
    position = q * (len(data) - 1)
    lower = int(position)
    fraction = position - lower
    upper = min(lower + 1, len(data) - 1)
    return data[lower] + (data[upper] - data[lower]) * fraction


def connect(directory: Path) -> sqlite3.Connection:
    return sqlite3.connect(directory / "telemetry.db")
