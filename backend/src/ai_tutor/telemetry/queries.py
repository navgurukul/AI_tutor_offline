"""Reading the telemetry: every number the API returns is computed here, from SQL, when asked.

Counts, precisely (a "turn" is one row of `turns`; the window is `from <= started_ms < to`):

    turns            rows in the window
    sessions         distinct session_id among those rows
    profiles         distinct profile_id among those rows
    completed        status = completed (a replacement reply after a guardrail still counts)
    failed           status = failed
    interrupted      status = cancelled (the student stopped it, or the turn was never opened)
    refused          completed turns whose guardrail_output is refused or withdrawn
    refused_requests `turn.refused` events in the window: questions rejected before a turn existed
    fallbacks        mode = hybrid_fallback, split by fallback_reason
    error_rate       failed / turns, or NULL with no turns
    latency p50/p95  over completed turns, see views.percentile
"""

import base64
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_tutor.common.errors import TutorError
from ai_tutor.telemetry import columns, store, views
from ai_tutor.telemetry.config import DB_FILE, TRACE_FILE
from ai_tutor.telemetry.pricing import Pricing, turn_cost

HOUR_MS = 3600 * 1000
DAY_MS = 24 * HOUR_MS
BUCKET_MS = {"minute": 60_000, "hour": HOUR_MS, "day": DAY_MS}
DEFAULT_SPAN = {"minute": 2 * HOUR_MS, "hour": 2 * DAY_MS, "day": 30 * DAY_MS}
MAX_POINTS = 5000
GROUPS = {"mode": "mode", "model": "model", "profile": "profile_id"}

STATUS_LIST = ("completed", "failed", "cancelled")


@dataclass(frozen=True)
class Metric:
    id: str
    label: str
    unit: str
    aggregation: str
    description: str
    expr: str = ""  # SQL over the turns in a bucket; empty for the Python-side cost metrics
    ratio_of: tuple[str, str] | None = None


def _completed(column: str, q: float) -> str:
    return f"pct(CASE WHEN status = 'completed' THEN {column} END, {q})"


METRICS: tuple[Metric, ...] = (
    Metric("turns", "Turns", "turns", "count", "Turns started in the bucket.", "COUNT(*)"),
    Metric("sessions", "Active sessions", "sessions", "count_distinct", "Distinct chats with a turn in the bucket.", "COUNT(DISTINCT session_id)"),
    Metric("profiles", "Active profiles", "profiles", "count_distinct", "Distinct student profiles with a turn in the bucket.", "COUNT(DISTINCT profile_id)"),
    Metric("completed", "Completed turns", "turns", "count", "Turns with status completed.", "SUM(status = 'completed')"),
    Metric("failed", "Failed turns", "turns", "count", "Turns with status failed.", "SUM(status = 'failed')"),
    Metric("interrupted", "Interrupted turns", "turns", "count", "Turns with status cancelled: stopped by the student, or never opened.", "SUM(status = 'cancelled')"),
    Metric("refused", "Refused or withdrawn answers", "turns", "count", "Completed turns whose answer a guardrail refused or withdrew.", "SUM(CASE WHEN guardrail_output IN ('refused', 'withdrawn') THEN 1 ELSE 0 END)"),
    Metric("fallbacks", "Fallbacks to the local model", "turns", "count", "Turns where the online model was due or asked but the local model had to answer.", "SUM(mode = 'hybrid_fallback')"),
    Metric("error_rate", "Error rate", "ratio", "ratio", "failed turns divided by all turns in the bucket.", "1.0 * SUM(status = 'failed') / COUNT(*)"),
    Metric("fallback_rate", "Fallback rate", "ratio", "ratio", "fallback turns divided by all turns in the bucket.", "1.0 * SUM(mode = 'hybrid_fallback') / COUNT(*)"),
    Metric("ttft_p50_ms", "Time to first word, median", "ms", "p50", "Question accepted to first word, completed turns.", _completed("ttft_ms", 0.5)),
    Metric("ttft_p95_ms", "Time to first word, p95", "ms", "p95", "As above, 95th percentile.", _completed("ttft_ms", 0.95)),
    Metric("total_p50_ms", "Total time, median", "ms", "p50", "Question accepted to the turn's end, completed turns.", _completed("total_ms", 0.5)),
    Metric("total_p95_ms", "Total time, p95", "ms", "p95", "As above, 95th percentile.", _completed("total_ms", 0.95)),
    Metric("ttft_avg_ms", "Time to first word, mean", "ms", "avg", "Mean of ttft_ms over turns with a first word.", "AVG(ttft_ms)"),
    Metric("tokens_per_sec_avg", "Speed, mean", "tokens/s", "avg", "Mean of tokens_per_sec over turns that reported it.", "AVG(tokens_per_sec)"),
    Metric("prompt_tokens", "Prompt tokens", "tokens", "sum", "Sum of prompt tokens the engines reported.", "SUM(prompt_tokens)"),
    Metric("completion_tokens", "Completion tokens", "tokens", "sum", "Sum of answer tokens the engines reported.", "SUM(completion_tokens)"),
    Metric("cache_hit_tokens", "Cached prompt tokens", "tokens", "sum", "Sum of prompt tokens read from the provider's cache.", "SUM(cache_hit_tokens)"),
    Metric("retrieval_ms_avg", "Search time, mean", "ms", "avg", "Mean of retrieval_ms over turns that searched.", "AVG(retrieval_ms)"),
    Metric("passages_sent_avg", "Passages sent, mean", "passages", "avg", "Mean passages given to the model.", "AVG(passages_sent)"),
    Metric("history_messages_avg", "History size, mean", "lines", "avg", "Mean history lines in the prompt.", "AVG(history_messages)"),
    Metric("memories_injected", "Memories injected", "memories", "sum", "Sum of learned memories put into online prompts.", "SUM(memories_injected)"),
    Metric("cost_billed_usd", "Billed cost", "USD", "sum", "Online turns priced from pricing.toml. Missing price gives null.", ""),
    Metric("cost_shadow_usd", "Shadow cost", "USD", "sum", "Local turns priced as the shadow online model would have billed them. Estimated, not billed.", ""),
)
METRIC_IDS = tuple(metric.id for metric in METRICS)
BY_ID = {metric.id: metric for metric in METRICS}


def invalid(code: str, detail: str) -> TutorError:
    return TutorError(code, detail, status=422, title="Request is not valid")


# --- connections ----------------------------------------------------------------------------


class Analytics:
    def __init__(self, directory: Path, pricing: Pricing, shadow_model: str) -> None:
        self.directory = directory
        self.pricing = pricing
        self.shadow_model = shadow_model

    @contextmanager
    def reader(self) -> Iterator[sqlite3.Connection]:
        path = self.directory / DB_FILE
        if path.exists():
            conn = store.open_reader(path)
        else:  # nothing written yet: every query answers empty
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            store.migrate(conn, store.TELEMETRY_MIGRATIONS)
        try:
            yield views.prepare(conn)
        finally:
            conn.close()

    def trace_path(self) -> Path:
        return self.directory / TRACE_FILE

    # --- helpers ---------------------------------------------------------------------------

    def window(self, from_ms: int | None, to_ms: int | None) -> tuple[int, int]:
        end = int(time.time() * 1000) + 1 if to_ms is None else to_ms
        start = 0 if from_ms is None else from_ms
        if start > end:
            raise invalid("INVALID_RANGE", "`from` must not be after `to`.")
        return start, end


def _where(
    start: int, end: int, profile_id: str | None = None, mode: str | None = None, extra: list[tuple[str, Any]] = (),  # type: ignore[assignment]
) -> tuple[str, list[Any]]:
    clauses, params = ["started_ms >= ?", "started_ms < ?"], [start, end]
    if profile_id:
        clauses.append("profile_id = ?")
        params.append(profile_id)
    if mode:
        clauses.append("mode = ?")
        params.append(mode)
    for clause, value in extra:
        clauses.append(clause)
        params.append(value)
    return " AND ".join(clauses), params


def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return None if row is None else {key: row[key] for key in row.keys()}


def _round(value: Any, digits: int = 1) -> Any:
    return round(value, digits) if isinstance(value, float) else value


# --- overview --------------------------------------------------------------------------------


def overview(
    an: Analytics, conn: sqlite3.Connection, start: int, end: int, profile_id: str | None, mode: str | None
) -> dict[str, Any]:
    where, params = _where(start, end, profile_id, mode)
    row = conn.execute(
        f"""SELECT COUNT(*) AS turns, COUNT(DISTINCT session_id) AS sessions, COUNT(DISTINCT profile_id) AS profiles,
        COALESCE(SUM(status = 'completed'), 0) AS completed, COALESCE(SUM(status = 'failed'), 0) AS failed,
        COALESCE(SUM(status = 'cancelled'), 0) AS interrupted,
        COALESCE(SUM(guardrail_output IN ('refused', 'withdrawn')), 0) AS refused,
        COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens, COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
        COALESCE(SUM(cache_hit_tokens), 0) AS cache_hit_tokens,
        {_completed('ttft_ms', 0.5)} AS ttft_p50, {_completed('ttft_ms', 0.95)} AS ttft_p95,
        {_completed('total_ms', 0.5)} AS total_p50, {_completed('total_ms', 0.95)} AS total_p95
        FROM turns WHERE {where}""",
        params,
    ).fetchone()
    reasons = {
        r["fallback_reason"] or "unknown": r["n"]
        for r in conn.execute(
            f"SELECT fallback_reason, COUNT(*) AS n FROM turns WHERE {where} AND mode = 'hybrid_fallback' GROUP BY 1",
            params,
        )
    }
    refused_requests = 0
    if not profile_id and not mode:
        refused_requests = conn.execute(
            "SELECT COUNT(*) FROM events WHERE event = 'turn.refused' AND ts_ms >= ? AND ts_ms < ?", (start, end)
        ).fetchone()[0]
    cost = cost_totals(an, conn, where, params)
    turns = row["turns"]
    return {
        "window": {"from_ms": start, "to_ms": end},
        "turns": turns,
        "sessions": row["sessions"],
        "profiles": row["profiles"],
        "completed": row["completed"],
        "failed": row["failed"],
        "interrupted": row["interrupted"],
        "refused": row["refused"],
        "refused_requests": refused_requests,
        "fallbacks": {"total": sum(reasons.values()), "by_reason": reasons},
        "error_rate": None if not turns else round(row["failed"] / turns, 4),
        "tokens": {
            "prompt": row["prompt_tokens"], "completion": row["completion_tokens"],
            "cache_hit": row["cache_hit_tokens"],
        },
        "latency_ms": {
            "ttft_p50": _round(row["ttft_p50"]), "ttft_p95": _round(row["ttft_p95"]),
            "total_p50": _round(row["total_p50"]), "total_p95": _round(row["total_p95"]),
        },
        "cost": cost,
    }


def _priced_groups(
    conn: sqlite3.Connection, where: str, params: list[Any], select: str = "", group: str = ""
) -> list[sqlite3.Row]:
    """Turns collapsed to one row per (model, who answered, UTC day, cache or not) [and `group`],
    with the token sums of the turns that reported both counts. Prices change by day, so a day is
    the finest grain that matters, and 20k turns become a few dozen rows to price."""
    return conn.execute(
        f"""SELECT model, answered_by, (started_ms / {DAY_MS}) * {DAY_MS} AS day, COUNT(*) AS n,
        SUM(prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL) AS known,
        SUM(CASE WHEN prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL THEN prompt_tokens END) AS p,
        SUM(CASE WHEN prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL THEN completion_tokens END) AS c,
        SUM(CASE WHEN prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL THEN COALESCE(cache_hit_tokens, 0) END) AS ch
        {select}
        FROM turns WHERE {where} AND answered_by IN ('online', 'local')
        GROUP BY model, answered_by, day, COALESCE(cache_hit_tokens, 0) > 0 {group}""",
        params,
    ).fetchall()


def _group_cost(an: Analytics, row: sqlite3.Row) -> tuple[str, float | None]:
    """('billed' | 'shadow', cost or None) for a `_priced_groups` row."""
    kind = "billed" if row["answered_by"] == "online" else "shadow"
    if not row["known"]:
        return kind, None
    model = row["model"] if kind == "billed" else an.shadow_model
    return kind, an.pricing.cost(model, row["day"], row["p"], row["c"], row["ch"])


def cost_totals(an: Analytics, conn: sqlite3.Connection, where: str, params: list[Any]) -> dict[str, Any]:
    """Sums of the priced turns. A sum is None when no turn of its kind could be priced; turns
    without a price are counted in `unpriced_turns` instead of adding 0."""
    sums = {"billed": 0.0, "shadow": 0.0}
    priced = {"billed": 0, "shadow": 0}
    unpriced = 0
    for row in _priced_groups(conn, where, params):
        kind, cost = _group_cost(an, row)
        if cost is None:
            unpriced += row["n"]
        else:
            sums[kind] += cost
            priced[kind] += row["known"]
            unpriced += row["n"] - row["known"]
    return {
        "billed_usd": round(sums["billed"], 6) if priced["billed"] else None,
        "shadow_usd": round(sums["shadow"], 6) if priced["shadow"] else None,
        "shadow_note": "estimated, not billed",
        "unpriced_turns": unpriced,
    }


# --- timeseries ------------------------------------------------------------------------------


def timeseries(
    an: Analytics, conn: sqlite3.Connection, metric_id: str, bucket: str, group_by: str | None,
    start: int | None, end: int | None, fill: str, profile_id: str | None, mode: str | None,
) -> dict[str, Any]:
    metric = BY_ID[metric_id]
    size = BUCKET_MS[bucket]
    end_ms = int(time.time() * 1000) + 1 if end is None else end
    start_ms = end_ms - DEFAULT_SPAN[bucket] if start is None else start
    if start_ms > end_ms:
        raise invalid("INVALID_RANGE", "`from` must not be after `to`.")
    first, last = start_ms // size * size, (end_ms - 1) // size * size
    if (last - first) // size + 1 > MAX_POINTS:
        raise invalid("RANGE_TOO_LARGE", f"That range has more than {MAX_POINTS} {bucket} buckets: narrow it or use a larger bucket.")
    where, params = _where(start_ms, end_ms, profile_id, mode)
    group_col = GROUPS[group_by] if group_by else None
    group_sql = f", {group_col} AS grp" if group_col else ", NULL AS grp"
    cells: dict[tuple[int, str | None], tuple[Any, int]] = {}
    if metric.expr:
        rows = conn.execute(
            f"SELECT (started_ms / {size}) * {size} AS t, COUNT(*) AS n, {metric.expr} AS v{group_sql} "
            f"FROM turns WHERE {where} GROUP BY t, grp",
            params,
        )
        for row in rows:
            cells[(row["t"], row["grp"])] = (_round(row["v"], 4), row["n"])
    else:
        shadow = metric.id == "cost_shadow_usd"
        wanted = "shadow" if shadow else "billed"
        for row in _priced_groups(
            conn, where, params,
            select=f", (started_ms / {size}) * {size} AS t{group_sql}",
            group=", t, grp",
        ):
            kind, cost = _group_cost(an, row)
            if kind != wanted:
                continue
            key = (row["t"], row["grp"])
            total, n = cells.get(key, (None, 0))
            cells[key] = ((total or 0.0) + cost if cost is not None else total, n + row["n"])
        cells = {key: (None if v is None else round(v, 6), n) for key, (v, n) in cells.items()}
    groups = sorted({g for (_, g) in cells}, key=lambda g: (g is None, str(g))) or [None]
    points = []
    empty = 0 if fill == "zero" else None
    for group in groups:
        for t in range(first, last + 1, size):
            value, count = cells.get((t, group), (empty, 0))
            if count == 0:
                value = empty
            points.append({"t_ms": t, "value": value, "count": count, "group": group})
    return {
        "metric": metric.id, "unit": metric.unit, "bucket": bucket, "group_by": group_by,
        "from_ms": start_ms, "to_ms": end_ms, "fill": fill, "points": points,
    }


# --- turns -----------------------------------------------------------------------------------


def encode_cursor(started_ms: int, turn_id: str) -> str:
    return base64.urlsafe_b64encode(json.dumps([started_ms, turn_id]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[int, str]:
    try:
        started_ms, turn_id = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return int(started_ms), str(turn_id)
    except (ValueError, TypeError):
        raise invalid("INVALID_CURSOR", "The cursor is not one this API returned.") from None


def list_turns(
    an: Analytics, conn: sqlite3.Connection, *, start: int, end: int, filters: dict[str, str | None],
    cursor: str | None, limit: int, ascending: bool = False,
) -> dict[str, Any]:
    extra = [(f"{column} = ?", value) for column, value in filters.items() if value]
    where, params = _where(start, end, extra=extra)
    if cursor:
        at, turn_id = decode_cursor(cursor)
        op = ">" if ascending else "<"
        where += f" AND (started_ms, turn_id) {op} (?, ?)"
        params += [at, turn_id]
    order = "ASC" if ascending else "DESC"
    rows = conn.execute(
        f"SELECT * FROM turns WHERE {where} ORDER BY started_ms {order}, turn_id {order} LIMIT ?",
        [*params, limit + 1],
    ).fetchall()
    page = rows[:limit]
    items = [with_cost(an, _dict(r)) for r in page]
    more = len(rows) > limit
    return {"items": items, "next_cursor": encode_cursor(page[-1]["started_ms"], page[-1]["turn_id"]) if more else None}


def with_cost(an: Analytics, row: dict[str, Any] | None) -> dict[str, Any]:
    assert row is not None
    return {**row, "cost": turn_cost(an.pricing, an.shadow_model, row)}


def turn_detail(an: Analytics, conn: sqlite3.Connection, turn_id: str) -> dict[str, Any] | None:
    row = _dict(conn.execute("SELECT * FROM turns WHERE turn_id = ?", (turn_id,)).fetchone())
    if row is None:
        return None
    hits = [_dict(r) for r in conn.execute(
        "SELECT rank, chunk_id, book_id, distance, sent_in_prompt FROM retrieval_hits WHERE turn_id = ? ORDER BY rank", (turn_id,))]
    for hit in hits:
        assert hit is not None
        hit["sent_in_prompt"] = bool(hit["sent_in_prompt"])
    memory_ids = [r[0] for r in conn.execute(
        "SELECT memory_id FROM turn_memory_used WHERE turn_id = ? ORDER BY memory_id", (turn_id,))]
    return {
        **with_cost(an, row), "retrieval_hits": hits, "memory_ids": memory_ids,
        "events": events_for(conn, "turn_id = ?", turn_id),
    }


def events_for(conn: sqlite3.Connection, clause: str, *params: Any) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute(
        f"SELECT event_id, ts_ms, level, event, profile_id, session_id, turn_id, request_id, payload "
        f"FROM events WHERE {clause} ORDER BY ts_ms, event_id LIMIT 500", params):
        item = _dict(r)
        assert item is not None
        item["payload"] = json.loads(item["payload"]) if item["payload"] else {}
        out.append(item)
    return out


# --- sessions --------------------------------------------------------------------------------


def _mix(conn: sqlite3.Connection, where: str, params: list[Any]) -> dict[str, dict[str, int]]:
    interaction = {r[0]: r[1] for r in conn.execute(
        f"SELECT interaction, COUNT(*) FROM turns WHERE {where} AND interaction IS NOT NULL GROUP BY 1", params)}
    reasons = {r[0]: r[1] for r in conn.execute(
        f"SELECT fallback_reason, COUNT(*) FROM turns WHERE {where} AND mode = 'hybrid_fallback' GROUP BY 1", params)}
    errors = {r[0]: r[1] for r in conn.execute(
        f"SELECT error_code, COUNT(*) FROM turns WHERE {where} AND status = 'failed' GROUP BY 1", params)}
    models = {r[0]: r[1] for r in conn.execute(
        f"SELECT model, COUNT(*) FROM turns WHERE {where} AND model != 'none' GROUP BY 1", params)}
    return {"interaction_mix": interaction, "fallback_reasons": reasons, "failure_codes": errors, "models_used": models}


def _summary(an: Analytics, conn: sqlite3.Connection, row: dict[str, Any], where: str, params: list[Any]) -> dict[str, Any]:
    known = row.pop("interaction_known", 0) or 0
    follow = row.pop("follow_ups", 0) or 0
    row["follow_up_rate"] = None if not known else round(follow / known, 4)
    for key in list(row):
        row[key] = _round(row[key], 2)
    row["cost"] = cost_totals(an, conn, where, params)
    return {**row, **_mix(conn, where, params)}


def list_sessions(
    an: Analytics, conn: sqlite3.Connection, *, profile_id: str | None, start: int, end: int,
    cursor: str | None, limit: int,
) -> dict[str, Any]:
    clauses, params = ["created_ms >= ?", "created_ms < ?"], [start, end]
    if profile_id:
        clauses.append("profile_id = ?")
        params.append(profile_id)
    if cursor:
        at, sid = decode_cursor(cursor)
        clauses.append("(created_ms, session_id) < (?, ?)")
        params += [at, sid]
    rows = conn.execute(
        f"SELECT * FROM v_session_summary WHERE {' AND '.join(clauses)} ORDER BY created_ms DESC, session_id DESC LIMIT ?",
        [*params, limit + 1]).fetchall()
    page = rows[:limit]
    items = []
    for r in page:
        row = _dict(r)
        assert row is not None
        items.append(_summary(an, conn, row, "session_id = ?", [row["session_id"]]))
    more = len(rows) > limit
    return {"items": items, "next_cursor": encode_cursor(page[-1]["created_ms"], page[-1]["session_id"]) if more else None}


def session_detail(an: Analytics, conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    row = _dict(conn.execute("SELECT * FROM v_session_summary WHERE session_id = ?", (session_id,)).fetchone())
    if row is None:
        return None
    summary = _summary(an, conn, row, "session_id = ?", [session_id])
    timeline = [
        with_cost(an, _dict(r)) for r in conn.execute(
            "SELECT turn_id, seq, started_ms, status, mode, answered_by, model, interaction, ttft_ms, total_ms, "
            "prompt_tokens, completion_tokens, cache_hit_tokens, passages_sent, history_messages, memories_injected, "
            "fallback_reason, error_code FROM turns WHERE session_id = ? ORDER BY seq, started_ms", (session_id,))
    ]
    return {**summary, "timeline": timeline, "events": events_for(conn, "session_id = ?", session_id)}


# --- profiles --------------------------------------------------------------------------------


def _profile_summary(an: Analytics, conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    where, params = "profile_id = ?", [row["profile_id"]]
    for key in list(row):
        row[key] = _round(row[key], 2)
    row["cost"] = cost_totals(an, conn, where, params)
    return row


def list_profiles(
    an: Analytics, conn: sqlite3.Connection, *, cursor: str | None, limit: int
) -> dict[str, Any]:
    params: list[Any] = []
    clause = ""
    if cursor:
        at, pid = decode_cursor(cursor)
        clause, params = "WHERE (last_started_ms, profile_id) < (?, ?)", [at, pid]
    rows = conn.execute(
        f"SELECT * FROM v_profile_summary {clause} ORDER BY last_started_ms DESC, profile_id DESC LIMIT ?",
        [*params, limit + 1]).fetchall()
    page = rows[:limit]
    items = []
    for r in page:
        row = _dict(r)
        assert row is not None
        items.append(_profile_summary(an, conn, row))
    more = len(rows) > limit
    return {"items": items, "next_cursor": encode_cursor(page[-1]["last_started_ms"], page[-1]["profile_id"]) if more else None}


def profile_detail(an: Analytics, conn: sqlite3.Connection, profile_id: str, tz_offset_minutes: int) -> dict[str, Any] | None:
    row = _dict(conn.execute("SELECT * FROM v_profile_summary WHERE profile_id = ?", (profile_id,)).fetchone())
    if row is None:
        return None
    summary = _profile_summary(an, conn, row)
    where, params = "profile_id = ?", [profile_id]
    shift = tz_offset_minutes * 60_000
    by_hour = {r[0]: r[1] for r in conn.execute(
        f"SELECT CAST(strftime('%H', (started_ms + ?) / 1000, 'unixepoch') AS INTEGER) AS h, COUNT(*) FROM turns WHERE {where} GROUP BY h", [shift, *params])}
    by_weekday = {r[0]: r[1] for r in conn.execute(
        f"SELECT CAST(strftime('%w', (started_ms + ?) / 1000, 'unixepoch') AS INTEGER) AS d, COUNT(*) FROM turns WHERE {where} GROUP BY d", [shift, *params])}
    per_day = [
        {"day": r["day"], "turns": r["turns"], "sessions": r["sessions"], "ttft_p50_ms": _round(r["ttft_p50"]),
         "total_p50_ms": _round(r["total_p50"]), "total_p95_ms": _round(r["total_p95"]),
         "prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"]}
        for r in conn.execute(
            f"""SELECT strftime('%Y-%m-%d', (started_ms + ?) / 1000, 'unixepoch') AS day, COUNT(*) AS turns,
            COUNT(DISTINCT session_id) AS sessions, {_completed('ttft_ms', 0.5)} AS ttft_p50,
            {_completed('total_ms', 0.5)} AS total_p50, {_completed('total_ms', 0.95)} AS total_p95,
            SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens
            FROM turns WHERE {where} GROUP BY day ORDER BY day""", [shift, *params])
    ]
    memory_growth, running = [], 0
    for r in conn.execute(
        """SELECT strftime('%Y-%m-%d', (e.ts_ms + ?) / 1000, 'unixepoch') AS day,
        COALESCE(SUM(json_extract(e.payload, '$.accepted')), 0) AS accepted
        FROM events e JOIN turns t ON t.turn_id = e.turn_id
        WHERE e.event = 'memory.job_finished' AND t.profile_id = ? GROUP BY day ORDER BY day""", [shift, profile_id]):
        running += r["accepted"]
        memory_growth.append({"day": r["day"], "accepted": r["accepted"], "cumulative": running})
    sessions = conn.execute(
        "SELECT session_id FROM v_session_summary WHERE profile_id = ? ORDER BY created_ms DESC LIMIT 200", (profile_id,)).fetchall()
    session_rows = []
    for s in sessions:
        srow = _dict(conn.execute("SELECT * FROM v_session_summary WHERE session_id = ?", (s[0],)).fetchone())
        assert srow is not None
        session_rows.append(_summary(an, conn, srow, "session_id = ?", [s[0]]))
    return {
        **summary, **_mix(conn, where, params),
        "tz_offset_minutes": tz_offset_minutes,
        "usage_by_hour": {str(h): by_hour.get(h, 0) for h in range(24)},
        "usage_by_weekday": {str(d): by_weekday.get(d, 0) for d in range(7)},  # 0 = Sunday
        "daily": per_day, "memory_growth": memory_growth, "sessions_detail": session_rows,
    }


def column_names() -> tuple[str, ...]:
    return columns.NAMES
