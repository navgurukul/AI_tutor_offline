"""GET /api/v2/telemetry/*: read what the app recorded about itself. Local only.

Every route is loopback-only. A route that can return a student's own words (`include_trace=true`,
`/export?scope=full`) also needs the header `X-Admin-Token`; see docs/telemetry/API_GUIDE.md.
"""

import asyncio
import hmac
import os
import re
import time
from enum import Enum
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, create_model

from ai_tutor.api.telemetry.run import is_packaged
from ai_tutor.common.errors import TutorError
from ai_tutor.telemetry import columns, export, queries
from ai_tutor.telemetry.constants import ANSWERED_BY, FALLBACK_REASONS, MODES, STATUSES

LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
Millis = "UTC epoch milliseconds"


def loopback_only(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in LOOPBACK:
        raise TutorError("LOOPBACK_ONLY", "The telemetry API answers this computer only.", status=403, title="Not allowed")


router = APIRouter(
    prefix="/api/v2/telemetry",
    tags=["telemetry"],
    dependencies=[Depends(loopback_only)],
)


def analytics(request: Request) -> queries.Analytics:
    telemetry = getattr(request.app.state, "telemetry", None)
    if telemetry is None:
        raise TutorError("TELEMETRY_DISABLED", "Telemetry is switched off in this profile.", status=404, title="Telemetry is off")
    return telemetry.analytics()


Analyt = Annotated[queries.Analytics, Depends(analytics)]


def require_admin(request: Request, token: str | None) -> None:
    """Text is returned only to a caller that shows AITUTOR_ADMIN_TOKEN. Unset: fine in
    development, refused in a packaged build. The token is compared in constant time and never logged."""
    expected = os.environ.get("AITUTOR_ADMIN_TOKEN", "")
    if not expected:
        if is_packaged():
            raise TutorError("ADMIN_TOKEN_REQUIRED", "This needs an admin token, and none is set on this install.", status=403, title="Not allowed")
        return
    if not token or not hmac.compare_digest(token.encode(), expected.encode()):
        raise TutorError("ADMIN_TOKEN_REQUIRED", "This needs the header X-Admin-Token with the admin token.", status=403, title="Not allowed")


# --- enums (invalid values answer 422 listing the valid ones) -------------------------------

MetricId = Enum("MetricId", {m: m for m in queries.METRIC_IDS}, type=str)  # type: ignore[misc]
Bucket = Enum("Bucket", {b: b for b in queries.BUCKET_MS}, type=str)  # type: ignore[misc]
GroupBy = Enum("GroupBy", {g: g for g in queries.GROUPS}, type=str)  # type: ignore[misc]
Fill = Enum("Fill", {"zero": "zero", "null": "null"}, type=str)  # type: ignore[misc]
ModeEnum = Enum("ModeEnum", {m: m for m in MODES}, type=str)  # type: ignore[misc]
StatusEnum = Enum("StatusEnum", {m: m for m in STATUSES}, type=str)  # type: ignore[misc]
AnsweredEnum = Enum("AnsweredEnum", {m: m for m in ANSWERED_BY}, type=str)  # type: ignore[misc]
Scope = Enum("Scope", {"redacted": "redacted", "full": "full"}, type=str)  # type: ignore[misc]
InteractionEnum = Enum("InteractionEnum", {m: m for m in ("learning", "learning_practice", "follow_up", "practice_answer", "greeting", "revision")}, type=str)  # type: ignore[misc]

FromMs = Annotated[int | None, Query(alias="from", ge=0, description=f"Start of the window, inclusive. {Millis}. Default: the beginning of time (or a bucket-sized span for /timeseries).")]
ToMs = Annotated[int | None, Query(alias="to", ge=0, description=f"End of the window, exclusive. {Millis}. Default: now.")]
ProfileId = Annotated[str | None, Query(pattern=SAFE_ID.pattern, description="Only this student profile (its id, never its name).")]
Limit = Annotated[int, Query(ge=1, le=200, description="Page size, 1 to 200.")]
Cursor = Annotated[str | None, Query(max_length=300, description="`next_cursor` from the previous page; omit for the first page.")]
AdminToken = Annotated[str | None, Header(alias="X-Admin-Token", description="The admin token (AITUTOR_ADMIN_TOKEN). Needed only to receive student text.")]


# --- response models -------------------------------------------------------------------------

_PYTYPES = {int: int | None, float: float | None, str: str | None, bool: bool | None}
TurnRow = create_model(  # type: ignore[call-overload]
    "TurnRow",
    **{c.name: (_PYTYPES[c.type], Field(None, description=f"{c.description} Filled: {c.rule}.")) for c in columns.COLUMNS},
    cost=(dict[str, Any], Field(description="Computed cost: billed_usd (online turns), shadow_usd (local turns, estimated, not billed). null when no price is configured.")),
)


class MetricInfo(BaseModel):
    id: str = Field(description="Use this as `metric` in /timeseries.")
    label: str
    unit: str
    aggregation: str = Field(description="How a bucket's turns become one number: count, sum, avg, ratio, p50, p95, count_distinct.")
    description: str
    group_by: list[str] = Field(description="Values accepted for `group_by` with this metric.")


class Page(BaseModel):
    next_cursor: str | None = Field(description="Pass as `cursor` to get the next page; null on the last page.")


class TurnPage(Page):
    items: list[TurnRow]  # type: ignore[valid-type]


class TurnDetail(BaseModel):
    model_config = ConfigDict(extra="allow")
    retrieval_hits: list[dict[str, Any]] = Field(description="Passages the search returned: rank, chunk_id, book_id, distance, sent_in_prompt.")
    memory_ids: list[str] = Field(description="Ids of the learned memories that were in the prompt.")
    events: list[dict[str, Any]] = Field(description="Registry events recorded for this turn, oldest first.")
    trace_status: dict[str, Any] | None = Field(None, description="Whether the exact text was kept: {captured, skip_reason}. Never text.")
    trace: dict[str, Any] | None = Field(None, description="Only with include_trace=true and a valid admin token: the exact query, answer, prompt messages, passages and memories.")


class Summary(BaseModel):
    model_config = ConfigDict(extra="allow")


class SummaryPage(Page):
    items: list[dict[str, Any]]


def _example(**kwargs: Any) -> dict[int | str, dict[str, Any]]:
    return {200: {"description": "OK", "content": {"application/json": {"example": kwargs}}}}


FALLBACK_DOC = ", ".join(FALLBACK_REASONS)
ADMIN_NOTE = " Loopback only."

TURN_EXAMPLE = {
    "turn_id": "5d1c0b2f1e4a4e0c9a77b1d1f0aa0001", "session_id": "9a1e4c2b5d1c0b2f1e4a4e0c9a77b1d1",
    "profile_id": "01a1304d4b95740e91424ac7f7dbbd39", "device_id": "8f2c1f4e-0a63-4c1e-9d63-2a5b7e1d9c10", "seq": 2,
    "started_ms": 1766550000000, "mode": "hybrid_fallback", "answered_by": "local", "online_attempted": True,
    "online_error_code": "LLM_UNAVAILABLE", "fallback_reason": "network", "model": "ollama:qwen3.5:2b-q4_K_M",
    "model_chain": "openai_compat:deepseek-flash,ollama:qwen3.5:2b-q4_K_M", "status": "completed", "error_code": None,
    "failed_stage": None, "interaction": "learning", "template_set": "poc-v1", "question_chars": 41, "answer_chars": 312,
    "history_messages": 2, "history_chars": 380, "history_truncated": False, "passages_found": 4, "passages_sent": 2,
    "context_chars": 910, "retrieval_ms": 38, "top1_distance": 0.11, "memories_injected": 0, "memory_chars": 0,
    "prompt_build_ms": 3, "prompt_tokens": 842, "completion_tokens": 96, "cache_hit_tokens": None, "ttft_ms": 1840,
    "prefill_ms": 1210, "generation_ms": 5320, "load_ms": 0, "total_ms": 7210, "tokens_per_sec": 18.0,
    "guardrail_input": None, "guardrail_output": None,
    "cost": {"billed_usd": None, "shadow_usd": None, "shadow_note": None},
}


@router.get(
    "/metrics", response_model=list[MetricInfo], operation_id="telemetryMetrics",
    summary="List the metrics /timeseries can draw",
    description="The catalog of valid `metric` ids, each with its label, unit, how it is aggregated, what it means and "
    "which `group_by` values it accepts. Read this once to build a chart picker." + ADMIN_NOTE,
    responses=_example(),
)
async def metrics() -> list[MetricInfo]:
    return [
        MetricInfo(id=m.id, label=m.label, unit=m.unit, aggregation=m.aggregation, description=m.description, group_by=list(queries.GROUPS))
        for m in queries.METRICS
    ]


@router.get(
    "/overview", operation_id="telemetryOverview",
    summary="Headline numbers for a time window",
    description="Counts, fallbacks by reason, error rate, tokens, latency percentiles and cost for turns started in the window. "
    "Counts: `turns` = rows in the window; `sessions` and `profiles` = distinct ids among them; `completed`, `failed`, `interrupted` "
    "(status cancelled: stopped by the student or never opened) split the turns; `refused` = completed turns whose answer a guardrail "
    "refused or withdrew; `refused_requests` = questions rejected before a turn existed (only when no profile/mode filter is given); "
    f"`fallbacks` = hybrid_fallback turns split by reason ({FALLBACK_DOC}); `error_rate` = failed / turns. Latency percentiles are over "
    "completed turns. Cost: billed for online answers, shadow (estimated, not billed) for local ones; null without a price." + ADMIN_NOTE,
    responses=_example(
        window={"from_ms": 0, "to_ms": 1766553600000}, turns=120, sessions=14, profiles=3, completed=112, failed=3, interrupted=5,
        refused=1, refused_requests=2, fallbacks={"total": 9, "by_reason": {"network": 6, "paused": 3}}, error_rate=0.025,
        tokens={"prompt": 90311, "completion": 11872, "cache_hit": 40100}, latency_ms={"ttft_p50": 1490.0, "ttft_p95": 4020.0, "total_p50": 5100.0, "total_p95": 12100.0},
        cost={"billed_usd": None, "shadow_usd": None, "shadow_note": "estimated, not billed", "unpriced_turns": 120},
    ),
)
async def get_overview(an: Analyt, from_ms: FromMs = None, to_ms: ToMs = None, profile_id: ProfileId = None,
                       mode: Annotated[ModeEnum | None, Query(description="Only turns with this mode.")] = None) -> dict[str, Any]:
    start, end = an.window(from_ms, to_ms)
    with an.reader() as conn:
        return queries.overview(an, conn, start, end, profile_id, mode.value if mode else None)


@router.get(
    "/timeseries", operation_id="telemetryTimeseries",
    summary="One metric over time",
    description="Buckets (UTC) of one metric from /metrics. Each point is `{t_ms, value, count, group}`: `t_ms` is the bucket start, `count` the "
    "turns in it. An empty bucket has value 0 with `fill=zero` or null with `fill=null` (default). A range with more than 5000 buckets answers 422. "
    "Defaults: the last 2 hours of minutes, 2 days of hours, or 30 days of days." + ADMIN_NOTE,
    responses=_example(metric="turns", unit="turns", bucket="hour", group_by="mode", from_ms=1766380800000, to_ms=1766553600000, fill="null",
                       points=[{"t_ms": 1766545200000, "value": 7, "count": 7, "group": "online"}]),
)
async def get_timeseries(
    an: Analyt,
    metric: Annotated[MetricId, Query(description="A metric id from /metrics.")],
    bucket: Annotated[Bucket, Query(description="Bucket size.")] = Bucket("hour"),
    group_by: Annotated[GroupBy | None, Query(description="Split every bucket by mode, model or profile.")] = None,
    from_ms: FromMs = None, to_ms: ToMs = None,
    fill: Annotated[Fill, Query(description="What an empty bucket holds.")] = Fill("null"),
    profile_id: ProfileId = None,
    mode: Annotated[ModeEnum | None, Query(description="Only turns with this mode.")] = None,
) -> dict[str, Any]:
    with an.reader() as conn:
        return queries.timeseries(an, conn, metric.value, bucket.value, group_by.value if group_by else None, from_ms, to_ms, fill.value, profile_id, mode.value if mode else None)


@router.get(
    "/turns", response_model=TurnPage, operation_id="telemetryTurns",
    summary="List turns, newest first",
    description="Every recorded turn (one row each, no student text), filterable, with cursor pagination. A turn's `cost` is billed for an online answer, "
    "shadow (estimated, not billed) for a local one." + ADMIN_NOTE,
    responses=_example(items=[TURN_EXAMPLE], next_cursor=None),
)
async def get_turns(
    an: Analyt, from_ms: FromMs = None, to_ms: ToMs = None, limit: Limit = 50, cursor: Cursor = None,
    status: Annotated[StatusEnum | None, Query(description="Only turns with this status.")] = None,
    mode: Annotated[ModeEnum | None, Query(description="Only turns with this mode.")] = None,
    answered_by: Annotated[AnsweredEnum | None, Query(description="Only turns answered by online, local or none.")] = None,
    model: Annotated[str | None, Query(max_length=120, description="Only turns answered by this model id, as stored (e.g. `ollama:qwen3.5:2b-q4_K_M`).")] = None,
    error_code: Annotated[str | None, Query(max_length=60, description="Only turns with this error code.")] = None,
    interaction: Annotated[InteractionEnum | None, Query(description="Only turns with this interaction.")] = None,
    session_id: Annotated[str | None, Query(pattern=SAFE_ID.pattern, description="Only this session.")] = None,
    profile_id: ProfileId = None,
    order: Annotated[str, Query(pattern="^(newest|oldest)$", description="`newest` (default) or `oldest` first.")] = "newest",
) -> dict[str, Any]:
    start, end = an.window(from_ms, to_ms)
    filters = {
        "status": status.value if status else None, "mode": mode.value if mode else None,
        "answered_by": answered_by.value if answered_by else None, "model": model, "error_code": error_code,
        "interaction": interaction.value if interaction else None, "session_id": session_id, "profile_id": profile_id,
    }
    with an.reader() as conn:
        return queries.list_turns(an, conn, start=start, end=end, filters=filters, cursor=cursor, limit=limit, ascending=order == "oldest")


@router.get(
    "/turns/{turn_id}", response_model=TurnDetail, operation_id="telemetryTurn",
    summary="One turn in full",
    description="The turn's metrics, its retrieval hits, the ids of the memories used, its event timeline and its cost. With `include_trace=true` "
    "and a valid `X-Admin-Token` it also returns the exact text (`trace`): the student's query, the answer, the prompt messages, the passages "
    "and memories. Without the token that is refused with 403 and no text." + ADMIN_NOTE,
    responses=_example(**TURN_EXAMPLE, retrieval_hits=[{"rank": 1, "chunk_id": "c-101", "book_id": "ncert-9-sci", "distance": 0.11, "sent_in_prompt": True}],
                       memory_ids=[], events=[], trace_status={"captured": True, "skip_reason": None}, trace=None),
)
async def get_turn(
    an: Analyt, request: Request, turn_id: Annotated[str, Path(description="The turn's id, from /turns.")],
    include_trace: Annotated[bool, Query(description="Add the exact text. Needs the admin token.")] = False,
    x_admin_token: AdminToken = None,
) -> dict[str, Any]:
    _check_id(turn_id)
    if include_trace:
        require_admin(request, x_admin_token)
    with an.reader() as conn:
        detail = queries.turn_detail(an, conn, turn_id)
    if detail is None:
        raise TutorError("TURN_NOT_FOUND", "No turn with that id was recorded.", status=404, title="Not found")
    detail["trace_status"], detail["trace"] = export.read_trace(an.trace_path(), turn_id, include_trace)
    return detail


@router.get(
    "/sessions", response_model=SummaryPage, operation_id="telemetrySessions",
    summary="List chats with their analytics",
    description="One summary per chat (session), newest first: turns, duration (last turn's end minus first turn's start), interaction mix, "
    "follow-up rate (follow_up turns / turns with an interaction), tokens, p50/p95 time to first word and total time (completed turns), "
    "retrieval and history averages, memories injected and extracted, fallbacks and failures by reason, models used and cost." + ADMIN_NOTE,
    responses=_example(items=[{"session_id": "9a1e4c2b5d1c0b2f1e4a4e0c9a77b1d1", "profile_id": "01a1304d4b95740e91424ac7f7dbbd39", "turns": 4, "duration_ms": 61000, "completed": 4, "failed": 0, "follow_up_rate": 0.25}], next_cursor=None),
)
async def get_sessions(an: Analyt, profile_id: ProfileId = None, from_ms: FromMs = None, to_ms: ToMs = None, limit: Limit = 50, cursor: Cursor = None) -> dict[str, Any]:
    start, end = an.window(from_ms, to_ms)
    with an.reader() as conn:
        return queries.list_sessions(an, conn, profile_id=profile_id, start=start, end=end, cursor=cursor, limit=limit)


@router.get(
    "/sessions/{session_id}", response_model=Summary, operation_id="telemetrySession",
    summary="One chat, turn by turn",
    description="The chat's summary (as in /sessions) plus `timeline`, one entry per turn in order with its path, latency, tokens and cost, and the chat's events." + ADMIN_NOTE,
    responses=_example(session_id="9a1e4c2b5d1c0b2f1e4a4e0c9a77b1d1", turns=1, timeline=[TURN_EXAMPLE], events=[]),
)
async def get_session(an: Analyt, session_id: Annotated[str, Path(description="The chat's id, from /sessions.")]) -> dict[str, Any]:
    _check_id(session_id)
    with an.reader() as conn:
        found = queries.session_detail(an, conn, session_id)
    if found is None:
        raise TutorError("SESSION_NOT_FOUND", "No session with that id was recorded.", status=404, title="Not found")
    return found


@router.get(
    "/profiles", response_model=SummaryPage, operation_id="telemetryProfiles",
    summary="List student profiles with their analytics",
    description="One summary per student profile (by id; names are never recorded here): sessions, turns, active days, tokens, latency percentiles, "
    "fallbacks, failures, memories and cost. Most recently active first." + ADMIN_NOTE,
    responses=_example(items=[{"profile_id": "01a1304d4b95740e91424ac7f7dbbd39", "sessions": 5, "turns": 31, "active_days": 3}], next_cursor=None),
)
async def get_profiles(an: Analyt, limit: Limit = 50, cursor: Cursor = None) -> dict[str, Any]:
    with an.reader() as conn:
        return queries.list_profiles(an, conn, cursor=cursor, limit=limit)


@router.get(
    "/profiles/{profile_id}", response_model=Summary, operation_id="telemetryProfile",
    summary="One student profile in depth",
    description="The profile's summary plus a row per session (`sessions_detail`), interaction mix, fallback and failure patterns, a per-day trend of "
    "latency and tokens (`daily`), memory growth, and usage by hour of day and weekday. Hours and days use UTC unless `tz_offset_minutes` shifts them." + ADMIN_NOTE,
    responses=_example(profile_id="01a1304d4b95740e91424ac7f7dbbd39", sessions=5, turns=31, usage_by_hour={"9": 4}, daily=[], memory_growth=[], sessions_detail=[]),
)
async def get_profile(
    an: Analyt, profile_id: Annotated[str, Path(description="The student profile's id, from /profiles.")],
    tz_offset_minutes: Annotated[int, Query(ge=-840, le=840, description="Minutes east of UTC, for hour-of-day, weekday and day buckets. IST is 330.")] = 0,
) -> dict[str, Any]:
    _check_id(profile_id)
    with an.reader() as conn:
        found = queries.profile_detail(an, conn, profile_id, tz_offset_minutes)
    if found is None:
        raise TutorError("PROFILE_NOT_FOUND", "No profile with that id has recorded turns.", status=404, title="Not found")
    return found


@router.get(
    "/health", operation_id="telemetryHealth",
    summary="Is telemetry itself healthy?",
    description="Database sizes against their budgets, the writer queue's depth and drop counts, when the janitor last ran and what it purged, free "
    "disk and whether trace capture is paused, and the trace capture mode. `status` is `degraded` when a database is not writable or events were dropped." + ADMIN_NOTE,
    responses=_example(status="ok", enabled=True, trace_capture="all",
                       databases={"telemetry": {"state": "ok", "size_bytes": 53248, "budget_bytes": 209715200}, "trace": {"state": "ok", "size_bytes": 20480, "budget_bytes": 524288000}},
                       queue={"depth": 0, "capacity": 2000, "dropped": {"debug": 0, "info": 0, "other": 0}, "written": {"turn": 12, "session": 3, "event": 20, "trace": 12}, "write_errors": 0},
                       retention={"last_run": None, "interval_s": 3600}, disk={"free_mb": 51200, "threshold_mb": 200, "trace_paused": False}),
)
async def get_health(request: Request) -> dict[str, Any]:
    telemetry = getattr(request.app.state, "telemetry", None)
    if telemetry is None:
        raise TutorError("TELEMETRY_DISABLED", "Telemetry is switched off in this profile.", status=404, title="Telemetry is off")
    return export.health(telemetry)


@router.get(
    "/export", operation_id="telemetryExport",
    summary="Download everything as a zip",
    description="A zip streamed from a consistent snapshot (SQLite backup, then verified with integrity_check): every table of each database as CSV, "
    "the databases themselves, and `manifest.json` (device id, app version, schema versions, scope, per-table row counts and the SHA-256 of every file). "
    "`scope=redacted` holds telemetry.db only and no student text anywhere. `scope=full` adds trace.db, tutor.db and the log files, and needs the "
    "admin token. Secrets and tokens are never included." + ADMIN_NOTE,
    response_class=StreamingResponse,
    responses={200: {"description": "A zip file.", "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}, "example": "(binary zip: manifest.json, telemetry/turns.csv, ...)"}}}},
)
async def get_export(
    request: Request, scope: Annotated[Scope, Query(description="`redacted` (default): telemetry.db only. `full`: also the text and the logs; needs the admin token.")] = Scope("redacted"),
    x_admin_token: AdminToken = None,
) -> StreamingResponse:
    telemetry = getattr(request.app.state, "telemetry", None)
    if telemetry is None:
        raise TutorError("TELEMETRY_DISABLED", "Telemetry is switched off in this profile.", status=404, title="Telemetry is off")
    if scope.value == "full":
        require_admin(request, x_admin_token)
    path = await asyncio.to_thread(export.build_zip, telemetry, scope.value)
    return StreamingResponse(
        export.stream_and_delete(path), media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="telemetry-{scope.value}-{int(time.time())}.zip"'},
    )


def _check_id(value: str) -> None:
    if not SAFE_ID.match(value):
        raise TutorError("VALIDATION_FAILED", "That id is not valid.", status=422, title="Request is not valid")


__all__ = ["router"]
