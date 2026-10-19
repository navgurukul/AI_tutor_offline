"""Application-level API settings sourced from the environment."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit


DEFAULT_ALLOWED_ORIGINS = frozenset(
    {
        "http://127.0.0.1:8756",
        "http://localhost:8756",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    }
)


@dataclass(frozen=True, slots=True)
class ApiSettings:
    allowed_origins: frozenset[str] = DEFAULT_ALLOWED_ORIGINS
    stt_start_timeout_seconds: float = 10.0
    stt_idle_timeout_seconds: float = 5.0
    # The launcher's per-start secret for /internal/* (12 §7). Unset in development: no routes.
    control_token: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ApiSettings:
        values = os.environ if environ is None else environ
        origins_value = values.get("AITUTOR_ALLOWED_ORIGINS")
        origins = (
            DEFAULT_ALLOWED_ORIGINS
            if origins_value is None
            else frozenset(origin.strip() for origin in origins_value.split(",") if origin.strip())
        )
        if any(not _is_explicit_origin(origin) for origin in origins):
            raise ValueError("AITUTOR_ALLOWED_ORIGINS must contain explicit HTTP(S) origins.")
        return cls(
            allowed_origins=origins,
            stt_start_timeout_seconds=_positive_seconds(
                values.get("AITUTOR_STT_START_TIMEOUT_SECONDS", "10"),
                "AITUTOR_STT_START_TIMEOUT_SECONDS",
            ),
            stt_idle_timeout_seconds=_positive_seconds(
                values.get("AITUTOR_STT_IDLE_TIMEOUT_SECONDS", "5"),
                "AITUTOR_STT_IDLE_TIMEOUT_SECONDS",
            ),
            control_token=values.get("AITUTOR_CONTROL_TOKEN") or None,
        )


def _positive_seconds(value: str, name: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive number of seconds.") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name} must be a positive number of seconds.")
    return seconds


def _is_explicit_origin(origin: str) -> bool:
    try:
        parsed = urlsplit(origin)
        _ = parsed.port  # Validate that an optional port is numeric and in range.
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.netloc)
        and parsed.hostname is not None
        and parsed.path == ""
        and parsed.query == ""
        and parsed.fragment == ""
        and parsed.username is None
        and parsed.password is None
        and origin != "*"
    )
