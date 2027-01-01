"""Vocabulary shared by the recorder, the SQL views and the API. Defined once, here.

The turn statuses are the real code's (`TurnStatus` in common/telemetry.py): never `ok`.
"""

from ai_tutor.common.errors import TutorError

STATUS_COMPLETED = "completed"
STATUS_CANCELLED = "cancelled"  # the student stopped the answer, or an accepted turn never ran
STATUS_FAILED = "failed"
STATUSES = (STATUS_COMPLETED, STATUS_CANCELLED, STATUS_FAILED)

MODE_ONLINE = "online"
MODE_HYBRID_FALLBACK = "hybrid_fallback"
MODE_OFFLINE = "offline"
MODES = (MODE_ONLINE, MODE_HYBRID_FALLBACK, MODE_OFFLINE)

ANSWERED_ONLINE = "online"
ANSWERED_LOCAL = "local"
ANSWERED_NONE = "none"
ANSWERED_BY = (ANSWERED_ONLINE, ANSWERED_LOCAL, ANSWERED_NONE)

FALLBACK_REASONS = (
    "network",
    "limit_refused",
    "timeout",
    "empty",
    "upstream_error",
    "paused",
    "not_ready",
)

TRACE_MODES = ("off", "failures", "all")

STAGES = ("accepted", "retrieved", "streaming", "done")

# The hint of the online provider's "can't be reached" error (openai_compat NOT_REACHABLE). A test
# pins it to the provider's own constant, so a reworded message fails there rather than here.
NETWORK_HINT = "Check the internet connection, then ask again."
NOT_SET_UP_HINT = "Ask your teacher to check the tutor's settings."

GUARDRAIL_REFUSED = ("refused", "withdrawn")


def reason_for(error: BaseException) -> str:
    """Why the online model did not answer, from its failure. See docs/telemetry/PLAN.md section 3."""
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, StopAsyncIteration):
        return "empty"
    code = error.code if isinstance(error, TutorError) else ""
    if code in ("LLM_TIMEOUT", "FIRST_WORD_TIMEOUT"):
        return "timeout"
    if code in ("EMPTY_ANSWER", "NO_ANSWER"):
        return "empty"
    if isinstance(error, TutorError):
        if error.hint == NETWORK_HINT:
            return "network"
        # 402, 413 and 429 carry a wait (retry_after_s); a refused token does too, but with the
        # "not set up" hint, and is the gateway failing rather than a limit.
        if error.retry_after_s is not None and error.hint != NOT_SET_UP_HINT:
            return "limit_refused"
    return "upstream_error"
