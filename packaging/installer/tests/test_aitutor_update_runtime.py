from __future__ import annotations

import json
from pathlib import Path

import pytest

from aitutor_update_runtime import UpdateWorker, automatic_updates_enabled, check_and_download, set_automatic_updates


def test_automatic_updates_default_on_and_persist_device_preference(tmp_path: Path) -> None:
    preference = tmp_path / "config" / "update-preferences.json"
    assert automatic_updates_enabled(preference) is True
    assert set_automatic_updates(preference, False) is False
    assert automatic_updates_enabled(preference) is False
    assert set_automatic_updates(preference, True) is True
    assert automatic_updates_enabled(preference) is True
    assert json.loads(preference.read_text(encoding="utf-8")) == {
        "schema": 1,
        "automatic_enabled": True,
    }


def test_malformed_preference_fails_closed_for_automatic_worker(tmp_path: Path) -> None:
    preference = tmp_path / "update-preferences.json"
    preference.write_text('{"schema":1,"automatic_enabled":"yes"}', encoding="utf-8")
    with pytest.raises(ValueError, match="malformed"):
        automatic_updates_enabled(preference)


def test_check_remains_fail_closed_without_pinned_production_key(tmp_path: Path) -> None:
    app = tmp_path / "app"
    data = tmp_path / "data"
    (app / "config").mkdir(parents=True)
    (app / "config" / "build.json").write_text(
        json.dumps({"app_version": "1.0.0"}), encoding="utf-8"
    )
    status = data / "config" / "update-status.json"
    result = check_and_download(
        app_root=app,
        data_dir=data,
        settings={"update_channel": "all", "install_variant": "online"},
        status_path=status,
        download=True,
    )
    assert result["status"] == "trust_not_configured"
    assert "no production release trust key" in str(result["message"])
    assert json.loads(status.read_text(encoding="utf-8"))["status"] == "trust_not_configured"


def test_manual_action_is_independent_of_automatic_preference(tmp_path: Path) -> None:
    preference = tmp_path / "update-preferences.json"
    set_automatic_updates(preference, False)
    app = tmp_path / "app"
    (app / "config").mkdir(parents=True)
    (app / "config" / "build.json").write_text(
        json.dumps({"app_version": "1.0.0"}), encoding="utf-8"
    )
    result = check_and_download(
        app_root=app,
        data_dir=tmp_path / "data",
        settings={"update_channel": "all", "install_variant": "online"},
        status_path=tmp_path / "data" / "status.json",
        download=True,
        automatic=False,
    )
    assert result["automatic"] is False
    assert result["status"] == "trust_not_configured"


def test_preference_symlink_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "target.json"
    target.write_text('{"schema":1,"automatic_enabled":false}', encoding="utf-8")
    link = tmp_path / "update-preferences.json"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(ValueError, match="regular file"):
        automatic_updates_enabled(link)


@pytest.mark.parametrize("status", [
    "endpoint_missing", "invalid_manifest", "invalid_signature", "unknown_signing_key",
    "revoked_signing_key", "unsupported_platform", "disk_full", "network_error", "error",
])
def test_worker_retries_every_failed_check_after_fifteen_minutes(tmp_path: Path, status: str) -> None:
    worker = UpdateWorker(
        app_root=tmp_path / "app", data_dir=tmp_path / "data", settings={},
        preference_path=tmp_path / "preferences.json", status_path=tmp_path / "status.json",
        check=lambda **_kwargs: {"status": status},
    )
    waits: list[float] = []

    def wait(delay: float) -> bool:
        waits.append(delay)
        return len(waits) == 2

    worker.stop_event.wait = wait  # type: ignore[method-assign]
    worker._run()
    assert waits == [0.0, 15 * 60]


@pytest.mark.parametrize("status", [
    "up_to_date", "downloaded", "already_verified", "paused", "outside_rollout",
    "updates_disabled", "policy_mismatch", "cancelled",
])
def test_worker_waits_six_hours_after_success_or_deferred_check(tmp_path: Path, status: str) -> None:
    worker = UpdateWorker(
        app_root=tmp_path / "app", data_dir=tmp_path / "data", settings={},
        preference_path=tmp_path / "preferences.json", status_path=tmp_path / "status.json",
        check=lambda **_kwargs: {"status": status},
    )
    waits: list[float] = []

    def wait(delay: float) -> bool:
        waits.append(delay)
        return len(waits) == 2

    worker.stop_event.wait = wait  # type: ignore[method-assign]
    worker._run()
    assert waits == [0.0, 6 * 60 * 60]
