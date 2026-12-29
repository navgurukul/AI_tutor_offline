"""Windows end-to-end tests for the packaged supervisor broker transport."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_supervisor_broker as broker_module
import aitutor_downloader
import aitutor_updates


@unittest.skipUnless(
    sys.platform == "win32" and os.environ.get("AITUTOR_TEST_SUPERVISOR_EXE"),
    "requires Windows anonymous pipes, Job Objects, and the explicitly built supervisor",
)
class SupervisorBrokerWindowsTests(unittest.TestCase):
    installation_id = "ad8ef0a8-8372-4409-9fb5-abbfecdb2407"

    @classmethod
    def setUpClass(cls) -> None:
        executable = os.environ.get("AITUTOR_TEST_SUPERVISOR_EXE")
        if not executable or not Path(executable).is_file():
            raise RuntimeError("AITUTOR_TEST_SUPERVISOR_EXE must name the isolated test supervisor")
        cls.supervisor_source = Path(executable).resolve()
        cls.launcher_source = Path(__file__).resolve().parents[1] / "launcher"

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="mitra-broker-e2e-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "install"
        self.launcher_dir = self.root / "launcher"
        self.python_dir = self.root / "python"
        self.launcher_dir.mkdir(parents=True)
        self.python_dir.mkdir()
        shutil.copy2(self.supervisor_source, self.launcher_dir / broker_module.BROKER_NAME)
        shutil.copy2(self.launcher_source / "aitutor_supervisor_broker.py",
                     self.launcher_dir / "aitutor_supervisor_broker.py")
        self.python_exe = self.python_dir / "python.exe"
        # Copy the base interpreter, not the venv launcher: the latter requires its
        # original pyvenv.cfg path and fails when staged into this isolated fixture.
        base_executable = Path(getattr(sys, "_base_executable", sys.executable))
        shutil.copy2(base_executable, self.python_exe)
        copied_dlls: set[str] = set()
        for source_dir in {base_executable.resolve().parent, Path(sys.base_prefix)}:
            if source_dir.is_dir():
                for dll in source_dir.glob("*.dll"):
                    destination = self.python_dir / dll.name
                    if dll.name.lower() not in copied_dlls and not destination.exists():
                        shutil.copy2(dll, destination)
                        copied_dlls.add(dll.name.lower())
        self.script = self.launcher_dir / "aitutor_launcher.py"
        self.script.write_text(_LAUNCHER_SCRIPT, encoding="utf-8")
        self.release_file = Path(self.temporary.name) / "release-launcher.flag"
        self.marker = Path(self.temporary.name) / "handoff.json"
        self.local_app_data = Path(self.temporary.name) / "local-app-data"
        self.data_dir = self.local_app_data / "AITutor-Test"
        signed_path = (Path(__file__).resolve().parent / "fixtures" /
                       "native-release-envelope-windows-x86_64-v2.json")
        signed_raw = signed_path.read_bytes()
        envelope, signature = aitutor_updates.parse_signed_release_document(signed_raw)
        package = aitutor_updates.UpdatePackage(
            envelope.package_url, envelope.package_sha256, envelope.package_size,
        )
        filename = aitutor_downloader._immutable_package_name(
            package, envelope.package_url, signature,
        )
        update_cache = self.data_dir / "cache" / "updates"
        update_cache.mkdir(parents=True)
        fixture_package = Path(__file__).resolve().parent / "fixtures" / "native-release-package.bin"
        shutil.copy2(fixture_package, update_cache / filename)
        (self.data_dir / "config").mkdir(parents=True)
        (self.data_dir / "config" / "update-installation-id").write_text(
            self.installation_id + "\n", encoding="ascii",
        )
        (self.root / "config").mkdir()
        (self.root / "config" / "build.json").write_text(json.dumps({
            "app_version": "1.0.0", "update_channel": "all", "install_variant": "online",
            "platform": "windows", "architecture": "x86_64",
        }), encoding="utf-8")
        self.sidecar = update_cache / f"{filename}.release.json"
        self.sidecar.write_text(json.dumps({
            "installation_id": self.installation_id,
            "package_file": filename,
            "schema_version": 1,
            "signed_release": json.loads(signed_raw),
        }, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        self.launcher: subprocess.Popen[bytes] | None = None
        self.supervisor_handle = None
        self.addCleanup(self._cleanup_processes)

    def _start_launcher(self, mode: str, sidecar: Path | None = None) -> tuple[int, str]:
        assert sidecar is not None or mode == "invalid-launcher"
        if mode == "invalid-launcher":
            # Deliberately run start_broker from the test runner, whose executable and parent
            # command line are not the packaged launcher identity expected by native code.
            with patch.dict(os.environ, {"LOCALAPPDATA": str(self.local_app_data)}):
                with self.assertRaises(broker_module.BrokerUnavailable):
                    broker_module.start_broker(self.root, self.installation_id, self.data_dir,
                                               self.root.parent / ".aitutor-update.lock")
            return 0, "startup-rejected"
        self.launcher = subprocess.Popen(
            [str(self.python_exe), str(self.script), mode, str(self.marker),
             str(self.release_file), str(sidecar), str(self.data_dir)],
            cwd=self.root,
            env={**os.environ, "PYTHONHOME": sys.base_prefix, "PYTHONNOUSERSITE": "1",
                 "LOCALAPPDATA": str(self.local_app_data)},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not self.marker.exists():
            if self.launcher.poll() is not None:
                stdout, stderr = self.launcher.communicate(timeout=1)
                self.fail(f"launcher exited before handoff: {stdout!r} {stderr!r}")
            time.sleep(0.025)
        self.assertTrue(self.marker.exists(), "launcher never reported broker handoff")
        marker = json.loads(self.marker.read_text(encoding="utf-8"))
        pid = marker["supervisor_pid"]
        self.supervisor_handle = _open_process(pid)
        return pid, marker["result"]

    def _release_launcher(self) -> None:
        self.release_file.touch(exist_ok=True)
        if self.launcher is not None and self.launcher.poll() is None:
            self.launcher.wait(timeout=10)

    def _wait_supervisor(self, expected_exit: int) -> None:
        assert self.supervisor_handle is not None
        kernel32 = _kernel32()
        result = kernel32.WaitForSingleObject(self.supervisor_handle, 10_000)
        self.assertEqual(result, 0, "native broker did not exit after launcher shutdown")
        exit_code = _wintypes().DWORD()
        self.assertTrue(kernel32.GetExitCodeProcess(self.supervisor_handle, _ctypes().byref(exit_code)))
        self.assertEqual(exit_code.value, expected_exit)
        staged = broker_module.cleanup_staged_brokers(self.data_dir)
        self.assertTrue(staged, "exited supervisor copy should be removed on cleanup")

    def _cleanup_processes(self) -> None:
        if self.release_file:
            self.release_file.touch(exist_ok=True)
        if self.launcher is not None and self.launcher.poll() is None:
            self.launcher.terminate()
            try:
                self.launcher.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.launcher.kill()
                self.launcher.wait(timeout=3)
        if self.supervisor_handle:
            kernel32 = _kernel32()
            if kernel32.WaitForSingleObject(self.supervisor_handle, 0) == 0x102:
                kernel32.TerminateProcess(self.supervisor_handle, 0xDEAD)
                kernel32.WaitForSingleObject(self.supervisor_handle, 3_000)
            kernel32.CloseHandle(self.supervisor_handle)
            self.supervisor_handle = None

    def test_real_broker_handoff_waits_for_launcher_exit_and_replay_is_refused(self) -> None:
        pid, result = self._start_launcher("valid", self.sidecar)
        self.assertEqual(result, "replay-refused")
        self.assertEqual(_wait_pid(pid, 0), 0x102, "broker exited before launcher shutdown")
        self._release_launcher()
        self._wait_supervisor(40)  # Authenticated and shutdown-confirmed; installation remains disabled.

    def test_split_prefix_status_exchange(self) -> None:
        pid, result = self._start_launcher("split-prefix", self.sidecar)
        self.assertEqual(result, "fragmented-status-complete")
        self.assertEqual(_wait_pid(pid, 0), 0x102, "broker exited before launcher shutdown")
        self._release_launcher()
        self._wait_supervisor(40)

    def test_split_payload_status_exchange(self) -> None:
        pid, result = self._start_launcher("split-payload", self.sidecar)
        self.assertEqual(result, "fragmented-status-complete")
        self.assertEqual(_wait_pid(pid, 0), 0x102, "broker exited before launcher shutdown")
        self._release_launcher()
        self._wait_supervisor(40)

    def test_actual_broker_rejects_bad_hmac(self) -> None:
        pid, _ = self._start_launcher("invalid-hmac", self.sidecar)
        self.assertEqual(_wait_pid(pid, 10), 0)
        self._release_launcher()
        self._wait_supervisor(36)

    def test_actual_broker_rejects_authenticated_installation_identity_mismatch(self) -> None:
        pid, _ = self._start_launcher("altered-identity", self.sidecar)
        self.assertEqual(_wait_pid(pid, 10), 0)
        self._release_launcher()
        self._wait_supervisor(36)

    def test_actual_broker_rechecks_sidecar_digest_after_authenticated_handoff(self) -> None:
        pid, _ = self._start_launcher("sidecar-tamper", self.sidecar)
        self.assertEqual(_wait_pid(pid, 10), 0)
        self._release_launcher()
        self._wait_supervisor(36)

    def test_actual_broker_rejects_hardlinked_sidecar(self) -> None:
        linked_sidecar = self.sidecar.with_name("linked.release.json")
        os.link(self.sidecar, linked_sidecar)
        pid, _ = self._start_launcher("unsafe-sidecar", linked_sidecar)
        self.assertEqual(_wait_pid(pid, 10), 0)
        self._release_launcher()
        self._wait_supervisor(36)

    def test_actual_broker_rejects_non_launcher_parent_identity(self) -> None:
        _, result = self._start_launcher("invalid-launcher")
        self.assertEqual(result, "startup-rejected")

    def test_broker_readiness_timeout_returns_and_pipe_handles_are_closed(self) -> None:
        kernel32 = _kernel32()
        handle_type = _wintypes().HANDLE
        read_handle, write_handle = handle_type(), handle_type()
        kernel32.CreatePipe.argtypes = [
            _ctypes().POINTER(handle_type), _ctypes().POINTER(handle_type),
            _ctypes().c_void_p, _wintypes().DWORD,
        ]
        kernel32.CreatePipe.restype = _wintypes().BOOL
        kernel32.CloseHandle.argtypes = [handle_type]
        kernel32.CloseHandle.restype = _wintypes().BOOL
        self.assertTrue(kernel32.CreatePipe(_ctypes().byref(read_handle),
                                            _ctypes().byref(write_handle), None, 0))
        try:
            class StillRunning:
                @staticmethod
                def poll() -> None:
                    return None

            with self.assertRaisesRegex(broker_module.BrokerUnavailable, "startup timed out"):
                broker_module._wait_for_ready(StillRunning(), int(read_handle.value), 0.05)
        finally:
            kernel32.CloseHandle(read_handle)
            kernel32.CloseHandle(write_handle)


def _ctypes():
    import ctypes
    return ctypes


def _wintypes():
    from ctypes import wintypes
    return wintypes


def _kernel32():
    return _ctypes().WinDLL("kernel32", use_last_error=True)


def _open_process(pid: int):
    kernel32 = _kernel32()
    kernel32.OpenProcess.restype = _wintypes().HANDLE
    handle = kernel32.OpenProcess(0x00100000 | 0x0001 | 0x1000, False, pid)
    if not handle:
        raise OSError(_ctypes().get_last_error(), "OpenProcess(supervisor) failed")
    return handle


def _wait_pid(pid: int, timeout_ms: int) -> int:
    handle = _open_process(pid)
    try:
        return _kernel32().WaitForSingleObject(handle, timeout_ms)
    finally:
        _kernel32().CloseHandle(handle)


_LAUNCHER_SCRIPT = r'''import hashlib, json, os, secrets, sys, time
from pathlib import Path
import aitutor_supervisor_broker as transport

def assign_self_to_kill_on_close_job():
    import ctypes
    from ctypes import wintypes
    class BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
    limits = BasicLimitInformation()
    limits.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 2, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
    return job

mode, marker_name, release_name, sidecar_name, data_name = sys.argv[1:]
root = Path(__file__).resolve().parents[1]
marker, release, sidecar = map(Path, (marker_name, release_name, sidecar_name))
installation_id = "ad8ef0a8-8372-4409-9fb5-abbfecdb2407"
broker = transport.start_broker(root, installation_id, Path(data_name), root.parent / ".aitutor-update.lock")
launcher_job = assign_self_to_kill_on_close_job() if mode == "valid" else None
result = "sent"
try:
    if mode == "invalid-hmac":
        broker._token = secrets.token_bytes(32)
        broker.handoff(sidecar)
    elif mode == "altered-identity":
        broker.installation_id = "ad8ef0a8-8372-4409-9fb5-abbfecdb2408"
        broker.handoff(sidecar)
    elif mode == "valid":
        broker.handoff(sidecar)
        try:
            broker.handoff(sidecar)
            result = "replay-accepted"
        except transport.BrokerUnavailable:
            result = "replay-refused"
    elif mode in ("split-prefix", "split-payload"):
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        def fragmented_write(handle, data):
            cuts = [1, 2, 3, 4, 7, len(data)] if mode == "split-prefix" else [4, 5, 9, len(data)]
            start = 0
            for end in cuts:
                end = min(end, len(data))
                if end <= start:
                    continue
                chunk = data[start:end]
                written = wintypes.DWORD()
                source = ctypes.create_string_buffer(chunk)
                if (not kernel32.WriteFile(wintypes.HANDLE(handle), source, len(chunk),
                                           ctypes.byref(written), None)
                        or written.value != len(chunk)):
                    raise OSError(ctypes.get_last_error(), "fragmented pipe write failed")
                start = end
            if start < len(data):
                chunk = data[start:]
                written = wintypes.DWORD()
                source = ctypes.create_string_buffer(chunk)
                if (not kernel32.WriteFile(wintypes.HANDLE(handle), source, len(chunk),
                                           ctypes.byref(written), None)
                        or written.value != len(chunk)):
                    raise OSError(ctypes.get_last_error(), "fragmented pipe write failed")

        transport._write_request_handle = fragmented_write
        transport._write_pipe_frame = fragmented_write
        broker.handoff(sidecar)
        result = "fragmented-status-complete"
    elif mode in ("sidecar-tamper", "unsafe-sidecar"):
        original = sidecar.read_bytes()
        payload = {
            "data_root": str(Path(data_name).resolve()),
            "installation_id": installation_id,
            "launcher_pid": os.getpid(),
            "pending_sidecar": str(sidecar.resolve()),
            "pending_sidecar_sha256": hashlib.sha256(original).hexdigest(),
            "root": str(root),
            "session": secrets.token_hex(16),
        }
        request = transport._encode_authenticated_request(broker._token, payload)
        if mode == "sidecar-tamper":
            sidecar.write_bytes(original + b"changed-after-authentication")
        transport._write_request_handle(broker._request_handle, request)
        broker._used = True
        broker._token = b""
        broker._close_request()
    marker.write_text(json.dumps({"supervisor_pid": broker.process.pid, "result": result}), encoding="utf-8")
    while not release.exists():
        time.sleep(0.02)
    if launcher_job:
        # Closing the kill-on-close job terminates this launcher. The prestarted broker
        # must remain alive outside that job and observe launcher process termination.
        import ctypes
        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(launcher_job)
finally:
    broker.close()
'''


if __name__ == "__main__":
    unittest.main(verbosity=2)
