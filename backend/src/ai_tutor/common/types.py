"""Types that cross components."""

from dataclasses import dataclass
from typing import Literal

HealthStatus = Literal["loading", "ready", "degraded", "unavailable"]


@dataclass(frozen=True)
class ComponentHealth:
    """How a component is doing, in the terms /api/v1/ready reports (02 §7)."""

    status: HealthStatus
    detail: str | None = None
    hint: str | None = None
