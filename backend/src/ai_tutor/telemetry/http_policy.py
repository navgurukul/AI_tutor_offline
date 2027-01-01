"""Which `http.request` lines are worth INFO (the noise rules).

INFO only for: a status of 400 or more, a request that took `slow_ms` or more, or a write
(not GET) to profiles, sessions or turns. Everything else is DEBUG, and a route matching
`quiet_routes` (by its template, such as `/api/v2/profiles/{profile_id}`) is always DEBUG. A
request that matched no route is limited to one WARNING per (method, path) per 10 minutes, with
the number of lines held back since.
"""

import fnmatch
import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from ai_tutor.common.logs import log_event
from ai_tutor.telemetry import runtime

logger = logging.getLogger("ai_tutor.api.middleware.request_id")

UNMATCHED_WINDOW_S = 600.0
UNMATCHED_MAX_KEYS = 256
WRITE_PREFIXES = ("/api/v2/profiles",)  # profiles, and the sessions and turns under them


@dataclass(frozen=True)
class HttpPolicy:
    slow_ms: int = 1000
    quiet_routes: tuple[str, ...] = (
        "/api/v2/online",
        "/health",
        "/api/v1/ready",
        "/api/v2/telemetry",
        "/api/v2/telemetry/*",
    )


class _Unmatched:
    """Bounded memory: at most UNMATCHED_MAX_KEYS paths are remembered, oldest forgotten first."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._seen: OrderedDict[tuple[str, str], tuple[float, int]] = OrderedDict()

    def allow(self, method: str, path: str) -> tuple[bool, int]:
        """(log it now, lines held back before this one)."""
        key, now = (method, path), self._clock()
        last = self._seen.get(key)
        if last is not None and now - last[0] < UNMATCHED_WINDOW_S:
            self._seen[key] = (last[0], last[1] + 1)
            return False, 0
        self._seen[key] = (now, 0)
        self._seen.move_to_end(key)
        while len(self._seen) > UNMATCHED_MAX_KEYS:
            self._seen.popitem(last=False)
        return True, 0 if last is None else last[1]


_unmatched = _Unmatched()
_policy = HttpPolicy()


def configure(policy: HttpPolicy) -> None:
    global _policy
    _policy = policy


def reset_unmatched(clock: Callable[[], float] = time.monotonic) -> None:
    global _unmatched
    _unmatched = _Unmatched(clock)


def level_for(
    method: str, route: str, status: int, duration_ms: int, matched: bool, level: int
) -> int:
    """The level for an `http.request` line that the middleware would log at `level`.

    Only a plain INFO is reconsidered: a WARNING or ERROR (a cancelled or crashed request) stays.
    """
    if not runtime.state.enabled or level != logging.INFO:
        return level
    quiet = any(fnmatch.fnmatchcase(route, pattern) for pattern in _policy.quiet_routes)
    if quiet:
        return logging.DEBUG
    if status >= 400 or duration_ms >= _policy.slow_ms:
        return logging.INFO
    if method != "GET" and route.startswith(WRITE_PREFIXES):
        return logging.INFO
    return logging.DEBUG


def unmatched(method: str, path: str, status: int) -> bool:
    """True when the request matched no route and its line should be DEBUG: the one WARNING a
    path gets every ten minutes is logged here."""
    if not runtime.state.enabled:
        return False
    show, held_back = _unmatched.allow(method, path[:200])
    if show:
        log_event(
            logger,
            "http.unmatched_route",
            f"{method} found no route",
            level=logging.WARNING,
            method=method,
            path=path[:200],
            status=status,
            suppressed=held_back,
        )
    return True
