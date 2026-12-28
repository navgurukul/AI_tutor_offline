"""What a turn leaves behind: the probe that the hooks fill, and the TurnLog that turns it into rows.

A `Probe` is made when `TurnService.start()` begins and is filled by one-line hooks as the turn
goes on (retrieval hits, the prompts built, the hybrid model's path, the exact text). At the end
the standard `TurnLog.record()` call arrives with the usual `TurnRecord`; `TelemetryTurnLog`
merges the two into one `turns` row, its child rows and one `turn_trace` row, and hands them to the
writer queue. Nothing here touches a disk or blocks.

Where a value was not measured it is None, never 0 (docs/telemetry/PLAN.md section 7).
"""

import hashlib
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from ai_tutor.common.logs import log_event
from ai_tutor.common.telemetry import PromptCapture, TurnLog, TurnRecord
from ai_tutor.telemetry import runtime
from ai_tutor.telemetry.config import TelemetrySettings
from ai_tutor.telemetry.constants import (
    ANSWERED_LOCAL,
    ANSWERED_NONE,
    ANSWERED_ONLINE,
    MODE_HYBRID_FALLBACK,
    MODE_OFFLINE,
    MODE_ONLINE,
    STATUS_CANCELLED,
    STATUS_FAILED,
)
from ai_tutor.telemetry.hub import HIGH_PRIORITY, INFO_PRIORITY, Hub, Item

logger = logging.getLogger("ai_tutor.telemetry")

MAX_PROBES = 64


@dataclass
class PromptNote:
    passage_ids: tuple[str, ...]
    history_ids: tuple[str, ...]
    history_chars: int
    truncated: bool


@dataclass
class Probe:
    profile_id: str
    started_ms: int
    started_perf: float
    turn_id: str | None = None
    session_id: str | None = None
    seq: int | None = None
    candidates: list[tuple[str, str]] = field(default_factory=list)  # (memory_id, value)
    hits: list[dict[str, Any]] = field(default_factory=list)
    prompts: dict[str, PromptNote] = field(default_factory=dict)  # "online" | "local"
    prompt_build_ms: int | None = None
    hybrid: bool = False  # a hybrid model reported its path
    skip_reason: str | None = None  # why the online model was not asked: switch_off|paused|not_ready
    online_attempted: bool = False
    online_failed: bool = False
    online_error_code: str | None = None
    fallback_reason: str | None = None
    online_first_word: bool = False
    online_model: str | None = None
    local_model: str | None = None
    chain: list[str] = field(default_factory=list)
    finished: bool = False
    question: str | None = None
    answer: str | None = None
    messages: list[dict[str, str]] | None = None
    online_messages: list[dict[str, str]] | None = None
    params: dict[str, Any] = field(default_factory=dict)
    raw_error: str | None = None
    template_version: str | None = None


_pending: ContextVar[Probe | None] = ContextVar("telemetry_probe", default=None)
_probes: "OrderedDict[str, Probe]" = OrderedDict()
_lock = threading.Lock()


def begin(profile_id: str) -> None:
    _pending.set(Probe(profile_id, int(time.time() * 1000), time.perf_counter()))


def pending() -> Probe | None:
    return _pending.get()


def accept(turn_id: str, session_id: str, seq: int) -> Probe | None:
    probe = _pending.get()
    if probe is None:
        return None
    _pending.set(None)
    probe.turn_id, probe.session_id, probe.seq = turn_id, session_id, seq
    with _lock:
        _probes[turn_id] = probe
        while len(_probes) > MAX_PROBES:
            _probes.popitem(last=False)
    return probe


def probe_for(turn_id: str | None) -> Probe | None:
    if turn_id is None:
        return None
    with _lock:
        return _probes.get(turn_id)


def take(turn_id: str) -> Probe | None:
    with _lock:
        return _probes.pop(turn_id, None)


def forget_all() -> None:
    with _lock:
        _probes.clear()
        _sessions_seen.clear()


_sessions_seen: "OrderedDict[str, None]" = OrderedDict()


def first_sight(session_id: str) -> bool:
    """True the first time a session is seen (a bounded memory: an old one seen again is
    written again, which the INSERT OR IGNORE makes harmless)."""
    with _lock:
        if session_id in _sessions_seen:
            _sessions_seen.move_to_end(session_id)
            return False
        _sessions_seen[session_id] = None
        while len(_sessions_seen) > 512:
            _sessions_seen.popitem(last=False)
        return True


# --- building the rows ----------------------------------------------------------------------


@dataclass
class Built:
    row: dict[str, Any]
    hits: list[dict[str, Any]]
    memory_ids: list[str]
    trace: dict[str, Any]
    event: dict[str, object]


def _path(turn: TurnRecord, probe: Probe, answered: bool) -> dict[str, Any]:
    """Mode, who answered, and why, from what the provider actually did (never the switch)."""
    if probe.hybrid:
        online_answered = probe.online_first_word
        if online_answered:
            mode = MODE_ONLINE
        elif probe.online_failed or probe.skip_reason in ("paused", "not_ready"):
            mode = MODE_HYBRID_FALLBACK
        elif probe.online_attempted:
            mode = MODE_ONLINE  # asked, and stopped before either model said a word
        else:
            mode = MODE_OFFLINE
        answered_by = (
            ANSWERED_ONLINE if online_answered
            else ANSWERED_LOCAL if answered else ANSWERED_NONE
        )
        attempted = probe.online_attempted
        model = probe.online_model if online_answered else (probe.local_model or turn.chat_model)
        chain = list(probe.chain)
        reason = probe.fallback_reason if mode == MODE_HYBRID_FALLBACK else None
    else:
        online_answered = turn.chat_model.startswith("openai_compat:")
        mode = MODE_ONLINE if online_answered else MODE_OFFLINE
        answered_by = (
            ANSWERED_NONE if not answered else ANSWERED_ONLINE if online_answered else ANSWERED_LOCAL
        )
        attempted = online_answered
        model = turn.chat_model
        chain = [turn.chat_model] if answered else []
        reason = None
    return {
        "mode": mode, "answered_by": answered_by, "online_attempted": attempted,
        "online_error_code": probe.online_error_code if attempted else None,
        "fallback_reason": reason, "model": (model if answered_by != ANSWERED_NONE else None) or "none",
        "model_chain": ",".join(chain) or None,
    }


def _now_ms() -> int:
    return int(time.time() * 1000)


def build(turn: TurnRecord, probe: Probe, settings: TelemetrySettings, hub: Hub) -> Built:
    prompt_built = turn.prompt_chars is not None
    answered = prompt_built and turn.ttft_ms is not None
    path = _path(turn, probe, answered)
    answered_by = path["answered_by"]
    online = answered_by == ANSWERED_ONLINE
    abandoned = turn.status == STATUS_CANCELLED and turn.last_stage == "accepted" and not probe.finished
    if turn.total_ms is not None:
        total_ms = turn.total_ms
    elif abandoned:
        total_ms = turn.accept_ms
    else:
        total_ms = round((time.perf_counter() - probe.started_perf) * 1000)
    model_called = answered_by != ANSWERED_NONE
    ttft = turn.ttft_ms if model_called else None
    if not model_called:
        generation = None
    elif online:
        generation = total_ms - ttft if ttft is not None and total_ms >= ttft else None
    else:
        generation = turn.generation_ms
    tokens_reported = model_called and turn.prompt_tokens is not None
    completion = turn.completion_tokens if tokens_reported else None
    tps = round(completion * 1000 / generation, 1) if completion and generation else None
    note = probe.prompts.get("online" if online else "local") or probe.prompts.get("local")

    messages = probe.online_messages if online and probe.online_messages else probe.messages
    memory_ids: list[str] = []
    memory_chars: int | None = None
    injected: int | None = None
    if online and messages is not None:
        haystack = "\n".join(m["content"] for m in messages).casefold()
        matched = [(mid, value) for mid, value in probe.candidates if value and value.casefold() in haystack]
        memory_ids = [mid for mid, _ in matched]
        injected, memory_chars = len(matched), sum(len(v) for _, v in matched)
    elif answered_by == ANSWERED_LOCAL:
        injected, memory_chars = 0, 0  # the laptop's prompt never carries learned memories

    sent_ids = set(note.passage_ids) if note else set()
    hits = [
        {"rank": h["rank"], "chunk_id": h["chunk_id"], "book_id": h["book_id"],
         "distance": h["distance"], "sent": h["chunk_id"] in sent_ids}
        for h in probe.hits
    ]
    top1 = min((h["distance"] for h in probe.hits), default=None)
    status = turn.status
    error_code = turn.error_code if status == STATUS_FAILED else ("CANCELLED" if status == STATUS_CANCELLED else None)
    retrieval_ms = turn.retrieval_ms or None  # 0 means no search ran (a real one takes >= 1 ms)

    row: dict[str, Any] = {
        "turn_id": turn.turn_id,
        "session_id": turn.session_id,
        "profile_id": probe.profile_id,
        "device_id": runtime.state.extras.get("device_id"),
        "seq": probe.seq,
        "started_ms": probe.started_ms,
        **{k: path[k] for k in ("mode", "answered_by", "online_attempted", "online_error_code", "fallback_reason", "model", "model_chain")},
        "status": status,
        "error_code": error_code,
        "failed_stage": turn.last_stage if status == STATUS_FAILED else None,
        "interaction": turn.interaction,
        "template_set": turn.template_set,
        "question_chars": turn.question_chars,
        "answer_chars": turn.answer_chars,
        "history_messages": 2 * len(note.history_ids) if note else None,
        "history_chars": note.history_chars if note else None,
        "history_truncated": int(note.truncated) if note else None,
        "passages_found": turn.sources,
        "passages_sent": turn.passages_read,
        "context_chars": turn.context_chars,
        "retrieval_ms": retrieval_ms,
        "top1_distance": top1,
        "memories_injected": injected,
        "memory_chars": memory_chars,
        "prompt_build_ms": probe.prompt_build_ms,
        "prompt_tokens": turn.prompt_tokens if tokens_reported else None,
        "completion_tokens": completion,
        "cache_hit_tokens": turn.cached_prompt_tokens if tokens_reported else None,
        "ttft_ms": ttft,
        "prefill_ms": turn.prefill_ms if answered_by == ANSWERED_LOCAL else None,
        "generation_ms": generation,
        "load_ms": turn.load_ms if answered_by == ANSWERED_LOCAL else None,
        "total_ms": total_ms,
        "tokens_per_sec": tps,
        "guardrail_input": turn.guardrail_in,
        "guardrail_output": turn.guardrail_out,
    }

    skip = _skip_reason(turn, probe, settings, hub)
    trace = _trace_row(turn, probe, row, note, skip, [h for h in probe.hits], sent_ids, memory_ids, messages)
    event = {
        "mode": row["mode"], "answered_by": row["answered_by"], "online_attempted": row["online_attempted"],
        "fallback_reason": row["fallback_reason"], "failed_stage": row["failed_stage"],
        "model_chain": row["model_chain"], "model": row["model"], "trace": skip or "captured",
    }
    return Built(row, hits, memory_ids, trace, event)


def _skip_reason(turn: TurnRecord, probe: Probe, settings: TelemetrySettings, hub: Hub) -> str | None:
    if not probe.finished:
        return "not_run"  # accepted, but the student never opened the answer
    if settings.trace_capture == "off":
        return "mode_off"
    if hub.trace_paused:
        return "disk_low"
    if settings.trace_capture == "failures" and turn.status == "completed":
        digest = hashlib.sha256(turn.turn_id.encode()).digest()
        if int.from_bytes(digest[:4], "big") / 2**32 >= settings.sample_rate:
            return "sampled_out"
    return None


def _trace_row(
    turn: TurnRecord, probe: Probe, row: Mapping[str, Any], note: PromptNote | None,
    skip: str | None, hits: Sequence[Mapping[str, Any]], sent_ids: set[str],
    memory_ids: list[str], messages: list[dict[str, str]] | None,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "turn_id": turn.turn_id, "created_ms": _now_ms(), "profile_id": probe.profile_id,
        "session_id": turn.session_id, "student_query": None, "response_text": None,
        "llm_messages": None, "rag_chunks": None, "memories_used": None,
        "history_message_ids": None, "template_set": turn.template_set, "template_version": probe.template_version,
        "model": row["model"], "model_params": None, "finish_reason": turn.finish_reason,
        "raw_error": None, "skip_reason": skip,
    }
    if skip is not None:
        return base
    values = dict(probe.candidates)
    base.update(
        student_query=probe.question,
        response_text=probe.answer,
        llm_messages=messages,
        rag_chunks=[
            {"rank": h["rank"], "chunk_id": h["chunk_id"], "book_id": h["book_id"], "page": h.get("page"),
             "distance": h["distance"], "sent_in_prompt": h["chunk_id"] in sent_ids,
             "chunk_text": h.get("text") if h["chunk_id"] in sent_ids else None}
            for h in hits
        ],
        memories_used=[{"id": mid, "value": values.get(mid)} for mid in memory_ids],
        history_message_ids=list(note.history_ids) if note else None,
        model_params=probe.params or None,
        raw_error=probe.raw_error,
    )
    return base


# --- the TurnLog ----------------------------------------------------------------------------


class TelemetryTurnLog:
    """Wraps the API's TurnLog. `captures_prompts` is False: the trace table replaces prompts.jsonl."""

    captures_prompts = False

    def __init__(self, inner: TurnLog, hub: Hub, settings: TelemetrySettings) -> None:
        self._inner = inner
        self._hub = hub
        self._settings = settings

    def record(self, turn: TurnRecord) -> None:
        built: Built | None = None
        try:
            probe = take(turn.turn_id) or Probe(
                "", _now_ms(), time.perf_counter()
            )
            if probe.turn_id is not None:  # a probe that saw start(); otherwise nothing to say
                built = build(turn, probe, self._settings, self._hub)
                log_memory_assembly(turn.turn_id, probe, built)
        except Exception:  # noqa: BLE001
            if runtime.state.strict:
                raise
            logger.debug("telemetry could not build the turn row", exc_info=True)
        inner = self._inner
        try:
            if built is not None and hasattr(inner, "row"):
                inner.record(turn, extra=built.event)  # type: ignore[call-arg]
            else:
                inner.record(turn)
        finally:
            if built is not None:
                self._hub.submit(Item("turn", HIGH_PRIORITY, {"row": built.row, "hits": built.hits, "memory_ids": built.memory_ids}))
                self._hub.submit(Item("trace", INFO_PRIORITY, built.trace))

    def capture(self, prompt: PromptCapture) -> None:
        return None

    def close(self) -> None:
        close = getattr(self._inner, "close", None)
        if close is not None:
            close()


def log_memory_assembly(turn_id: str, probe: Probe, built: Built) -> None:
    log_event(
        logger, "turn.memory_assembled", turn_id=turn_id,
        candidates=len(probe.candidates), matched=len(built.memory_ids),
        chars=built.row["memory_chars"],
    )
