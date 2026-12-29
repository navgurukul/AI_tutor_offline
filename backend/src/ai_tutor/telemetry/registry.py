"""The event registry: every `domain.action` the app logs, its default level and its allowed fields.

`log_event` asks `policy()` (installed through `common.logs.event_policy`) before it logs:

* the level: a caller that names no level gets the registry's; an event whose default is DEBUG
  stays at DEBUG unless the caller says WARNING or above (so call sites that wrote INFO for stage
  detail are quiet without editing them);
* the fields: an unknown one raises when AITUTOR_TELEMETRY_STRICT is set (the tests) and is
  dropped otherwise, so a student's text cannot reach a log by being added to a call carelessly;
* whether the event is kept in telemetry.db: `persist` events at INFO and above only.

With telemetry off, only the strict check runs and the line is logged exactly as before.
"""

import logging
import os
from dataclasses import dataclass

from ai_tutor.common import logs
from ai_tutor.common.path_redaction import redact_value
from ai_tutor.telemetry import runtime

DEBUG, INFO, WARNING, ERROR = logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR

# Context ids are attached to every record by the logging filter; an event may also carry them
# as fields (a background job names its turn).
CONTEXT_FIELDS = frozenset({"request_id", "profile_id", "session_id", "turn_id", "device_id"})


class UnknownEventField(AssertionError):
    pass


@dataclass(frozen=True)
class EventSpec:
    level: int
    persist: bool
    fields: frozenset[str]


def _e(level: int, persist: bool, fields: str) -> EventSpec:
    return EventSpec(level, persist, frozenset(fields.split()))


_TURN_ROW = (
    "turn_id session_id question_chars history_msgs retrieval_ms sources context_chars prompt_tokens "
    "prefill_ms ttft_ms completion_tokens generation_ms tokens_per_second load_ms total_ms "
    "answer_chars profile chat_model status finish_reason error_code last_stage accept_ms "
    "passages_read prompt_chars max_gap_ms idle_s power free_ram_mb template_set profile_hash "
    "app_version run_label cached_prompt_tokens interaction guardrail_in guardrail_out slow "
    "mode answered_by online_attempted fallback_reason failed_stage model_chain model trace"
)
_STAGE = (
    "stage at_ms health_ms seq question_chars input_mode new_session stream_wait_ms retrieve_call_ms "
    "retrieval_ms passages_found passages_sent context_chars prep_ms first_token_wait_ms "
    "streaming_ms load_ms prefill_ms generation_ms prompt_tokens completion_tokens tokens_per_s "
    "max_gap_ms finish_reason"
)

REGISTRY: dict[str, EventSpec] = {
    # lifecycle
    "app.started": _e(INFO, True, "app_version cpu log_dir logical_cpus os packaged profile profile_hash python ram_free_mb ram_total_mb run_label telemetry_enabled trace_capture"),
    "app.stopping": _e(INFO, True, "reason"),
    "app.stopped": _e(INFO, True, "uptime_s dropped_events"),
    "library.opened": _e(INFO, True, "books chunks chunks_by_grade_subject db_path"),
    "profile.created": _e(INFO, True, "class_level"),
    "profile.updated": _e(INFO, True, "changed"),
    "profile.deleted": _e(INFO, True, ""),
    "profile.privacy_changed": _e(INFO, True, "choice policy_version"),
    "session.created": _e(INFO, True, "class_level subject language new_for_turn"),
    "session.deleted": _e(INFO, True, ""),
    # turns
    "turn.completed": _e(INFO, False, _TURN_ROW),
    "turn.failed": _e(WARNING, False, _TURN_ROW),
    "turn.stage": _e(DEBUG, False, _STAGE),
    "turn.refused": _e(INFO, True, "code"),
    "turn.filter_timing": _e(DEBUG, False, "filter first_output_ms processing_ms"),
    "turn.follow_up_kept_pages": _e(DEBUG, False, "passages"),
    "turn.interaction": _e(DEBUG, False, "interaction"),
    "turn.history_built": _e(DEBUG, False, "online messages_included chars truncated"),
    "turn.label_dropped": _e(DEBUG, False, "removed_chars"),
    "turn.opener_dropped": _e(DEBUG, False, "removed_chars"),
    "turn.preview_mismatch": _e(DEBUG, False, "preview_chars_shown reason"),
    "turn.preview_retracted": _e(DEBUG, False, "preview_chars_shown reason"),
    "turn.prompt": _e(DEBUG, False, "build_ms messages online_prompt_chars prompt_chars"),
    "turn.practice_answer_cut": _e(DEBUG, False, "removed_chars reason"),
    "turn.practice_question_dropped": _e(DEBUG, False, "removed_chars reason"),
    "turn.quiz_offline": _e(DEBUG, False, ""),
    "turn.repeated_offer_dropped": _e(DEBUG, False, "removed_chars"),
    "turn.app_block": _e(DEBUG, False, "excerpts_invalid excerpts_sent excerpts_used practice practice_dropped valid"),
    "turn.memory_assembled": _e(DEBUG, False, "candidates matched chars"),
    # guardrails
    "guardrail.contact_hidden": _e(DEBUG, False, "kinds"),
    "guardrail.curriculum_unavailable": _e(DEBUG, False, "code"),
    "guardrail.distress_flagged": _e(INFO, True, "crisis_list language"),
    "guardrail.dropped": _e(DEBUG, False, "sentences"),
    "guardrail.input": _e(DEBUG, False, "found language"),
    "guardrail.withdrawn": _e(INFO, True, "matched reason shown_chars"),
    # models
    "model.prime_failed": _e(DEBUG, False, "code"),
    "model.primed": _e(DEBUG, False, "prefix_chars prime_ms"),
    "model.warm_failed": _e(WARNING, True, "chat_model code"),
    "model.warmed": _e(INFO, True, "chat_model warm_ms"),
    "embedding.encoded": _e(DEBUG, False, "chars encode_ms kind load_ms lock_wait_ms texts"),
    "embedding.loaded": _e(INFO, True, "load_ms model"),
    "embedding.warm_failed": _e(WARNING, True, "code"),
    "embedding.warmed": _e(INFO, True, "model warm_ms"),
    "llm.online_back": _e(INFO, True, "chat_model"),
    "llm.online_failed": _e(WARNING, True, "before_first_word chat_model code pause_s reason"),
    "llm.online_switched": _e(INFO, True, "online_enabled"),
    "llm.online_skipped": _e(DEBUG, False, "reason"),
    # retrieval
    "rag.curriculum_words_read": _e(DEBUG, False, "books read_ms"),
    "rag.retrieved": _e(DEBUG, False, "passages retrieval_ms subject subject_fallback thread_wait_ms"),
    "rag.searched": _e(DEBUG, False, "chunks distances embed_ms grade k lock_wait_ms max_distance search_ms subject"),
    # memory
    "memory.enqueue_failed": _e(WARNING, True, "reason"),
    "memory.extraction_completed": _e(DEBUG, False, "domain_count key_count profile_id reply_chars student_chars student_messages turn_id unclassified_count"),
    "memory.extraction_started": _e(DEBUG, False, "domain_count key_count profile_id reply_chars student_chars student_messages turn_id unclassified_count"),
    "memory.extractor_prompt_built": _e(DEBUG, False, "system_chars user_chars"),
    "memory.extractor_responded": _e(DEBUG, False, "system_chars user_chars"),
    "memory.gate_fired": _e(DEBUG, False, "gate_fired profile_id turn_id"),
    "memory.hook_failed": _e(WARNING, True, "reason"),
    "memory.job_failed": _e(WARNING, True, "accepted attempts job_id latency_ms prompt_version reason rejected status profile_id turn_id"),
    "memory.job_finished": _e(INFO, True, "accepted job_id latency_ms prompt_version rejected status profile_id turn_id"),
    "memory.job_skipped": _e(DEBUG, True, "job_id latency_ms prompt_version reason status"),
    "memory.join_failed": _e(WARNING, True, "reason"),
    "memory.sweep_due": _e(DEBUG, False, "profile_id sweep_due turn_id"),
    "memory.worker_failed": _e(WARNING, True, "reason"),
    # practice and suggestions
    "practice.hint_dropped": _e(DEBUG, False, "reason"),
    "practice.key_failed": _e(DEBUG, False, "reason"),
    "practice.key_made": _e(DEBUG, False, "hint short"),
    "practice.key_refused": _e(DEBUG, False, "reason"),
    "practice.marked": _e(DEBUG, False, "right short"),
    "practice.short_answer_dropped": _e(DEBUG, False, "reason"),
    "suggestions.failed": _e(DEBUG, False, "reason"),
    "suggestions.made": _e(DEBUG, False, "count not_in_books written"),
    "suggestions.search_failed": _e(DEBUG, False, "reason"),
    # online prompts and the database
    "prompts.cache_failed": _e(WARNING, True, ""),
    "prompts.cache_unreadable": _e(WARNING, True, ""),
    "prompts.fetch_failed": _e(WARNING, True, "error status"),
    "prompts.rejected": _e(WARNING, True, "error"),
    "prompts.version": _e(INFO, True, "previous template_set version"),
    "tutor_db.column_added": _e(INFO, True, "column table"),
    "tutor_db.migrated": _e(INFO, True, "version"),
    "tutor_db.recovered": _e(WARNING, True, "turns"),
    # ingestion and speech
    "ingestion.job_finished": _e(INFO, True, "job_id status chunks duration_ms error_code"),
    "speech.stt_finished": _e(INFO, False, "duration_ms audio_ms error_code"),
    "speech.tts_finished": _e(DEBUG, False, "duration_ms chars error_code"),
    # http
    "http.request": _e(INFO, False, "client_gone duration_ms method route status"),
    "http.unmatched_route": _e(WARNING, False, "method path status suppressed"),
    # telemetry itself
    "telemetry.started": _e(INFO, False, "trace_capture dir"),
    "telemetry.degraded": _e(WARNING, False, "reason error"),
    "telemetry.disk_low": _e(WARNING, False, "free_mb threshold_mb"),
    "telemetry.disk_ok": _e(INFO, False, "free_mb"),
    "telemetry.janitor": _e(INFO, False, "events_purged trace_purged vacuumed_mb"),
}


def _decide(event: str, level: int | None, spec: EventSpec) -> int:
    if level is None:
        return spec.level
    if spec.level == DEBUG and level == INFO:
        return DEBUG
    return level


def policy(
    event: str, level: int | None, fields: dict[str, object]
) -> tuple[int, dict[str, object]] | None:
    spec = REGISTRY.get(event)
    if spec is None:
        if runtime.state.strict:
            raise UnknownEventField(f"event {event!r} is not in the telemetry registry")
        return (INFO if level is None else level), (fields if not runtime.state.enabled else {})
    allowed = spec.fields | CONTEXT_FIELDS
    unknown = fields.keys() - allowed
    if unknown and runtime.state.strict:
        raise UnknownEventField(f"event {event!r} has no field {sorted(unknown)}")
    if not runtime.state.enabled:
        return (INFO if level is None else level), fields
    if unknown:
        fields = {key: value for key, value in fields.items() if key in allowed}
    fields = redact_value(fields)  # no folder path or user name in a log line or in telemetry.db
    chosen = _decide(event, level, spec)
    if spec.persist and chosen >= INFO:
        runtime.emit_event(event, chosen, fields)
    return chosen, fields


def install() -> None:
    logs.event_policy = policy


def uninstall() -> None:
    if logs.event_policy is policy:
        logs.event_policy = None


def strict_from_environment() -> bool:
    return os.environ.get("AITUTOR_TELEMETRY_STRICT", "").lower() in ("1", "true", "yes")
