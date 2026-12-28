"""The one switch and the one hub. Nothing here imports the rest of the package.

`state.enabled` is False until `telemetry.start()` runs with `[telemetry] enabled = true`. Every
hook checks it first and returns, so with the feature off nothing runs and nothing is created.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class Hub(Protocol):
    def event(self, event: str, level: int, fields: dict[str, object]) -> None: ...


@dataclass
class State:
    enabled: bool = False
    strict: bool = False  # tests: an unknown event or field raises
    hub: Any = None  # telemetry.hub.Hub while running
    settings: Any = None
    extras: dict[str, Any] = field(default_factory=dict)


state = State()


def emit_event(event: str, level: int, fields: dict[str, object]) -> None:
    """Hands a persisted event to the hub. Never raises: telemetry must not break the app."""
    hub = state.hub
    if hub is None:
        return
    try:
        hub.event(event, level, fields)
    except Exception:  # noqa: BLE001
        pass
