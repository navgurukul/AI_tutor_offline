from __future__ import annotations

import json
import threading
import uuid
import sys
import multiprocessing
import os
import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))

from aitutor_updates import ManifestError
from aitutor_update_engine import (
    UpdatePolicy,
    UpdateSchedule,
    evaluate_policy,
    load_or_create_installation_id,
    load_device_policy_installation_id,
    next_check_after_failure,
    rollout_bucket,
    read_update_state,
    write_update_state,
    UpdateTransaction, write_transaction, read_transaction, create_backup,
    restore_backup, inspect_supervisor_recovery,
    transition_transaction,
    installation_lock,
)
from aitutor_install import initialize_installation_identity


def _hold_lock(app_root: str, install_id: str, ready, release) -> None:
    from pathlib import Path
    from aitutor_update_engine import installation_lock
    with installation_lock(Path(app_root), install_id):
        ready.set(); release.wait(10)


def _try_lock(app_root: str, install_id: str, output) -> None:
    from pathlib import Path
    from aitutor_update_engine import installation_lock
    try:
        with installation_lock(Path(app_root), install_id): output.put("acquired")
    except Exception:
        output.put("blocked")


def _die_with_lock(app_root: str, install_id: str, ready, release) -> None:
    from pathlib import Path
    from aitutor_update_engine import installation_lock
    with installation_lock(Path(app_root), install_id):
        ready.set()
        release.wait(10)
        os._exit(17)


def test_multiprocess_lock_contention_release_and_independent_ids(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("spawn")
    first_root = tmp_path / "first" / "install"; other_root = tmp_path / "second" / "install"
    first_root.parent.mkdir(); other_root.parent.mkdir()
    first_id = initialize_installation_identity(first_root).installation_id
    other_id = initialize_installation_identity(other_root).installation_id
    ready, release, output = ctx.Event(), ctx.Event(), ctx.Queue()
    first = ctx.Process(target=_hold_lock, args=(str(first_root), first_id, ready, release)); first.start()
    assert ready.wait(5)
    blocked = ctx.Process(target=_try_lock, args=(str(first_root), first_id, output)); blocked.start(); blocked.join(5)
    assert output.get(timeout=2) == "blocked"
    independent = ctx.Process(target=_try_lock, args=(str(other_root), other_id, output)); independent.start(); independent.join(5)
    assert output.get(timeout=2) == "acquired"
    release.set(); first.join(5); assert first.exitcode == 0
    after = ctx.Process(target=_try_lock, args=(str(first_root), first_id, output)); after.start(); after.join(5)
    assert output.get(timeout=2) == "acquired"


def test_recovery_lock_failure_does_not_mutate_anything(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("spawn")
    app = tmp_path / "app"; backup = tmp_path / "backup"; txpath = tmp_path / "tx.json"; install_id = _app(app)
    create_backup(app, backup, ("launcher/aitutor_launcher.py",)); tx = _transaction("rollback_required", install_id); write_transaction(txpath, tx)
    original_tx = txpath.read_bytes(); original_app = (app / "launcher/aitutor_launcher.py").read_bytes()
    ready, release, output = ctx.Event(), ctx.Event(), ctx.Queue()
    first = ctx.Process(target=_hold_lock, args=(str(app), tx.installation_id, ready, release)); first.start(); assert ready.wait(5)
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=tx.installation_id) == "recovery_required"
    assert txpath.read_bytes() == original_tx and (app / "launcher/aitutor_launcher.py").read_bytes() == original_app
    release.set(); first.join(5)


def test_abnormal_owner_termination_releases_lock(tmp_path: Path) -> None:
    ctx = multiprocessing.get_context("spawn"); app = tmp_path / "install"; install_id = initialize_installation_identity(app).installation_id
    ready, release, output = ctx.Event(), ctx.Event(), ctx.Queue()
    owner = ctx.Process(target=_die_with_lock, args=(str(app), install_id, ready, release)); owner.start(); assert ready.wait(5)
    # It remains locked while the owning process is alive.
    contender = ctx.Process(target=_try_lock, args=(str(app), install_id, output)); contender.start(); contender.join(5)
    assert output.get(timeout=2) == "blocked"
    release.set()
    owner.join(5); assert owner.exitcode == 17
    after = ctx.Process(target=_try_lock, args=(str(app), install_id, output)); after.start(); after.join(5)
    assert output.get(timeout=2) == "acquired"


@pytest.mark.parametrize("crash_point", ["after_progress", "after_first_file", "before_terminal"])
def test_rollback_crash_points_resume_idempotently(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, crash_point: str) -> None:
    import aitutor_update_engine as engine
    app = tmp_path / "app"; backup = tmp_path / "backup"; txpath = tmp_path / "tx.json"
    files = ("launcher/aitutor_launcher.py", "launcher/aitutor_updates.py")
    install_id = initialize_installation_identity(app).installation_id
    for rel in files:
        path = app / rel; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(("old-" + rel).encode())
    student = app / "data/chats.json"; student.parent.mkdir(); student.write_text("preserve")
    create_backup(app, backup, files)
    for rel in files: (app / rel).write_bytes(b"new")
    tx = _transaction("rollback_required", install_id); write_transaction(txpath, tx)
    real_restore, real_write = engine.restore_backup, engine.write_transaction
    def crash_restore(root, snapshot):
        verified = engine._load_backup(snapshot)
        for i, (rel, data, _) in enumerate(verified):
            target = root / rel; target.write_bytes(data)
            if crash_point == "after_first_file" and i == 0: raise OSError("simulated process interruption")
        if crash_point == "before_terminal": raise OSError("simulated process interruption")
    def crash_write(path, record):
        real_write(path, record)
        if crash_point == "after_progress" and record.state == "rollback_in_progress": raise OSError("simulated process interruption")
        if crash_point == "before_terminal" and record.state == "rolled_back":
            # Model crash at publication boundary by leaving durable rollback_in_progress.
            real_write(path, tx.__class__(record.installation_id, record.release_id, record.previous_version, record.target_version, record.package_sha256, "rollback_in_progress", record.transaction_id, "active", record.owner_epoch))
            raise OSError("simulated process interruption")
    monkeypatch.setattr(engine, "write_transaction", crash_write)
    if crash_point != "after_progress": monkeypatch.setattr(engine, "restore_backup", crash_restore)
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=tx.installation_id) == "recovery_required"
    monkeypatch.setattr(engine, "write_transaction", real_write); monkeypatch.setattr(engine, "restore_backup", real_restore)
    current = read_transaction(txpath)
    if current.state == "recovery_required":
        current = transition_transaction(current, "rollback_required"); write_transaction(txpath, current)
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=tx.installation_id) == "rolled_back"
    restored = read_transaction(txpath); assert restored.transaction_id == tx.transaction_id and restored.owner_epoch == tx.owner_epoch
    for rel, data, digest in engine._load_backup(backup):
        assert hashlib.sha256((app / rel).read_bytes()).hexdigest() == digest
    assert student.read_text() == "preserve"
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=tx.installation_id) == "none"


def _transaction(state: str = "backup_created", installation_id: str | None = None) -> UpdateTransaction:
    return UpdateTransaction(installation_id or str(uuid.uuid4()), "release-a", "1.0.0", "1.1.0", "a" * 64, state)


def _app(root: Path) -> str:
    identity = initialize_installation_identity(root)
    path = root / "launcher" / "aitutor_launcher.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"old app")
    return identity.installation_id


def test_snapshot_restore_integrity_and_student_data_preservation(tmp_path: Path) -> None:
    app = tmp_path / "app"; backup = tmp_path / "backup"; _app(app)
    student = app / "data" / "chats.json"; student.parent.mkdir(); student.write_text("keep")
    create_backup(app, backup, ("launcher/aitutor_launcher.py",))
    (app / "launcher/aitutor_launcher.py").write_bytes(b"new app")
    restore_backup(app, backup)
    assert (app / "launcher/aitutor_launcher.py").read_bytes() == b"old app"
    assert student.read_text() == "keep"


@pytest.mark.parametrize("damage", ["hash", "size", "metadata", "missing", "unexpected"])
def test_snapshot_tampering_is_rejected(tmp_path: Path, damage: str) -> None:
    app = tmp_path / "app"; backup = tmp_path / "backup"; _app(app)
    create_backup(app, backup, ("launcher/aitutor_launcher.py",))
    metadata_path = backup / "backup.json"
    value = json.loads(metadata_path.read_text())
    if damage == "hash": value["files"]["launcher/aitutor_launcher.py"]["sha256"] = "0" * 64
    elif damage == "size": value["files"]["launcher/aitutor_launcher.py"]["size"] += 1
    elif damage == "metadata": value["schema"] = 2
    elif damage == "missing": (backup / "launcher/aitutor_launcher.py").unlink()
    elif damage == "unexpected": (backup / "launcher" / "extra").write_text("extra")
    metadata_path.write_text(json.dumps(value))
    with pytest.raises(ManifestError): restore_backup(app, backup)


def test_recovery_persists_rollback_order_and_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "app"; backup = tmp_path / "backup"; txpath = tmp_path / "tx.json"; install_id = _app(app)
    create_backup(app, backup, ("launcher/aitutor_launcher.py",))
    (app / "launcher/aitutor_launcher.py").write_bytes(b"new")
    write_transaction(txpath, _transaction("rollback_required", install_id))
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=read_transaction(txpath).installation_id) == "rolled_back"
    assert read_transaction(txpath).state == "rolled_back"
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=read_transaction(txpath).installation_id) == "none"


def test_recovery_failure_is_durable_and_preserves_transaction(tmp_path: Path) -> None:
    app = tmp_path / "app"; backup = tmp_path / "backup"; txpath = tmp_path / "tx.json"; install_id = _app(app)
    create_backup(app, backup, ("launcher/aitutor_launcher.py",))
    write_transaction(txpath, _transaction("rollback_required", install_id))
    (backup / "launcher/aitutor_launcher.py").unlink()
    assert inspect_supervisor_recovery(txpath, app, backup, installation_id=read_transaction(txpath).installation_id) == "recovery_required"
    record = read_transaction(txpath)
    assert record.state == "recovery_required" and record.release_id == "release-a"


def test_ambiguous_recovery_is_persisted_and_corrupt_record_is_preserved(tmp_path: Path) -> None:
    app = tmp_path / "app"; install_id = initialize_installation_identity(app).installation_id
    path = tmp_path / "tx.json"; tx = _transaction("installation_in_progress", install_id)
    write_transaction(path, tx)
    assert inspect_supervisor_recovery(path, app, tmp_path / "backup", installation_id=tx.installation_id) == "recovery_required"
    assert read_transaction(path).state == "recovery_required"
    path.write_text("{bad", encoding="utf-8")
    assert inspect_supervisor_recovery(path, app, tmp_path / "backup", installation_id=tx.installation_id) == "recovery_required"
    assert path.read_text() == "{bad"


def test_recovery_required_persistence_failure_retains_prior_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import aitutor_update_engine as engine
    app = tmp_path / "app"; install_id = initialize_installation_identity(app).installation_id
    path = tmp_path / "tx.json"; tx = _transaction("installation_in_progress", install_id); write_transaction(path, tx)
    original = path.read_bytes()
    monkeypatch.setattr(engine, "write_transaction", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(ManifestError, match="persisting recovery_required failed"):
        inspect_supervisor_recovery(path, app, tmp_path / "backup", installation_id=tx.installation_id)
    assert path.read_bytes() == original


def test_crash_after_rollback_progress_resumes_after_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import aitutor_update_engine as engine
    app = tmp_path / "app"; backup = tmp_path / "backup"; path = tmp_path / "tx.json"; install_id = _app(app)
    create_backup(app, backup, ("launcher/aitutor_launcher.py",)); (app / "launcher/aitutor_launcher.py").write_bytes(b"new")
    write_transaction(path, _transaction("rollback_required", install_id))
    real_restore = engine.restore_backup
    monkeypatch.setattr(engine, "restore_backup", lambda *_: (_ for _ in ()).throw(OSError("crash")))
    assert inspect_supervisor_recovery(path, app, backup, installation_id=read_transaction(path).installation_id) == "recovery_required"
    assert read_transaction(path).state == "recovery_required"
    monkeypatch.setattr(engine, "restore_backup", real_restore)
    # recovery_required is ambiguous and must be explicitly marked rollback-safe to resume.
    tx = transition_transaction(read_transaction(path), "rollback_required"); write_transaction(path, tx)
    assert inspect_supervisor_recovery(path, app, backup, installation_id=read_transaction(path).installation_id) == "rolled_back"


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_backup_rejects_unsafe_links(tmp_path: Path, link_kind: str) -> None:
    app = tmp_path / "app"; backup = tmp_path / "backup"; _app(app)
    file = app / "launcher/aitutor_launcher.py"; target = tmp_path / "target"; target.write_bytes(b"external")
    file.unlink()
    if link_kind == "symlink":
        try:
            file.symlink_to(target)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                pytest.skip("Windows symlink creation requires a privilege unavailable to this standard account")
            raise
    else:
        import os
        os.link(target, file)
    with pytest.raises(ManifestError): create_backup(app, backup, ("launcher/aitutor_launcher.py",))


def test_interrupted_backup_is_rejected_without_touching_student_data(tmp_path: Path) -> None:
    app = tmp_path / "app"; backup = tmp_path / "backup"; _app(app)
    student = app / "profiles/p.json"; student.parent.mkdir(); student.write_text("profile")
    backup.mkdir(); (backup / "launcher").mkdir(); (backup / "launcher/partial").write_text("partial")
    with pytest.raises(ManifestError): create_backup(app, backup, ("launcher/aitutor_launcher.py",)) if (backup / "backup.json").exists() else restore_backup(app, backup)
    assert student.read_text() == "profile"


def _policy(**changes: object) -> UpdatePolicy:
    fields: dict[str, object] = {
        "release_id": "release-2026-11",
        "version": "1.2.0",
        "platform": "macos",
        "architecture": "arm64",
        "variant": "standard",
        "channel": "all",
        "rollout_percent": 100,
        "paused": False,
        "required": False,
        "min_supported_version": "1.0.0",
    }
    fields.update(changes)
    return UpdatePolicy(**fields)  # type: ignore[arg-type]


def test_installation_id_is_stable_and_concurrent_initialization_converges(tmp_path: Path) -> None:
    results: list[str] = []
    barrier = threading.Barrier(8)

    def initialize() -> None:
        barrier.wait()
        results.append(load_or_create_installation_id(tmp_path))

    threads = [threading.Thread(target=initialize) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(results)) == 1
    assert str(uuid.UUID(results[0])) == results[0]
    assert load_or_create_installation_id(tmp_path) == results[0]


def test_installation_id_rejects_symlink_and_corrupt_existing_value(tmp_path: Path) -> None:
    path = tmp_path / "config" / "update-installation-id"
    path.parent.mkdir()
    path.write_text("not-a-uuid\n", encoding="ascii")
    with pytest.raises(ManifestError):
        load_or_create_installation_id(tmp_path)
    path.unlink()
    target = tmp_path / "id-target"
    target.write_text(str(uuid.uuid4()), encoding="ascii")
    try:
        path.symlink_to(target)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires a privilege unavailable to this standard account")
        raise
    with pytest.raises(ManifestError):
        load_or_create_installation_id(tmp_path)


def test_new_device_policy_id_is_the_canonical_update_uuid(tmp_path: Path) -> None:
    canonical_id = load_or_create_installation_id(tmp_path)
    assert load_device_policy_installation_id(tmp_path) == canonical_id
    assert load_device_policy_installation_id(tmp_path) == canonical_id


def test_legacy_enrollment_id_is_preserved_for_device_opt_out_lookup(tmp_path: Path) -> None:
    legacy_id = "a" * 32
    online_path = tmp_path / "config" / "online.json"
    online_path.parent.mkdir(parents=True)
    online_path.write_text(json.dumps({"install_id": legacy_id, "token": "existing-token"}),
                           encoding="utf-8")
    canonical_id = load_or_create_installation_id(tmp_path)

    assert load_device_policy_installation_id(tmp_path) == legacy_id
    assert load_or_create_installation_id(tmp_path) == canonical_id
    assert json.loads(online_path.read_text(encoding="utf-8")) == {
        "install_id": legacy_id, "token": "existing-token",
    }
    assert legacy_id != canonical_id


def test_malformed_legacy_enrollment_identity_fails_closed(tmp_path: Path) -> None:
    online_path = tmp_path / "config" / "online.json"
    online_path.parent.mkdir(parents=True)
    online_path.write_text(json.dumps({"install_id": "bad id", "token": "keep-me"}),
                           encoding="utf-8")
    with pytest.raises(ManifestError, match="existing enrollment identity is malformed"):
        load_device_policy_installation_id(tmp_path)


def test_existing_token_without_device_identity_is_not_migrated_implicitly(tmp_path: Path) -> None:
    online_path = tmp_path / "config" / "online.json"
    online_path.parent.mkdir(parents=True)
    existing = {"token": "keep-this-token", "label": "old-device"}
    online_path.write_text(json.dumps(existing), encoding="utf-8")

    with pytest.raises(ManifestError, match="existing enrollment token has no device identity"):
        load_device_policy_installation_id(tmp_path)
    assert json.loads(online_path.read_text(encoding="utf-8")) == existing


def test_rollout_is_deterministic_without_gateway_or_token() -> None:
    device = "d3b07384-d113-4ec4-b86a-35e24c9fb6a1"
    assert rollout_bucket(device, "release-a") == rollout_bucket(device, "release-a")
    assert rollout_bucket(device, "release-a") != rollout_bucket(device, "release-b")


@pytest.mark.parametrize(
    ("changes", "settings", "eligible", "reason"),
    [
        ({"paused": True}, {}, False, "paused"),
        ({}, {"global_enabled": False}, False, "globally_disabled"),
        ({}, {"device_enabled": False}, False, "device_disabled"),
        ({"platform": "windows"}, {}, False, "target_mismatch"),
        ({"channel": "pilot"}, {}, False, "channel_mismatch"),
        ({"rollout_percent": 0}, {}, False, "outside_rollout"),
        ({"required": True}, {}, True, "rollout"),
    ],
)
def test_policy_switches_target_channel_rollout_and_required(
    changes: dict[str, object], settings: dict[str, object], eligible: bool, reason: str
) -> None:
    decision = evaluate_policy(
        _policy(**changes), installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        current_version="1.0.0", platform="macos", architecture="arm64", variant="standard",
        channel="all", global_enabled=settings.get("global_enabled", True),
        device_enabled=settings.get("device_enabled", True),
    )
    assert decision.eligible is eligible
    assert decision.reason == reason
    assert decision.required is (eligible and bool(changes.get("required", False)))


def test_required_policy_does_not_imply_blocking_before_download() -> None:
    decision = evaluate_policy(
        _policy(required=True, min_supported_version="1.1.0"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1", current_version="1.0.0",
        platform="macos", architecture="arm64", variant="standard", channel="all",
        global_enabled=True, device_enabled=True,
    )
    assert decision.eligible and decision.required
    # The policy result only marks the candidate required; download verification is a separate gate.


def test_retry_schedule_is_fifteen_minutes_and_capped_at_three() -> None:
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    schedule = next_check_after_failure(now, UpdateSchedule(None, 2))
    assert schedule.next_check_at == "2026-12-22T00:15:00+00:00"
    assert schedule.retry_count == 3
    assert next_check_after_failure(now, schedule).retry_count == 3


def test_scheduler_state_is_atomic_and_corrupt_state_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "updates" / "state.json"
    write_update_state(path, {"retry_count": {"1.2.0": 2}, "skipped_versions": ["1.1.0"]})
    assert read_update_state(path)["retry_count"] == {"1.2.0": 2}
    path.write_text("{truncated", encoding="utf-8")
    with pytest.raises(ManifestError):
        read_update_state(path)
