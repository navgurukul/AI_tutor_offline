"""Analytics as SQL views, computed when asked. There are no rollup tables.

The views use one percentile aggregate, `pct(value, q)`, registered on each read connection
(SQLite has none). They are TEMP views, created per connection, so the database file itself
stays free of anything that needs this program to read it.

Percentile definition (the only one in the code base): NULLs are ignored; the rest are sorted;
for q in [0, 1] and n values the rank is q * (n - 1) and the result is the linear interpolation
between the two nearest values (the same as numpy's default). No values: NULL.
"""

import math
import sqlite3
from typing import Any


class _Percentile:
    def __init__(self) -> None:
        self.values: list[float] = []
        self.q = 0.5

    def step(self, value: Any, q: Any) -> None:
        if value is not None:
            self.values.append(float(value))
        self.q = float(q)

    def finalize(self) -> float | None:
        return percentile(self.values, self.q)


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = q * (len(ordered) - 1)
    low, high = math.floor(rank), math.ceil(rank)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


SESSION_VIEW = """
CREATE TEMP VIEW v_session_summary AS
SELECT
    t.session_id, MAX(t.profile_id) AS profile_id, MAX(t.device_id) AS device_id,
    COALESCE(MIN(s.created_ms), MIN(t.started_ms)) AS created_ms,
    MAX(s.class) AS class_level, MAX(s.subject) AS subject, MAX(s.language) AS language,
    COUNT(t.turn_id) AS turns,
    MIN(t.started_ms) AS first_started_ms,
    MAX(t.started_ms + t.total_ms) AS last_ended_ms,
    MAX(t.started_ms + t.total_ms) - MIN(t.started_ms) AS duration_ms,
    SUM(t.status = 'completed') AS completed,
    SUM(t.status = 'failed') AS failed,
    SUM(t.status = 'cancelled') AS cancelled,
    SUM(t.mode = 'hybrid_fallback') AS fallbacks,
    SUM(t.mode = 'online') AS online_turns,
    SUM(t.mode = 'offline') AS offline_turns,
    SUM(t.interaction = 'follow_up') AS follow_ups,
    SUM(t.interaction IS NOT NULL) AS interaction_known,
    SUM(t.prompt_tokens) AS prompt_tokens,
    SUM(t.completion_tokens) AS completion_tokens,
    SUM(t.cache_hit_tokens) AS cache_hit_tokens,
    pct(CASE WHEN t.status = 'completed' THEN t.ttft_ms END, 0.5) AS ttft_p50_ms,
    pct(CASE WHEN t.status = 'completed' THEN t.ttft_ms END, 0.95) AS ttft_p95_ms,
    pct(CASE WHEN t.status = 'completed' THEN t.total_ms END, 0.5) AS total_p50_ms,
    pct(CASE WHEN t.status = 'completed' THEN t.total_ms END, 0.95) AS total_p95_ms,
    AVG(t.retrieval_ms) AS avg_retrieval_ms,
    AVG(t.top1_distance) AS avg_top1_distance,
    AVG(t.passages_found) AS avg_passages_found,
    AVG(t.passages_sent) AS avg_passages_sent,
    AVG(t.history_messages) AS avg_history_messages,
    SUM(t.memories_injected) AS memories_injected,
    (SELECT COALESCE(SUM(json_extract(e.payload, '$.accepted')), 0)
       FROM events e JOIN turns t2 ON t2.turn_id = e.turn_id
      WHERE e.event = 'memory.job_finished' AND t2.session_id = t.session_id) AS memories_extracted
FROM turns t LEFT JOIN sessions s ON s.session_id = t.session_id
GROUP BY t.session_id
"""

PROFILE_VIEW = """
CREATE TEMP VIEW v_profile_summary AS
SELECT
    t.profile_id,
    COUNT(DISTINCT t.session_id) AS sessions,
    COUNT(*) AS turns,
    MIN(t.started_ms) AS first_started_ms,
    MAX(t.started_ms) AS last_started_ms,
    COUNT(DISTINCT strftime('%Y-%m-%d', t.started_ms / 1000, 'unixepoch')) AS active_days,
    SUM(t.status = 'completed') AS completed,
    SUM(t.status = 'failed') AS failed,
    SUM(t.status = 'cancelled') AS cancelled,
    SUM(t.mode = 'hybrid_fallback') AS fallbacks,
    SUM(t.prompt_tokens) AS prompt_tokens,
    SUM(t.completion_tokens) AS completion_tokens,
    SUM(t.cache_hit_tokens) AS cache_hit_tokens,
    pct(CASE WHEN t.status = 'completed' THEN t.ttft_ms END, 0.5) AS ttft_p50_ms,
    pct(CASE WHEN t.status = 'completed' THEN t.ttft_ms END, 0.95) AS ttft_p95_ms,
    pct(CASE WHEN t.status = 'completed' THEN t.total_ms END, 0.5) AS total_p50_ms,
    pct(CASE WHEN t.status = 'completed' THEN t.total_ms END, 0.95) AS total_p95_ms,
    SUM(t.memories_injected) AS memories_injected,
    (SELECT COALESCE(SUM(json_extract(e.payload, '$.accepted')), 0)
       FROM events e JOIN turns t2 ON t2.turn_id = e.turn_id
      WHERE e.event = 'memory.job_finished' AND t2.profile_id = t.profile_id) AS memories_extracted
FROM turns t
GROUP BY t.profile_id
"""


def prepare(conn: sqlite3.Connection) -> sqlite3.Connection:
    """Registers `pct` and creates the views on a read connection."""
    conn.create_aggregate("pct", 2, _Percentile)
    conn.execute(SESSION_VIEW)
    conn.execute(PROFILE_VIEW)
    return conn
