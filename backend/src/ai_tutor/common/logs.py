"""The ids every log line carries, and events: lines with a stable name and fields (15 §3).

The ids live in context variables, so code never passes them to a logger by hand. The request
middleware sets `request_id`; TurnService sets `profile_id`, `session_id` and `turn_id`. The
API's logging set-up copies them onto every record.

An event is for a line that a tool or a person will filter on, such as `turn.completed`.
Every other line stays a plain `logger.info(...)`.
"""

import logging
from collections.abc import Callable
from contextvars import ContextVar

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
profile_id: ContextVar[str | None] = ContextVar("profile_id", default=None)
session_id: ContextVar[str | None] = ContextVar("session_id", default=None)
turn_id: ContextVar[str | None] = ContextVar("turn_id", default=None)
device_id: ContextVar[str | None] = ContextVar("device_id", default=None)
private_model_input: ContextVar[bool] = ContextVar("private_model_input", default=False)

CONTEXT_IDS = {
    "request_id": request_id,
    "profile_id": profile_id,
    "session_id": session_id,
    "turn_id": turn_id,
    "device_id": device_id,
}

# telemetry-hook: ai_tutor.telemetry installs its event registry here. The policy returns the
# level and fields to log, or None to drop the line. Unset, log_event behaves as it always did.
EventPolicy = Callable[[str, int | None, dict[str, object]], tuple[int, dict[str, object]] | None]
event_policy: EventPolicy | None = None


def log_event(
    logger: logging.Logger,
    event: str,
    /,
    msg: str | None = None,
    *,
    level: int | None = None,
    **fields: object,
) -> None:
    """Logs `event` with its fields kept apart from the message, so they stay structured.

    Field names are snake_case with the unit in the name, such as `warm_ms` (15 §1).
    """
    if event_policy is not None:  # telemetry-hook
        decided = event_policy(event, level, fields)
        if decided is None:
            return
        level, fields = decided
    elif level is None:
        level = logging.INFO
    if logger.isEnabledFor(level):
        extra = {"event": event, "fields": fields}
        logger.log(level, msg or event, extra=extra, stacklevel=2)
