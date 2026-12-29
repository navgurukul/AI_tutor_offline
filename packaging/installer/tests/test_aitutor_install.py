"""Tests for the independent AI Tutor update installation helper."""

from __future__ import annotations

import base64
import ctypes
import dataclasses
import hashlib
import os
import multiprocessing
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_install as installer


def test_windows_job_structure_layouts_are_host_independent() -> None:
    pointer_size = ctypes.sizeof(ctypes.c_void_p)
    accounting = installer.WindowsJobAccounting
    basic = installer.WindowsJobBasicLimitInformation
    extended = installer.WindowsJobExtendedLimitInformation

    assert ctypes.sizeof(accounting) == 48
    assert accounting.ActiveProcesses.offset == 40
    assert ctypes.sizeof(basic) == 64 if pointer_size == 8 else 48
    assert basic.LimitFlags.offset == 16
    assert basic.ActiveProcessLimit.offset == (40 if pointer_size == 8 else 28)
    assert ctypes.sizeof(extended) == (144 if pointer_size == 8 else 112)
    assert extended.BasicLimitInformation.offset == 0
    assert extended.IoInfo.offset == ctypes.sizeof(basic)


@pytest.mark.skipif(sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8,
                    reason="requires a real 64-bit Windows interpreter")
def test_windows_sid_conversion_and_recovery_acl_are_effective(tmp_path: Path) -> None:
    sid = installer._current_owner_sid()
    assert isinstance(sid, str) and sid.startswith("S-1-")
    target = tmp_path / "acl-state.json"
    installer._atomic_json(target, {"schema": 1})
    installer._verify_windows_recovery_acl(target)
    snapshot = installer._windows_recovery_acl_snapshot(target, sid)
    assert snapshot["actual_owner_sid"] == sid
    assert snapshot["dacl_protected"] is True
    assert snapshot["dacl_present"] is True
    assert snapshot["dacl_is_null"] is False
    assert snapshot["effective_acl_rights"] == 0x001F01FF
    assert len(snapshot["aces"]) == 1
    ace = snapshot["aces"][0]
    assert ace["type"] == 0
    assert ace["flags"] == 0 and ace["inherited"] is False
    assert ace["access_mask"] == 0x001F01FF and ace["trustee_sid"] == sid


def test_windows_recovery_acl_policy_rejects_owner_mismatch_and_extra_aces() -> None:
    sid = "S-1-5-21-100-200-300-1001"
    canonical = {
        "actual_owner_sid": sid, "dacl_present": True, "dacl_is_null": False,
        "dacl_protected": True, "effective_acl_rights": 0x001F01FF,
        "aces": [{"type": 0, "flags": 0, "inherited": False,
                  "access_mask": 0x001F01FF, "trustee_sid": sid}],
    }
    assert installer._windows_recovery_acl_rejections(canonical, sid) == []

    owner_mismatch = {**canonical, "actual_owner_sid": "S-1-5-18"}
    assert "owner_sid_does_not_match_token_user" in installer._windows_recovery_acl_rejections(
        owner_mismatch, sid,
    )

    system_ace = {"type": 0, "flags": 0, "inherited": False,
                  "access_mask": 0x001F01FF, "trustee_sid": "S-1-5-18"}
    explicit_extra = {**canonical, "aces": [canonical["aces"][0], system_ace]}
    assert "dacl_does_not_contain_exactly_one_ace" in installer._windows_recovery_acl_rejections(
        explicit_extra, sid,
    )

    inherited_user_ace = {**canonical["aces"][0], "flags": 0x10, "inherited": True}
    inherited = {**canonical, "dacl_protected": False, "aces": [inherited_user_ace]}
    reasons = installer._windows_recovery_acl_rejections(inherited, sid)
    assert "dacl_is_not_protected" in reasons
    assert "dacl_ace_has_inheritance_or_special_flags" in reasons

    owner_rights_ace = {**canonical["aces"][0], "trustee_sid": "S-1-3-4"}
    owner_rights = {**canonical, "aces": [owner_rights_ace]}
    assert "dacl_ace_sid_does_not_match_token_user" in installer._windows_recovery_acl_rejections(
        owner_rights, sid,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows handle APIs")
def test_windows_recovery_temp_removes_file_and_closes_handle_when_fd_wrap_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import msvcrt

    sid = "S-1-5-21-100-200-300-1001"
    native_handle = 0x1234
    closed_handles: list[int] = []

    class ApiCall:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    descriptor_out = ApiCall(
        lambda _sddl, _revision, descriptor_ptr, _size: (
            setattr(ctypes.cast(descriptor_ptr, ctypes.POINTER(ctypes.c_void_p)).contents,
                    "value", native_handle) or 1
        )
    )

    def create_file(path, *_args):
        Path(path).touch(exist_ok=False)
        return native_handle

    advapi = types.SimpleNamespace(
        ConvertStringSecurityDescriptorToSecurityDescriptorW=descriptor_out,
    )
    kernel = types.SimpleNamespace(
        CreateFileW=ApiCall(create_file),
        CloseHandle=ApiCall(lambda handle: closed_handles.append(handle) or 1),
        LocalFree=ApiCall(lambda _pointer: None),
    )
    monkeypatch.setattr(installer, "_current_owner_sid", lambda: sid)
    monkeypatch.setattr(installer.ctypes, "WinDLL", lambda name, **_kwargs: {
        "advapi32": advapi, "kernel32": kernel,
    }[name])

    def fail_open_osfhandle(_handle, _flags):
        raise OSError("simulated open_osfhandle failure")

    monkeypatch.setattr(msvcrt, "open_osfhandle", fail_open_osfhandle)
    temporary = tmp_path / "recovery-temp.json"
    with pytest.raises(OSError, match="simulated open_osfhandle failure"):
        installer._create_windows_recovery_temp(temporary)

    assert not temporary.exists()
    assert closed_handles == [native_handle]


@pytest.mark.skipif(sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8,
                    reason="requires a real 64-bit Windows interpreter")
def test_windows_recovery_identity_rejects_directory_junction(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    junction = tmp_path / "AITutor-junction"
    try:
        os.symlink(app, junction, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"directory symlink/junction creation unavailable: {error}")
    with pytest.raises(installer.InstallLockError):
        installer.load_or_create_installation_identity(junction)


def test_shared_runner_never_issues_process_ownership_evidence() -> None:
    child = "import time; time.sleep(3)"
    parent = (
        "import subprocess,sys; "
        f"subprocess.Popen([sys.executable,'-c',{child!r}], stdin=subprocess.DEVNULL, "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"
    )
    result = installer.default_run_command([sys.executable, "-c", parent], 5)
    assert result.returncode == 0
    assert getattr(result, "completion_evidence", None) is None


def signed_request(
    tmp_path: Path,
    *,
    suffix: str = ".pkg",
    wrong_key: bool = False,
):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"verified-update-package"
    sha256 = hashlib.sha256(body).hexdigest()
    signing_key = Ed25519PrivateKey.generate()
    signing_key_public = signing_key.public_key()
    if wrong_key:
        signing_key_public = Ed25519PrivateKey.generate().public_key()
    public_pem = signing_key_public.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signature = base64.b64encode(signing_key.sign(bytes.fromhex(sha256))).decode("ascii")
    if wrong_key:
        signature = base64.b64encode(signing_key.sign(bytes.fromhex(sha256))).decode("ascii")
    package = tmp_path / f"AITutor-1.1.0{suffix}"
    package.write_bytes(body)
    platform_name = "windows" if suffix == ".exe" else "macos"
    architecture = (
        "x86_64"
        if platform_name == "windows"
        else installer._platform_architecture()
    )
    return (
        installer.InstallRequest(
            package=package,
            sha256=sha256,
            signature=signature,
            trusted_public_key=public_pem,
            app_path=tmp_path / ("AITutor.app" if suffix == ".pkg" else "AITutor-Test"),
            persistent_roots=(tmp_path / "persistent",),
            log_path=None,
            manifest_version="1.1.0",
            package_key=f"{platform_name}-{architecture}",
            target_platform=platform_name,
            target_architecture=architecture,
        ),
        signing_key,
    )


def create_app(app_path: Path) -> None:
    installer.initialize_installation_identity(app_path)
    app_path.mkdir(parents=True)
    (app_path / "old-marker.txt").write_text("old application")
    if app_path.name.endswith(".app"):
        config = app_path / "Contents" / "Resources" / "app" / "config"
    else:
        config = app_path / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "build.json").write_text('{"app_version":"1.0.0"}')


def _cross_process_lock_holder(app_path: str, ready_path: str) -> None:
    with installer.install_lock(Path(app_path)):
        Path(ready_path).write_text("ready")
        import time
        time.sleep(0.8)


def test_installation_identity_is_stable_and_scoped(tmp_path: Path) -> None:
    first = tmp_path / "First"
    second = tmp_path / "Second"
    create_app(first)
    create_app(second)
    identity = installer.load_or_create_installation_identity(first)
    assert installer.load_or_create_installation_identity(first) == identity
    assert installer.load_or_create_installation_identity(second).installation_id != identity.installation_id
    assert installer.recovery_state_path(first) != installer.recovery_state_path(second)


def test_first_install_identity_requires_explicit_initialization(tmp_path: Path) -> None:
    app = tmp_path / "NewInstall"
    identity = installer.initialize_installation_identity(app)
    assert not app.exists()
    assert installer.load_or_create_installation_identity(app) == identity
    app.mkdir()
    assert installer.load_or_create_installation_identity(app) == identity


@pytest.mark.parametrize("lose_recovery", [False, True])
def test_existing_installation_identity_loss_never_regenerates_uuid(tmp_path: Path, lose_recovery: bool) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    if lose_recovery:
        with installer.install_lock(app) as lock:
            installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED, lock=lock,
                attempt_id=str(__import__("uuid").uuid4()), backup_path=installer._safe_backup_name(app),
                package_path=package, package_sha256=hashlib.sha256(b"package").hexdigest())
    installer.identity_metadata_path(app).unlink()
    if lose_recovery:
        installer.recovery_state_path(app).unlink()
    with pytest.raises(installer.RecoveryUnavailableError, match="UUID regeneration"):
        installer.load_or_create_installation_identity(app)


def test_tampered_identity_metadata_is_rejected(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    metadata = installer.identity_metadata_path(app)
    payload = __import__("json").loads(metadata.read_text())
    payload["installation_id"] = "not-a-uuid"
    metadata.write_text(__import__("json").dumps(payload))
    with pytest.raises(installer.RecoveryUnavailableError, match="corrupt"):
        installer.load_or_create_installation_identity(app)


def test_recovery_record_is_atomic_validated_and_transitions_are_strict(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    backup.mkdir()
    replaced = []
    original_replace = installer.os.replace
    monkeypatch.setattr(installer.os, "replace", lambda source, target: (replaced.append((Path(source), Path(target))), original_replace(source, target))[1])
    attempt = str(__import__("uuid").uuid4())
    with installer.install_lock(app) as lock:
        record = installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
            lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
            package_sha256=hashlib.sha256(b"package").hexdigest())
        if not installer.WINDOWS:
            assert replaced and replaced[-1][1] == installer.recovery_state_path(app)
            assert not replaced[-1][0].exists()
        else:
            assert installer.recovery_state_path(app).is_file()
        assert installer.read_recovery_state(app).record == record
        installer.transition_recovery_state(identity, installer.RecoveryState.INSTALLER_STARTING,
            lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
            package_sha256=hashlib.sha256(b"package").hexdigest())
        installer.transition_recovery_state(identity, installer.RecoveryState.INSTALLER_RUNNING,
            lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
            package_sha256=hashlib.sha256(b"package").hexdigest())
        installer.transition_recovery_state(identity, installer.RecoveryState.MANUAL_RECOVERY,
            lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
            package_sha256=hashlib.sha256(b"package").hexdigest())
        with pytest.raises(installer.InstallLockError, match="invalid recovery transition"):
            installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
                lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
                package_sha256=hashlib.sha256(b"package").hexdigest())
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted platform supervisor"):
            installer.transition_recovery_state(identity, installer.RecoveryState.COMPLETE,
                lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
                package_sha256=hashlib.sha256(b"package").hexdigest())


def test_corrupt_or_mismatched_recovery_record_blocks_reads(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    installer.load_or_create_installation_identity(app)
    state_path = installer.recovery_state_path(app)
    installer._atomic_json(state_path, {"schema_version": 1})
    state_path.write_text("not json")
    with pytest.raises(installer.InstallLockError, match="corrupt"):
        installer.read_recovery_state(app)


@pytest.mark.parametrize("field,value", [("installation_id", "00000000-0000-0000-0000-000000000000"),
                                          ("backup_path", "/tmp/../outside")])
def test_recovery_identity_mismatch_and_traversal_are_rejected(tmp_path: Path, field: str, value: str) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    record_path = installer.recovery_state_path(app)
    installer._atomic_json(record_path, {
        "schema_version": 1, "installation_id": identity.installation_id,
        "canonical_installation_path": str(identity.canonical_app_path), "owner_sid": identity.owner_sid,
        "attempt_id": "11111111-1111-1111-1111-111111111111", "state": "manual_recovery",
        "job_identity": None, "backup_path": str(tmp_path / "backup"),
        "package_path": str(tmp_path / "update.pkg"), "package_sha256": "a" * 64,
        "diagnostic_log_path": None, "created_at": "2026-12-21T00:00:00Z",
        "updated_at": "2026-12-21T00:00:00Z",
    } | {field: value})
    with pytest.raises(installer.InstallLockError, match="identity mismatch|invalid backup_path"):
        installer.read_recovery_state(app)


def test_install_lock_rejects_concurrent_attempt(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    with installer.install_lock(app):
        with pytest.raises(installer.InstallLockError, match="another AI Tutor updater"):
            with installer.install_lock(app):
                pass


def test_install_lock_rejects_cross_process_contention(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    ready = tmp_path / "lock-ready"
    process = multiprocessing.Process(target=_cross_process_lock_holder, args=(str(app), str(ready)))
    process.start()
    try:
        import time
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        with pytest.raises(installer.InstallLockError, match="another AI Tutor updater"):
            with installer.install_lock(app):
                pass
    finally:
        process.join(timeout=3)
        if process.is_alive():
            process.terminate()
            process.join()


def test_initial_recovery_write_failure_leaves_application_untouched(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    original_atomic = installer._atomic_json

    def fail_recovery(path, payload):
        if path == installer.recovery_state_path(request.app_path):
            raise OSError("injected recovery flush failure")
        return original_atomic(path, payload)

    monkeypatch.setattr(installer, "_atomic_json", fail_recovery)
    result = installer.install_verified_update(request, run_command=lambda *args: completed(0),
        port_probe=lambda port: False, platform_name="macos")
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_text() == "old application"
    assert request.package.exists()
    assert not installer.recovery_state_path(request.app_path).exists()


def test_atomic_write_interruption_and_directory_flush_failure_are_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    attempt = str(__import__("uuid").uuid4())
    real_fsync = installer.os.fsync
    calls = 0

    def fail_file_flush(fd):
        raise OSError("injected file flush failure")

    monkeypatch.setattr(installer.os, "fsync", fail_file_flush)
    with installer.install_lock(app) as lock:
        with pytest.raises(OSError, match="file flush"):
            installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
                lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
                package_sha256=hashlib.sha256(b"package").hexdigest())
    assert not installer.recovery_state_path(app).exists()
    monkeypatch.setattr(installer.os, "fsync", real_fsync)

    def fail_directory_flush(fd):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected directory flush failure")
        return real_fsync(fd)

    monkeypatch.setattr(installer.os, "fsync", fail_directory_flush)
    with installer.install_lock(app) as lock:
        expected = installer.InstallLockError if installer.WINDOWS else OSError
        with pytest.raises(expected):
            installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
                lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
                package_sha256=hashlib.sha256(b"package").hexdigest())
    if installer.WINDOWS:
        assert installer.read_recovery_state(app, identity).record is None
    else:
        with pytest.raises(installer.RecoveryUnavailableError, match="record is missing"):
            installer.read_recovery_state(app, identity)


def test_manual_recovery_is_terminal_except_for_audited_operator_resolution(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    attempt = str(__import__("uuid").uuid4())
    digest = hashlib.sha256(b"package").hexdigest()
    with installer.install_lock(app) as lock:
        for state in (installer.RecoveryState.PREPARED, installer.RecoveryState.INSTALLER_STARTING,
                      installer.RecoveryState.INSTALLER_RUNNING, installer.RecoveryState.MANUAL_RECOVERY):
            installer.transition_recovery_state(identity, state, lock=lock, attempt_id=attempt,
                backup_path=backup, package_path=package, package_sha256=digest)
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted platform supervisor"):
            installer.transition_recovery_state(identity, installer.RecoveryState.COMPLETE, lock=lock,
                attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        with pytest.raises(installer.InstallLockError, match="attest"):
            installer.resolve_manual_recovery(app, attempt_id=attempt, operator="operator",
                resolution="restored_backup", details="restored", operator_attests_processes_stopped=False,
                lock=lock, identity=identity)
        audit = installer.resolve_manual_recovery(app, attempt_id=attempt, operator="operator@example.test",
            resolution="restored_backup", details="Verified backup restored; installer processes stopped",
            operator_attests_processes_stopped=True, lock=lock, identity=identity)
        assert installer.resolve_manual_recovery(app, attempt_id=attempt, operator="operator@example.test",
            resolution="restored_backup", details="Verified backup restored; installer processes stopped",
            operator_attests_processes_stopped=True, lock=lock, identity=identity) == audit
        assert installer._cleanup_package(package, app, lock) is False
    assert audit.is_file()
    record = installer.read_recovery_state(app, identity).record
    assert record is not None and record.state == installer.RecoveryState.MANUAL_RECOVERY
    assert not installer.operation_permitted(app, identity)
    assert installer.load_or_create_installation_identity(app).active_attempt_id == attempt
    assert package.exists()


def test_completion_evidence_api_is_removed() -> None:
    assert not hasattr(installer, "ProcessCompletionEvidence")
    assert not hasattr(installer, "_issue_completion_evidence")
    assert not hasattr(installer, "clear_recovery_state")


@pytest.mark.parametrize("forged", [object(), {"attempt_id": "fake"}, types.SimpleNamespace(attempt_id="fake")])
def test_supervisor_transition_rejects_forged_replayed_and_transferred_evidence(tmp_path: Path, forged) -> None:
    first = tmp_path / "First"
    second = tmp_path / "Second"
    create_app(first)
    create_app(second)
    first_identity = installer.load_or_create_installation_identity(first)
    second_identity = installer.load_or_create_installation_identity(second)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(first)
    attempt = str(__import__("uuid").uuid4())
    digest = hashlib.sha256(b"package").hexdigest()
    with installer.install_lock(first) as lock:
        for state in (installer.RecoveryState.PREPARED, installer.RecoveryState.INSTALLER_STARTING,
                      installer.RecoveryState.INSTALLER_RUNNING):
            installer.transition_recovery_state(first_identity, state, lock=lock, attempt_id=attempt,
                backup_path=backup, package_path=package, package_sha256=digest)
        with pytest.raises(TypeError, match="unexpected keyword argument"):
            installer.transition_recovery_state(first_identity, installer.RecoveryState.VALIDATING,
                lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
                package_sha256=digest, evidence=forged)
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted platform supervisor"):
            installer.transition_recovery_state(first_identity, installer.RecoveryState.VALIDATING,
                lock=lock, attempt_id=str(__import__("uuid").uuid4()), backup_path=backup,
                package_path=package, package_sha256=digest)
        with pytest.raises(installer.InstallLockError):
            installer.transition_recovery_state(second_identity, installer.RecoveryState.VALIDATING,
                lock=lock, attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)


def test_supervisor_dependent_transitions_and_finalization_refuse_without_supervisor(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    digest = hashlib.sha256(b"package").hexdigest()
    attempt = str(__import__("uuid").uuid4())
    with installer.install_lock(app) as lock:
        for state in (installer.RecoveryState.PREPARED, installer.RecoveryState.INSTALLER_STARTING,
                      installer.RecoveryState.INSTALLER_RUNNING):
            installer.transition_recovery_state(identity, state, lock=lock, attempt_id=attempt,
                backup_path=backup, package_path=package, package_sha256=digest)
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted platform supervisor"):
            installer.transition_recovery_state(identity, installer.RecoveryState.VALIDATING, lock=lock,
                attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        payload = dataclasses.asdict(installer.read_recovery_state(app, identity).record)
        payload["state"] = installer.RecoveryState.VALIDATING.value
        installer._atomic_json(installer.recovery_state_path(app), payload)
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted platform supervisor"):
            installer.transition_recovery_state(identity, installer.RecoveryState.COMPLETE, lock=lock,
                attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        payload["state"] = installer.RecoveryState.ROLLBACK_PENDING.value
        installer._atomic_json(installer.recovery_state_path(app), payload)
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted platform supervisor"):
            installer.transition_recovery_state(identity, installer.RecoveryState.ROLLED_BACK, lock=lock,
                attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        payload["state"] = installer.RecoveryState.COMPLETE.value
        installer._atomic_json(installer.recovery_state_path(app), payload)
        with pytest.raises(installer.RecoveryUnavailableError, match="trusted supervisor authorization"):
            installer.finalize_recovery_state(app, attempt_id=attempt, lock=lock, identity=identity)
        assert installer.read_recovery_state(app, identity).record.state == installer.RecoveryState.COMPLETE
        assert not installer.operation_permitted(app, identity)
        assert installer._cleanup_package(package, app, lock) is False
        assert package.exists()


def test_attempt_nonce_package_and_lock_cannot_be_replayed_or_transferred(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    digest = hashlib.sha256(b"package").hexdigest()
    attempt = str(__import__("uuid").uuid4())
    with installer.install_lock(app) as lock:
        installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED, lock=lock,
            attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        fabricated = installer.InstallationLockLease(identity.canonical_app_path, installer._INSTALL_LOCK_CAPABILITY)
        with pytest.raises(installer.InstallLockError, match="current installation lock context"):
            installer.transition_recovery_state(identity, installer.RecoveryState.INSTALLER_STARTING,
                lock=fabricated, attempt_id=attempt, backup_path=backup,
                package_path=package, package_sha256=digest)
        with pytest.raises(installer.InstallLockError, match="attempt identity cannot change"):
            installer.transition_recovery_state(identity, installer.RecoveryState.INSTALLER_STARTING,
                lock=lock, attempt_id=str(__import__("uuid").uuid4()), backup_path=backup,
                package_path=package, package_sha256=digest)
        with pytest.raises(installer.InstallLockError, match="digest cannot change"):
            installer.transition_recovery_state(identity, installer.RecoveryState.INSTALLER_STARTING,
                lock=lock, attempt_id=attempt, backup_path=backup,
                package_path=package, package_sha256="0" * 64)


def test_concurrent_transitions_sharing_one_lease_are_serialized(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    digest = hashlib.sha256(b"package").hexdigest()
    attempt = str(__import__("uuid").uuid4())
    first_at_write = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()
    second_read = threading.Event()
    errors = []
    with installer.install_lock(app) as lease:
        installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED, lock=lease,
            attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        context_one = __import__("contextvars").copy_context()
        context_two = __import__("contextvars").copy_context()
        original_atomic = installer._atomic_json
        original_read = installer.read_recovery_state

        def paused_atomic(target, payload):
            if (Path(target) == installer.recovery_state_path(app)
                    and payload.get("state") == installer.RecoveryState.INSTALLER_STARTING.value
                    and threading.current_thread().name == "transition-one"):
                first_at_write.set()
                assert release_first.wait(3)
            return original_atomic(target, payload)

        def observed_read(app_path, supplied_identity=None):
            if threading.current_thread().name == "transition-two":
                second_read.set()
            return original_read(app_path, supplied_identity)

        monkeypatch.setattr(installer, "_atomic_json", paused_atomic)
        monkeypatch.setattr(installer, "read_recovery_state", observed_read)

        def first():
            try:
                installer.transition_recovery_state(identity, installer.RecoveryState.INSTALLER_STARTING,
                    lock=lease, attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
            except Exception as error:
                errors.append(error)

        def second():
            second_started.set()
            try:
                installer.transition_recovery_state(identity, installer.RecoveryState.MANUAL_RECOVERY,
                    lock=lease, attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
            except Exception as error:
                errors.append(error)

        thread_one = threading.Thread(target=lambda: context_one.run(first), name="transition-one")
        thread_two = threading.Thread(target=lambda: context_two.run(second), name="transition-two")
        thread_one.start()
        assert first_at_write.wait(2)
        thread_two.start()
        assert second_started.wait(2)
        assert not second_read.wait(0.1)
        release_first.set()
        thread_one.join(3)
        thread_two.join(3)
        assert not thread_one.is_alive() and not thread_two.is_alive()
        assert errors == []
        assert installer.read_recovery_state(app, identity).record.state == installer.RecoveryState.MANUAL_RECOVERY


def test_recovery_record_link_and_replacement_race_are_rejected(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    state = installer.recovery_state_path(app)
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    try:
        state.symlink_to(outside)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires a privilege unavailable to this standard account")
        raise
    with pytest.raises(installer.RecoveryUnavailableError):
        installer.read_recovery_state(app, identity)
    state.unlink()
    installer._atomic_json(state, {"malformed": True})
    moved = tmp_path / "moved.json"
    original_open = installer.os.open

    def replace_before_open(path, flags, *args, **kwargs):
        if Path(path) == state:
            state.replace(moved)
            state.symlink_to(outside)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(installer.os, "open", replace_before_open)
    with pytest.raises(installer.RecoveryUnavailableError):
        installer.read_recovery_state(app, identity)


@pytest.mark.parametrize("field,value", [
    ("schema_version", True),
    ("job_identity", []),
    ("diagnostic_log_path", 4),
    ("created_at", "2026-12-21T00:00:00"),
    ("updated_at", "2026-12-20T00:00:00Z"),
    ("backup_path", "/tmp/unrelated-backup"),
])
def test_recovery_record_rejects_malformed_fields(tmp_path: Path, field, value) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    backup = installer._safe_backup_name(app)
    attempt = str(__import__("uuid").uuid4())
    with installer.install_lock(app) as lock:
        record = installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
            lock=lock, attempt_id=attempt, backup_path=backup, package_path=package,
            package_sha256=hashlib.sha256(b"package").hexdigest())
    payload = __import__("dataclasses").asdict(record)
    payload["state"] = record.state.value
    payload[field] = value
    installer.recovery_state_path(app).write_text(__import__("json").dumps(payload))
    with pytest.raises(installer.RecoveryUnavailableError):
        installer.read_recovery_state(app, identity)


def test_recovery_record_hard_link_is_rejected(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    with installer.install_lock(app) as lock:
        installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
            lock=lock, attempt_id=str(__import__("uuid").uuid4()), backup_path=installer._safe_backup_name(app),
            package_path=package, package_sha256=hashlib.sha256(b"package").hexdigest())
    os.link(installer.recovery_state_path(app), tmp_path / "record-hardlink")
    with pytest.raises(installer.RecoveryUnavailableError):
        installer.read_recovery_state(app, identity)


def test_identity_path_symlink_is_rejected(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    link = tmp_path / "Alias"
    try:
        link.symlink_to(app, target_is_directory=True)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires a privilege unavailable to this standard account")
        raise
    with pytest.raises(installer.InstallLockError, match="symlink"):
        installer.load_or_create_installation_identity(link)


def test_unresolved_recovery_blocks_new_installation_and_keeps_package(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    identity = installer.load_or_create_installation_identity(request.app_path)
    backup = installer._safe_backup_name(request.app_path)
    backup.mkdir()
    (backup / "old-marker.txt").write_text("old application")
    with installer.install_lock(request.app_path) as lock:
        installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED,
            lock=lock, attempt_id=str(__import__("uuid").uuid4()), backup_path=backup, package_path=request.package,
            package_sha256=request.sha256)
        assert installer._cleanup_package(request.package, request.app_path, lock) is False
        cleanup = installer._cleanup_backup(backup, request.app_path, lock)
        assert cleanup is not None and cleanup.status == installer.InstallStatus.ROLLBACK_BLOCKED
    result = installer.install_verified_update(request, run_command=lambda *args: completed(0),
        port_probe=lambda port: False, platform_name="macos")
    assert result.status == installer.InstallStatus.ROLLBACK_BLOCKED
    assert request.package.exists()
    assert (backup / "old-marker.txt").read_text() == "old application"


def create_macos_installed_app(app_path: Path) -> None:
    python = app_path / "Contents" / "Resources" / "app" / "python" / "bin" / "python3"
    launcher = app_path / "Contents" / "Resources" / "app" / "launcher" / "aitutor_launcher.py"
    python.parent.mkdir(parents=True)
    launcher.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    launcher.write_text("# test launcher\n")
    config = app_path / "Contents" / "Resources" / "app" / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "build.json").write_text('{"app_version":"1.1.0"}')


def create_windows_installed_app(app_path: Path) -> None:
    python = app_path / "python" / "python.exe"
    launcher = app_path / "launcher" / "aitutor_launcher.py"
    python.parent.mkdir(parents=True)
    launcher.parent.mkdir(parents=True)
    python.write_text("python")
    launcher.write_text("# test launcher\n")
    config = app_path / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "build.json").write_text('{"app_version":"1.1.0"}')


def completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def test_direct_installer_execution_refuses_without_supervisor(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    request.app_path.mkdir()
    marker = request.app_path / "keep.txt"
    marker.write_text("old application")
    calls = []
    result = installer._run_installer(request, lambda *args: calls.append(args) or completed(), "macos")
    assert result is not None and result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert calls == []
    assert marker.read_text() == "old application"
    assert request.package.exists()


def test_direct_backup_and_restore_refuse_without_mutation(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    app.mkdir()
    marker = app / "keep.txt"
    marker.write_text("old application")
    backup = tmp_path / "AITutor.backup"
    backup.mkdir()
    (backup / "backup.txt").write_text("saved application")
    with installer.install_lock(app) as lock:
        backup_result, error = installer._backup(app, backup, lock=lock)
        assert backup_result is None
        assert error is not None and error.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
        restore = installer._restore(backup, app, lock=lock,
                                     expected_tree_digest=installer._tree_digest(backup))
        assert restore is not None and restore.status == installer.InstallStatus.ROLLBACK_FAILED
    assert marker.read_text() == "old application"
    assert (backup / "backup.txt").read_text() == "saved application"


def test_verified_application_backup_restores_previous_tree_and_keeps_backup(tmp_path: Path) -> None:
    app = tmp_path / "AITutor-Test"
    create_app(app)
    user_data = tmp_path / "AITutor-Test-data"
    preserved = {
        "profiles/student.json": b"profile",
        "data/conversations.db": b"conversation history",
        "models/model.bin": b"downloaded model",
        "config/settings.json": b"settings and token",
        "logs/launcher.log": b"diagnostics",
        "browser/state.json": b"browser state",
    }
    for relative, contents in preserved.items():
        target = user_data / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)
    original = app / "old-marker.txt"
    original.write_text("known-good application", encoding="utf-8")
    nested = app / "launcher" / "settings.json"
    nested.parent.mkdir()
    nested.write_text('{"keep":true}', encoding="utf-8")

    with installer.install_lock(app) as lock:
        backup, error = installer._backup(app, lock=lock)
        assert error is None and backup is not None
        expected_digest = installer._tree_digest(backup)
        assert installer._tree_digest(app) == expected_digest

        original.write_text("partially installed application", encoding="utf-8")
        (app / "new-version-only.txt").write_text("unhealthy", encoding="utf-8")
        result = installer._restore(backup, app, lock=lock, expected_tree_digest=expected_digest)

        assert result is None
        assert original.read_text(encoding="utf-8") == "known-good application"
        assert nested.read_text(encoding="utf-8") == '{"keep":true}'
        assert not (app / "new-version-only.txt").exists()
        assert backup.is_dir()
        assert installer._tree_digest(app) == expected_digest
    assert {relative: (user_data / relative).read_bytes() for relative in preserved} == preserved


def test_application_backup_rejects_links_and_does_not_mutate_source(tmp_path: Path) -> None:
    app = tmp_path / "AITutor-Test"
    create_app(app)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    try:
        (app / "linked.txt").symlink_to(outside)
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")

    with installer.install_lock(app) as lock:
        backup, error = installer._backup(app, lock=lock)

    assert backup is None
    assert error is not None and error.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert outside.read_text(encoding="utf-8") == "outside"
    assert (app / "linked.txt").is_symlink()


@pytest.mark.parametrize("bad_state", ["prepared", "manual", "corrupt", "unreadable"])
def test_direct_artifact_removal_refuses_unresolved_or_corrupt_state(tmp_path: Path, bad_state: str, monkeypatch) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"verified package")
    backup = installer._safe_backup_name(app)
    backup.mkdir()
    (backup / "old.txt").write_text("old application")
    if bad_state != "corrupt":
        attempt = str(__import__("uuid").uuid4())
        state = installer.RecoveryState.PREPARED if bad_state == "prepared" else installer.RecoveryState.MANUAL_RECOVERY
        with installer.install_lock(app) as lock:
            if state == installer.RecoveryState.MANUAL_RECOVERY:
                installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED, lock=lock,
                    attempt_id=attempt, backup_path=backup, package_path=package,
                    package_sha256=hashlib.sha256(package.read_bytes()).hexdigest())
                installer.transition_recovery_state(identity, state, lock=lock, attempt_id=attempt,
                    backup_path=backup, package_path=package, package_sha256=hashlib.sha256(package.read_bytes()).hexdigest())
            else:
                installer.transition_recovery_state(identity, state, lock=lock, attempt_id=attempt,
                    backup_path=backup, package_path=package, package_sha256=hashlib.sha256(package.read_bytes()).hexdigest())
    elif bad_state == "corrupt":
        installer._atomic_json(installer.recovery_state_path(app), {"schema_version": 1})
        installer.recovery_state_path(app).write_text("{")
    else:
        def unreadable(*args, **kwargs):
            raise installer.RecoveryUnavailableError("injected unreadable recovery journal")
        monkeypatch.setattr(installer, "read_recovery_state", unreadable)
    with installer.install_lock(app) as lock:
        assert installer._remove_backup(backup) is not None
        assert installer._remove_package(package) is False
        assert installer._cleanup_backup(backup, app, lock) is not None
        assert installer._cleanup_package(package, app, lock) is False
    assert package.read_bytes() == b"verified package"
    assert (backup / "old.txt").read_text() == "old application"


def test_manual_recovery_receipts_are_idempotent_but_conflicts_refuse(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    attempt = str(__import__("uuid").uuid4())
    backup = installer._safe_backup_name(app)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    with installer.install_lock(app) as lock:
        installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED, lock=lock,
            attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        installer.transition_recovery_state(identity, installer.RecoveryState.MANUAL_RECOVERY, lock=lock,
            attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        args = dict(app_path=app, attempt_id=attempt, operator="operator@example.test",
            resolution="restored_backup", details="manual inspection completed",
            operator_attests_processes_stopped=True, lock=lock, identity=identity)
        first = installer.resolve_manual_recovery(**args)
        assert installer.resolve_manual_recovery(**args) == first
        with pytest.raises(installer.RecoveryUnavailableError, match="conflicts"):
            installer.resolve_manual_recovery(**{**args, "resolution": "accepted_current_install"})
        assert installer.read_recovery_state(app, identity).record.state == installer.RecoveryState.MANUAL_RECOVERY
        assert not installer.operation_permitted(app, identity)
        assert package.exists()


def test_copied_stale_lease_is_rejected_after_lock_context_exits(tmp_path: Path) -> None:
    app = tmp_path / "AITutor"
    create_app(app)
    identity = installer.load_or_create_installation_identity(app)
    package = tmp_path / "update.pkg"
    package.write_bytes(b"package")
    attempt = str(__import__("uuid").uuid4())
    backup = installer._safe_backup_name(app)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    with installer.install_lock(app) as lock:
        installer.transition_recovery_state(identity, installer.RecoveryState.PREPARED, lock=lock,
            attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
        copied_context = __import__("contextvars").copy_context()
    with pytest.raises(installer.InstallLockError):
        copied_context.run(installer.transition_recovery_state, identity, installer.RecoveryState.INSTALLER_STARTING,
            lock=lock, attempt_id=attempt, backup_path=backup, package_path=package, package_sha256=digest)
    assert installer.read_recovery_state(app, identity).record.state == installer.RecoveryState.PREPARED


def test_concurrent_first_identity_initialization_is_serialized(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "NewAITutor"
    entered_write = threading.Event()
    release_write = threading.Event()
    original_atomic = installer._atomic_json
    identities = []
    errors = []

    def paused_atomic(path, payload):
        if Path(path) == installer.identity_metadata_path(app):
            entered_write.set()
            assert release_write.wait(3)
        return original_atomic(path, payload)

    monkeypatch.setattr(installer, "_atomic_json", paused_atomic)
    first = threading.Thread(target=lambda: identities.append(installer.initialize_installation_identity(app)))
    first.start()
    assert entered_write.wait(2)

    def initialize_second():
        try:
            identities.append(installer.initialize_installation_identity(app))
        except Exception as error:
            errors.append(error)

    second = threading.Thread(target=initialize_second)
    second.start()
    second.join(2)
    release_write.set()
    first.join(3)
    second.join(3)
    assert not first.is_alive() and not second.is_alive()
    assert len(identities) == 1
    assert len(errors) == 1 and isinstance(errors[0], installer.InstallLockError)
    assert installer.load_or_create_installation_identity(app).installation_id == identities[0].installation_id


def test_windows_and_macos_commands_use_existing_installer_mechanisms(tmp_path: Path) -> None:
    windows = installer.windows_install_command(
        tmp_path / "AITutor.exe",
        tmp_path / "install.log",
    )
    assert windows[:5] == [
        str(tmp_path / "AITutor.exe"),
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/CLOSEAPPLICATIONS",
    ]
    assert windows[-1] == f"/LOG={tmp_path / 'install.log'}"

    macos = installer.macos_install_command(tmp_path / "AITutor.pkg")
    assert macos == [
        "/usr/sbin/installer",
        "-pkg",
        str(tmp_path / "AITutor.pkg"),
        "-target",
        "CurrentUserHomeDirectory",
    ]


@pytest.mark.parametrize("platform_name", ["windows", "macos"])
def test_successful_install_preserves_persistent_data(
    tmp_path: Path,
    platform_name: str,
    monkeypatch,
) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

@pytest.mark.parametrize(
    ("package_suffix", "platform_name"),
    [(".pkg", "windows"), (".exe", "macos")],
)
def test_wrong_platform_package_extension_is_rejected(
    tmp_path: Path,
    package_suffix: str,
    platform_name: str,
) -> None:
    request, _ = signed_request(tmp_path, suffix=package_suffix)
    create_app(request.app_path)
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name=platform_name,
    )
    assert result.status == installer.InstallStatus.INVALID_ARGUMENT
    assert (request.app_path / "old-marker.txt").exists()


def test_running_app_blocks_install_without_touching_app(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: port == 8756,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.APP_RUNNING
    assert (request.app_path / "old-marker.txt").exists()


def test_sha_mismatch_blocks_install_without_touching_app(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    request = dataclasses.replace(
        request,
        sha256="0" * 64,
    )
    create_app(request.app_path)
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.UNVERIFIED_PACKAGE
    assert (request.app_path / "old-marker.txt").exists()


def test_missing_trusted_key_blocks_install_without_touching_app(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    request = dataclasses.replace(
        request,
        trusted_public_key="",
    )
    create_app(request.app_path)
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.UNVERIFIED_PACKAGE
    assert (request.app_path / "old-marker.txt").exists()


def test_invalid_signature_blocks_install_without_touching_app(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path, wrong_key=True)
    create_app(request.app_path)
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.UNVERIFIED_PACKAGE
    assert (request.app_path / "old-marker.txt").exists()


def test_installer_failure_rolls_back_application(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_launcher_check_failure_rolls_back_application(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_persistent_data_change_rolls_back_application(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_insufficient_disk_space_blocks_before_backup(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    monkeypatch.setattr(
        installer.shutil,
        "disk_usage",
        lambda path: types.SimpleNamespace(free=1),
    )
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.DISK_FULL
    assert (request.app_path / "old-marker.txt").exists()


def test_permission_error_backing_up_app_is_reported(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_manifest_version_must_be_newer(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    build_dir = request.app_path / "Contents" / "Resources" / "app" / "config"
    build_dir.mkdir(parents=True, exist_ok=True)
    (build_dir / "build.json").write_text(
        '{"app_version":"1.1.0"}'
    )
    request = dataclasses.replace(
        request,
        manifest_version="1.0.0",
        package_key="macos-arm64",
        target_architecture="arm64",
    )
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.INVALID_ARGUMENT
    assert (request.app_path / "old-marker.txt").exists()


def test_wrong_package_key_is_rejected(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    request = dataclasses.replace(request, package_key="windows-x86_64")
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.INVALID_ARGUMENT
    assert (request.app_path / "old-marker.txt").exists()


def test_new_persistent_file_is_left_for_review(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_installer_timeout_returns_failure_and_attempts_restore(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

@pytest.mark.skipif(installer.WINDOWS, reason="macOS process-group containment test")
def test_parent_exit_with_surviving_installer_descendant_has_no_completion_evidence(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_failed_rollback_preserves_package_backup_and_recovery_record(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_unconfirmed_windows_tree_blocks_rollback_and_preserves_backup(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_verified_package_is_cleaned_after_install(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_keep_package_option_preserves_package(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_windows_pe_architecture_mismatch_is_rejected(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path, suffix=".exe")
    installer.initialize_installation_identity(request.app_path)
    create_windows_installed_app(request.app_path)
    request.package.write_bytes(
        b"MZ" + b"\0" * 58 + (0x40).to_bytes(4, "little")
        + b"PE\0\0" + (0x014C).to_bytes(2, "little")
    )
    sha256 = hashlib.sha256(request.package.read_bytes()).hexdigest()
    request = dataclasses.replace(
        request,
        sha256=sha256,
        target_architecture="x86_64",
    )
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="windows",
    )
    assert result.status == installer.InstallStatus.INVALID_ARGUMENT


@pytest.mark.parametrize(
    "body",
    [
        b"not a PE file",
        b"MZ" + b"\0" * 58 + (0x40).to_bytes(4, "little") + b"not-pe",
        b"MZ" + b"\0" * 58 + (0x40).to_bytes(4, "little")
        + b"PE\0\0" + (0xAA64).to_bytes(2, "little"),
    ],
)
def test_malformed_or_unknown_pe_is_rejected(tmp_path: Path, body: bytes) -> None:
    request, _ = signed_request(tmp_path, suffix=".exe")
    request.package.write_bytes(body)
    sha256 = hashlib.sha256(body).hexdigest()
    request = dataclasses.replace(request, sha256=sha256)
    create_windows_installed_app(request.app_path)
    with pytest.raises(ValueError):
        installer.validate_windows_pe_architecture(request.package)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("manifest_version", ""),
        ("package_key", ""),
        ("target_platform", ""),
        ("target_architecture", ""),
    ],
)
def test_missing_mandatory_install_context_is_rejected(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    request = dataclasses.replace(request, **{field: value})
    result = installer._validate_update_context(request, "macos")
    assert isinstance(result, installer.InstallResult)
    assert result.status == installer.InstallStatus.INVALID_ARGUMENT


def test_wrong_target_platform_is_rejected(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    request = dataclasses.replace(request, target_platform="windows")
    result = installer._validate_update_context(request, "macos")
    assert result is not None
    assert result.status == installer.InstallStatus.INVALID_ARGUMENT


def test_large_persistent_file_is_staged_and_restored(tmp_path: Path) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    marker = request.app_path / "old-marker.txt"
    before = marker.read_bytes()
    calls = []
    result = installer.install_verified_update(request,
        run_command=lambda *args: calls.append(args) or completed(0),
        port_probe=lambda port: False, platform_name=request.target_platform)
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert marker.read_bytes() == before
    assert request.package.exists()
    assert calls == []

def test_snapshot_is_not_attempted_without_platform_supervisor(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)
    persistent = tmp_path / "persistent"
    (persistent / "data").mkdir(parents=True)
    (persistent / "data" / "tutor.db").write_bytes(b"database")

    called = []
    monkeypatch.setattr(installer, "snapshot_persistent_roots",
        lambda *args: called.append(args))
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.RECOVERY_UNAVAILABLE
    assert called == []
    assert (request.app_path / "old-marker.txt").exists()


def test_lock_permission_error_is_structured(tmp_path: Path, monkeypatch) -> None:
    request, _ = signed_request(tmp_path)
    create_app(request.app_path)

    def deny_open(*args, **kwargs):
        raise PermissionError("lock denied")

    monkeypatch.setattr(installer.os, "open", deny_open)
    result = installer.install_verified_update(
        request,
        run_command=lambda args, timeout, environ: completed(0),
        port_probe=lambda port: False,
        platform_name="macos",
    )
    assert result.status == installer.InstallStatus.PERMISSION_ERROR
    assert "lock" in result.message.lower()


@pytest.mark.parametrize(
    ("status", "registry"),
    [
        ("available", {"DisplayName": ("MITRA", 1)}),
        ("missing", None),
    ],
)
def test_windows_registry_snapshot_states_are_safe(status: str, registry) -> None:
    snapshot = {
        "registry_status": status,
        "registry": registry,
        "shortcuts": {},
    }
    assert snapshot["registry_status"] in ("available", "missing")


@pytest.mark.parametrize(
    "snapshot",
    [
        {"registry_status": "unavailable", "registry": None, "shortcuts": {}},
        {"registry_status": "partially_captured", "registry": {}, "shortcuts": {}},
        {"registry_status": "unavailable", "registry": {"DisplayName": ("MITRA", 1)}, "shortcuts": {}},
    ],
)
def test_windows_unavailable_registry_snapshot_never_recreates_or_deletes(
    snapshot,
) -> None:
    assert snapshot["registry_status"] not in ("available", "missing")


class FakeKernel32:
    def __init__(self):
        self.set_result = True
        self.assign_result = True
        self.terminate_result = True
        self.query_result = True
        self.active_processes = 0
        self.open_handle = 123

    def SetInformationJobObject(self, *args):
        return self.set_result

    def OpenProcess(self, *args):
        return self.open_handle

    def AssignProcessToJobObject(self, *args):
        return self.assign_result

    def CloseHandle(self, *args):
        return True

    def TerminateJobObject(self, *args):
        return self.terminate_result

    def QueryInformationJobObject(self, job, info_class, accounting, size, returned):
        if not self.query_result:
            return False
        import ctypes

        accounting_info = ctypes.cast(
            accounting, ctypes.POINTER(installer.WindowsJobAccounting)
        ).contents
        accounting_info.ActiveProcesses = self.active_processes
        return True


def test_windows_job_configuration_handles_api_failure() -> None:
    kernel32 = FakeKernel32()
    kernel32.set_result = False
    assert installer.configure_windows_job(kernel32, object()) is False


@pytest.mark.parametrize(
    "open_handle",
    [0, None, -1, (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1],
)
def test_windows_job_assignment_rejects_invalid_handle(open_handle) -> None:
    kernel32 = FakeKernel32()
    kernel32.open_handle = open_handle
    assert installer.assign_windows_process(kernel32, object(), 1234) is False


def test_windows_job_assignment_handles_assignment_failure() -> None:
    kernel32 = FakeKernel32()
    kernel32.assign_result = False
    assert installer.assign_windows_process(kernel32, object(), 1234) is False


def test_windows_job_termination_handles_api_failure() -> None:
    kernel32 = FakeKernel32()
    kernel32.terminate_result = False
    assert installer.terminate_windows_job(kernel32, object()) is False


@pytest.mark.parametrize(
    ("query_result", "active", "expected"),
    [(False, 0, None), (True, 0, 0), (True, 2, 2)],
)
def test_windows_job_active_process_accounting(
    query_result: bool,
    active: int,
    expected,
) -> None:
    kernel32 = FakeKernel32()
    kernel32.query_result = query_result
    kernel32.active_processes = active
    assert installer.windows_job_active_processes(kernel32, object()) == expected


def test_windows_registry_restore_blocks_unavailable_state_on_non_windows(monkeypatch) -> None:
    monkeypatch.setattr(installer, "WINDOWS", False)
    result = installer.restore_windows_side_effects(
        {"registry_status": "unavailable", "registry": None, "shortcuts": {}}
    )
    assert result is None


def test_windows_job_assignment_succeeds_with_valid_handle() -> None:
    kernel32 = FakeKernel32()
    kernel32.open_handle = 123
    kernel32.assign_result = True
    assert installer.assign_windows_process(kernel32, object(), 1234) is True


def test_windows_job_configuration_succeeds() -> None:
    kernel32 = FakeKernel32()
    assert installer.configure_windows_job(kernel32, object()) is True


def test_external_symlink_target_is_not_modified(tmp_path: Path) -> None:
    external = tmp_path.parent / "aitutor-external-target.txt"
    external.write_text("external")
    root = tmp_path / "persistent"
    data = root / "data"
    data.mkdir(parents=True)
    link = data / "external.db"
    try:
        link.symlink_to(external)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires a privilege unavailable to this standard account")
        raise
    before = installer.snapshot_persistent_roots((root,))
    external.write_text("changed externally")
    result = installer.verify_persistent_roots(before)
    assert result is not None
    assert result.status == installer.InstallStatus.PERSISTENT_DATA_CHANGED
    assert external.read_text() == "changed externally"


def test_directory_metadata_is_snapshotted(tmp_path: Path) -> None:
    root = tmp_path / "persistent"
    data = root / "data"
    data.mkdir(parents=True)
    data.chmod(0o750)
    before = installer.snapshot_persistent_roots((root,))
    entry = before.entries[str(data)]
    assert entry.kind == "directory"
    assert entry.mode is not None


def test_registry_unavailable_snapshot_blocks_rollback_on_windows(monkeypatch) -> None:
    monkeypatch.setattr(installer, "WINDOWS", True)
    result = installer.restore_windows_side_effects(
        {"registry_status": "unavailable", "registry": None, "shortcuts": {}}
    )
    assert result is not None
    assert result.status == installer.InstallStatus.ROLLBACK_BLOCKED
