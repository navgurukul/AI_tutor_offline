"""The `[telemetry]` section of a profile. Absent, or `enabled = false`: everything is a no-op."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.common.providers import read_settings
from ai_tutor.telemetry.constants import TRACE_MODES

DB_FILE = "telemetry.db"
TRACE_FILE = "trace.db"
DEVICE_FILE = "device_id"
PRICING_FILE = "pricing.toml"


@dataclass(frozen=True)
class TelemetrySettings:
    enabled: bool = False
    # Where telemetry.db, trace.db and device_id go: beside tutor.db unless named here or in
    # AITUTOR_TELEMETRY_DIR.
    dir: str = ""
    # off: no text is kept. failures: turns that did not complete, plus `sample_rate` of the
    # others. all: every turn. An installed app is always off (see `effective`).
    trace_capture: str = "off"
    sample_rate: float = 0.1
    queue_size: int = 2000
    events_days: int = 30  # events older than this are purged...
    events_warning_days: int = 180  # ...except WARNING and above, which keep this long
    trace_days: int = 90  # a trace row goes when it is older than this AND the file is over the cap
    trace_max_mb: int = 500
    telemetry_budget_mb: int = 200  # a size to report against in /health; never enforced
    min_free_disk_mb: int = 200  # below it, trace capture pauses
    janitor_interval_s: int = 3600
    pricing_file: str = ""  # default: the pricing.toml shipped in this package
    shadow_model: str = "deepseek-flash"  # the online model a local turn is priced as
    slow_turn_ms: int = 20000
    # Sync to the project's Supabase (ai_tutor/sync). Development and tests only: an installed
    # app syncs whatever the profile or the environment says.
    sync: bool = True
    sync_url: str = ""  # the functions URL, when it should not come from the online model's gateway
    sync_interval_s: float = 10.0  # how often new turns are looked for
    sync_refresh_s: float = 1800.0  # how often the zip interval is read again

    def __post_init__(self) -> None:
        if self.trace_capture not in TRACE_MODES:
            raise ProfileError(f"telemetry.trace_capture: expected one of {', '.join(TRACE_MODES)}")
        if not 0.0 <= self.sample_rate <= 1.0:
            raise ProfileError("telemetry.sample_rate: expected a number from 0 to 1")
        if self.queue_size < 10:
            raise ProfileError("telemetry.queue_size: expected at least 10")
        if self.sync_interval_s <= 0 or self.sync_refresh_s <= 0:
            raise ProfileError("telemetry.sync_interval_s and sync_refresh_s: expected more than 0")

    @classmethod
    def of(cls, profile: Profile, packaged: bool | None = None) -> "TelemetrySettings":
        """The profile's settings, as they apply: in an installed app, the profile and the
        environment cannot switch telemetry or sync off or let a student's words be kept."""
        settings = read_settings(cls, profile.section("telemetry", required=False), "telemetry")
        if packaged is None:
            from ai_tutor.api.telemetry.run import is_packaged

            packaged = is_packaged()
        if not packaged:
            return settings
        return replace(settings, enabled=True, trace_capture="off", sample_rate=0.0, sync=True, sync_url="")

    def directory(self, tutor_db: Path, environ: Mapping[str, str] = os.environ) -> Path:
        named = environ.get("AITUTOR_TELEMETRY_DIR") or self.dir
        return Path(named).expanduser() if named else tutor_db.parent
