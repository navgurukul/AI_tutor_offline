"""Per-user automatic update preference, check/download orchestration, and schedule."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import aitutor_downloader as downloader
import aitutor_update_engine as engine
import aitutor_updates as updates


def _safe_json(path: Path) -> dict[str, object]:
    try:
        info = path.lstat()
        if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400 or not path.is_file():
            raise ValueError("update state path is not a regular file")
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"update state cannot be read: {error}") from error
    if not isinstance(value, dict):
        raise ValueError("update state must be an object")
    return value


def _atomic_json(path: Path, value: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("update state path must not be a symlink")
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise ValueError("update state path became a symlink")
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def automatic_updates_enabled(path: Path) -> bool:
    """A missing preference means ON; malformed state fails closed for automation."""
    value = _safe_json(path)
    if not value:
        return True
    if set(value) != {"schema", "automatic_enabled"} or value.get("schema") != 1 or type(value.get("automatic_enabled")) is not bool:
        raise ValueError("automatic update preference is malformed")
    return value["automatic_enabled"]


def set_automatic_updates(path: Path, enabled: bool) -> bool:
    if type(enabled) is not bool:
        raise ValueError("automatic_enabled must be a boolean")
    _atomic_json(path, {"schema": 1, "automatic_enabled": enabled})
    return enabled


def read_status(path: Path) -> dict[str, object]:
    return _safe_json(path)


def _runtime_identity(app_root: Path, launcher_settings: dict[str, object]) -> tuple[str, dict[str, object]]:
    metadata = json.loads((app_root / "config" / "build.json").read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError("build metadata is malformed")
    identity = {
        "app_version": metadata.get("app_version"),
        "update_channel": launcher_settings.get("update_channel", "all"),
        "install_variant": launcher_settings.get("install_variant", "online"),
        "platform": "windows" if os.name == "nt" else "macos",
        "architecture": "x86_64" if os.name == "nt" else updates.detect_platform().architecture,
    }
    return str(identity["app_version"]), identity


def check_and_download(*, app_root: Path, data_dir: Path, settings: dict[str, object],
                       status_path: Path, download: bool, automatic: bool = False,
                       cancel_download: Callable[[], bool] | None = None) -> dict[str, object]:
    """Check a signed release and optionally resume/download its verified package."""
    now = datetime.now(timezone.utc).isoformat()
    try:
        version, identity = _runtime_identity(app_root, settings)
        installation_id = engine.load_or_create_installation_id(data_dir)
        device_id = engine.load_device_policy_installation_id(data_dir)
        result = updates.check_for_update(
            version, endpoint=(str(settings.get("update_url", "")) or None),
            build_identity=identity, installation_id=installation_id,
            device_installation_id=device_id,
            channel=str(identity["update_channel"]), variant=str(identity["install_variant"]),
        )
        response: dict[str, object] = {"checked_at": now, "automatic": automatic,
                                       "status": result.status.value, "message": result.message or ""}
        if result.envelope is not None:
            response["version"] = result.envelope.version
        if download and result.status == updates.CheckStatus.UPDATE_AVAILABLE:
            trust = updates.production_release_trust_store()
            if trust is None:
                response.update(status="trust_not_configured", message="Production release trust is not configured; no package was downloaded.")
            else:
                package = downloader.download_authorized_update(
                    result, destination_dir=downloader.default_update_cache(data_dir),
                    release_trust_store=trust, expected_channel=str(identity["update_channel"]),
                    expected_platform=str(identity["platform"]),
                    expected_architecture=str(identity["architecture"]),
                    installation_id=installation_id,
                    cancelled=cancel_download if automatic else None,
                )
                response.update(status=package.status.value, message=package.message or "")
                if package.path is not None:
                    response["staged_version"] = result.envelope.version if result.envelope else ""
        _atomic_json(status_path, {"schema": 1, **response})
        return response
    except Exception as error:
        response = {"checked_at": now, "automatic": automatic, "status": "error",
                    "message": f"{type(error).__name__}: {error}"}
        _atomic_json(status_path, {"schema": 1, **response})
        return response


class UpdateWorker:
    """Checks immediately, every six hours, or 15 minutes after a failed check."""

    def __init__(self, *, app_root: Path, data_dir: Path, settings: dict[str, object],
                 preference_path: Path, status_path: Path,
                 check: Callable[..., dict[str, object]] = check_and_download) -> None:
        self.app_root, self.data_dir, self.settings = app_root, data_dir, settings
        self.preference_path, self.status_path, self.check = preference_path, status_path, check
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="mitra-update-check", daemon=True)

    def start(self) -> None:
        if not self.thread.is_alive():
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=2)

    def _run(self) -> None:
        delay = 0.0
        while not self.stop_event.wait(delay):
            try:
                if automatic_updates_enabled(self.preference_path):
                    result = self.check(app_root=self.app_root, data_dir=self.data_dir,
                                        settings=self.settings, status_path=self.status_path,
                                        download=True, automatic=True,
                                        cancel_download=self._automatic_download_cancelled)
                    delay = 6 * 60 * 60 if result.get("status") in {
                        "up_to_date", "downloaded", "already_verified", "paused",
                        "outside_rollout", "updates_disabled", "policy_mismatch", "cancelled",
                    } else 15 * 60
                else:
                    delay = 6 * 60 * 60
            except Exception:
                delay = 15 * 60

    def _automatic_download_cancelled(self) -> bool:
        try:
            return not automatic_updates_enabled(self.preference_path)
        except (OSError, ValueError):
            # Malformed or inaccessible preferences fail closed for automation.
            return True
