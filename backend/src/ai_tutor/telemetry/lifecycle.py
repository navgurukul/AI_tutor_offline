"""Start and stop telemetry with the app, and nothing else.

`start()` returns None when `[telemetry]` is absent or `enabled = false`: no thread, no file, no
hook that does anything. Otherwise it opens nothing on the caller's thread: the writer opens the
databases itself, and if it cannot, the app runs on.
"""

import logging
import time
import uuid
from pathlib import Path
from typing import Any

from ai_tutor.api.telemetry.logs import LoggingSettings
from ai_tutor.api.telemetry.run import app_version
from ai_tutor.common import logs
from ai_tutor.common.logs import log_event
from ai_tutor.common.path_redaction import redact_path
from ai_tutor.common.profile import Profile
from ai_tutor.common.telemetry import TurnLog
from ai_tutor.telemetry import hooks, http_policy, recorder, registry, runtime
from ai_tutor.telemetry.config import DEVICE_FILE, TelemetrySettings
from ai_tutor.telemetry.hub import Hub
from ai_tutor.telemetry.pricing import Pricing
from ai_tutor.telemetry.queries import Analytics
from ai_tutor.telemetry.recorder import TelemetryTurnLog

logger = logging.getLogger("ai_tutor.telemetry")


class Telemetry:
    def __init__(
        self, settings: TelemetrySettings, hub: Hub, packaged: bool, *, device_id: str,
        tutor_db: Path, log_dir: Path,
    ) -> None:
        self.settings = settings
        self.hub = hub
        self.packaged = packaged
        self.device_id = device_id
        self.tutor_db = tutor_db
        self.log_dir = log_dir
        self.app_version = app_version(packaged)
        self.started_at = time.monotonic()
        self.sync: Any = None  # ai_tutor.sync.SyncWorker, set by sync.start()

    def analytics(self) -> Analytics:
        """Made per request so a changed pricing.toml applies at once."""
        shipped = self.settings.pricing_file or None
        return Analytics(self.hub.directory, Pricing.load(shipped), self.settings.shadow_model)

    def wrap(self, turn_log: TurnLog) -> TelemetryTurnLog:
        return TelemetryTurnLog(turn_log, self.hub, self.settings)

    def stop(self) -> None:
        log_event(
            logger, "app.stopped", "tutor-api stopped",
            uptime_s=round(time.monotonic() - self.started_at),
            dropped_events=sum(self.hub.stats.dropped.values()),
        )
        self.hub.stop()
        hooks.release_failures()
        recorder.forget_all()
        runtime.state.enabled = False
        runtime.state.hub = None
        runtime.state.settings = None
        runtime.state.extras.pop("telemetry", None)
        runtime.state.extras.pop("device_id", None)
        runtime.state.extras.pop("purge", None)
        if not runtime.state.strict:
            registry.uninstall()


def start(
    profile: Profile, logging_settings: LoggingSettings, tutor_db: Path, log_dir: Path, *, packaged: bool
) -> Telemetry | None:
    settings = TelemetrySettings.of(profile, packaged)
    if not settings.enabled:
        return None
    from ai_tutor.telemetry import privacy, purge
    from ai_tutor.telemetry.retention import run_janitor  # after the switch: nothing loads when off

    directory = settings.directory(tutor_db)
    if packaged and not privacy.cleanup_installed(directory, log_dir):
        logger.warning("text from an earlier version could not be removed yet; nothing will be uploaded until it is")
    device = load_device_id(directory)
    hub = Hub(settings, directory, janitor=run_janitor)
    hub.purge = purge.PurgeState(directory, log_dir)
    runtime.state.extras["purge"] = hub.purge
    runtime.state.settings = settings
    runtime.state.hub = hub
    runtime.state.extras["device_id"] = device
    runtime.state.enabled = True
    registry.install()
    http_policy.configure(http_policy.HttpPolicy(
        logging_settings.slow_ms,
        tuple(part.strip() for part in logging_settings.quiet_routes.split(",") if part.strip()),
    ))
    http_policy.reset_unmatched()
    hub.start()
    telemetry = Telemetry(settings, hub, packaged, device_id=device, tutor_db=tutor_db, log_dir=log_dir)
    log_event(
        logger, "telemetry.started", "Telemetry is on", trace_capture=settings.trace_capture,
        dir=redact_path(directory),
    )
    return telemetry


def load_device_id(directory: Path) -> str:
    """The install's id: kept beside tutor.db so it survives restarts. If the file cannot be
    read or written, an id for this run only (nothing then links two runs, which is honest)."""
    path = directory / DEVICE_FILE
    try:
        text = path.read_text(encoding="utf-8").strip()
        return str(uuid.UUID(text))
    except (OSError, ValueError):
        pass
    fresh = str(uuid.uuid4())
    try:
        directory.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(fresh, encoding="utf-8")
        temporary.replace(path)
    except OSError:
        logger.debug("device id not saved", exc_info=True)
    return fresh


__all__ = ["Telemetry", "load_device_id", "logs", "start"]
