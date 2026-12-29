"""The hooks the rest of the app calls. Each is one line at the call site, marked `# telemetry-hook`.

Every function returns at once when telemetry is off, and none can raise: a failure here is
swallowed (and counted), never passed on to a student's request.
"""

import functools
import logging
import sys
from collections.abc import Callable, Sequence
from typing import Any, ParamSpec

from ai_tutor.common import logs
from ai_tutor.common.logs import log_event
from ai_tutor.telemetry import purge, recorder, runtime
from ai_tutor.telemetry.constants import reason_for
from ai_tutor.telemetry.hub import HIGH_PRIORITY, Item

logger = logging.getLogger("ai_tutor.telemetry")
P = ParamSpec("P")


def safe(function: Callable[P, None]) -> Callable[P, None]:
    """Off: do nothing. On: run, and never let an exception out."""

    @functools.wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> None:
        if not runtime.state.enabled:
            return
        try:
            function(*args, **kwargs)
        except Exception:  # noqa: BLE001
            if runtime.state.strict:
                raise
            logger.debug("telemetry hook %s failed", function.__name__, exc_info=True)

    return wrapper


@safe
def profile_created(profile_id: str, class_level: int) -> None:
    log_event(logger, "profile.created", profile_id=profile_id, class_level=class_level)


@safe
def profile_updated(profile_id: str, changes: dict[str, Any]) -> None:
    """`changes` maps each field the caller passed to its value; only the names are logged."""
    changed = sorted(name for name, value in changes.items() if _given(value))
    if changed:
        log_event(logger, "profile.updated", profile_id=profile_id, changed=",".join(changed))


@safe
def profile_deleted(profile_id: str) -> None:
    purge.on_profile_deleted(profile_id)
    log_event(logger, "profile.deleted")  # without the id: nothing of the profile stays


@safe
def privacy_changed(profile_id: str, choice: str, policy_version: str) -> None:
    log_event(
        logger, "profile.privacy_changed",
        profile_id=profile_id, choice=choice, policy_version=policy_version,
    )


@safe
def session_created(
    session_id: str, profile_id: str, class_level: int, subject: str | None, language: str
) -> None:
    log_event(
        logger, "session.created",
        session_id=session_id, profile_id=profile_id, class_level=class_level,
        subject=subject, language=language,
    )


# --- one turn ---------------------------------------------------------------------------------


@safe
def session_deleted(session_id: str, profile_id: str) -> None:
    log_event(logger, "session.deleted", session_id=session_id, profile_id=profile_id)


@safe
def turn_begin(profile_id: str) -> None:
    recorder.begin(profile_id)


@safe
def profile_memories(memories: Sequence[tuple[str, str]]) -> None:
    """(memory_id, value) of the memories read for the prompt; held until the turn is accepted."""
    probe = recorder.pending()
    if probe is not None:
        probe.candidates = list(memories)


@safe
def turn_accepted(turn_id: str, session: Any, seq: int) -> None:
    probe = recorder.accept(turn_id, session.session_id, seq)
    hub = runtime.state.hub
    if probe is not None and hub is not None and recorder.first_sight(session.session_id):
        hub.submit(Item("session", HIGH_PRIORITY, {
            "session_id": session.session_id, "profile_id": session.profile_id,
            "device_id": runtime.state.extras.get("device_id"),
            "created_ms": int(session.created_at.timestamp() * 1000),
            "class_level": session.class_level, "subject": session.subject, "language": session.language,
        }))


@safe
def turn_retrieved(turn_id: str, passages: Sequence[Any]) -> None:
    probe = recorder.probe_for(turn_id)
    if probe is not None:
        probe.hits = [
            {"rank": rank, "chunk_id": p.chunk_id, "book_id": p.book_id, "distance": p.distance,
             "page": p.page_start, "text": p.text}
            for rank, p in enumerate(passages, start=1)
        ]


@safe
def prompt_built(
    turn_id: str, online: bool, passage_ids: Sequence[str], history_ids: Sequence[str],
    history_chars: int, truncated: bool,
) -> None:
    probe = recorder.probe_for(turn_id)
    if probe is not None:
        probe.prompts["online" if online else "local"] = recorder.PromptNote(
            tuple(passage_ids), tuple(history_ids), history_chars, truncated
        )
        log_event(
            logger, "turn.history_built", turn_id=turn_id, online=online,
            messages_included=2 * len(history_ids), chars=history_chars, truncated=truncated,
        )


@safe
def prompt_timing(turn_id: str, build_ms: int) -> None:
    probe = recorder.probe_for(turn_id)
    if probe is not None:
        probe.prompt_build_ms = build_ms


@safe
def turn_finished(turn_id: str, question: str, answer: str, request: Any) -> None:
    """Called in run()'s `finally`, just before the TurnLog record: the exact text and prompt."""
    probe = recorder.probe_for(turn_id)
    if probe is None:
        return
    probe.finished = True
    probe.question, probe.answer = question, answer
    if request is not None:
        probe.messages = _messages(request)
        online = getattr(request, "online", None)
        probe.online_messages = _messages(online) if online is not None else None
        probe.params = {
            "temperature": request.temperature, "max_tokens": request.max_tokens,
            "online_params": None if online is None else
            {"temperature": online.temperature, "max_tokens": online.max_tokens},
        }
    error = sys.exc_info()[1]  # the exception this `finally` is running for, if any
    if error is not None and not isinstance(error, GeneratorExit):
        probe.raw_error = f"{type(error).__name__}: {error}"[:2000]


# --- the hybrid model's path ------------------------------------------------------------------


def _path_probe() -> "recorder.Probe | None":
    return recorder.probe_for(logs.turn_id.get())


@safe
def llm_skipped(reason: str) -> None:
    """The online model was not asked: switch_off, paused (after a failure) or not_ready."""
    probe = _path_probe()
    if probe is not None:
        probe.hybrid = True
        probe.skip_reason = reason
        probe.fallback_reason = reason if reason in ("paused", "not_ready") else None
        log_event(logger, "llm.online_skipped", reason=reason)


@safe
def llm_attempt(model_id: str) -> None:
    probe = _path_probe()
    if probe is not None:
        probe.hybrid = True
        probe.online_attempted, probe.online_model = True, model_id
        probe.chain.append(model_id)


@safe
def llm_online_failed(error: BaseException) -> None:
    probe = _path_probe()
    if probe is not None:
        probe.online_failed = True
        probe.online_error_code = getattr(error, "code", None) or (
            "FIRST_WORD_TIMEOUT" if isinstance(error, TimeoutError) else "NO_ANSWER"
        )
        probe.fallback_reason = reason_for(error)


@safe
def llm_first_word(online: bool) -> None:
    probe = _path_probe()
    if probe is not None and online:
        probe.online_first_word = True


@safe
def llm_local_attempt(model_id: str) -> None:
    probe = _path_probe()
    if probe is not None:
        probe.hybrid = True
        probe.local_model = model_id
        probe.chain.append(model_id)


@safe
def ingestion_finished(job: Any) -> None:
    """A library ingestion job reached a final state: ids, counts and a code, never a title."""
    started = _epoch_ms(job.started_at)
    ended = _epoch_ms(job.finished_at)
    log_event(
        logger, "ingestion.job_finished", job_id=job.job_id, status=job.status,
        chunks=job.chunks_total, duration_ms=None if started is None or ended is None else ended - started,
        error_code=job.error.code if job.error else None,
        level=logging.INFO if job.status == "done" else logging.WARNING if job.status == "failed" else logging.INFO,
    )


@safe
def stt_finished(audio_ms: int, decode_ms: int) -> None:
    log_event(logger, "speech.stt_finished", audio_ms=audio_ms, duration_ms=decode_ms, error_code=None)


@safe
def tts_finished(chars: int, synthesis_ms: int | None, audio_ms: int | None, error: str | None) -> None:
    """DEBUG: the TTS route already writes its own INFO line for each chunk."""
    log_event(
        logger, "speech.tts_finished", chars=chars, duration_ms=synthesis_ms, error_code=error,
        level=logging.DEBUG if error is None else logging.WARNING,
    )


def _epoch_ms(value: str | None) -> int | None:
    if not value:
        return None
    from datetime import datetime

    try:
        return int(datetime.fromisoformat(value).timestamp() * 1000)
    except ValueError:
        return None


@safe
def hybrid_owns_failures(primary: object) -> None:
    """The hybrid model logs the WARNING when the online model fails; the provider's own line
    for the same failure drops to DEBUG, so one failure is one line."""
    name = type(primary).__module__
    target = logging.getLogger(name)
    if not any(isinstance(f, _DemoteWarnings) for f in target.filters):
        target.addFilter(_DemoteWarnings())
        runtime.state.extras.setdefault("demoted", []).append(name)


def release_failures() -> None:
    for name in runtime.state.extras.pop("demoted", []):
        target = logging.getLogger(name)
        for item in [f for f in target.filters if isinstance(f, _DemoteWarnings)]:
            target.removeFilter(item)


class _DemoteWarnings(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno == logging.WARNING:
            record.levelno, record.levelname = logging.DEBUG, "DEBUG"
        return True


def _messages(request: Any) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in request.messages]


def _given(value: object) -> bool:
    return type(value).__name__ != "Unset"
