"""Windows-only, prestarted supervisor broker transport.

The broker is intentionally not an installer.  It holds a private pipe capability and
accepts at most one authenticated request; native release authorization is still required
before any later installation work can be added.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
import shutil
import subprocess
import sys
import time
import uuid
import ctypes
from pathlib import Path
from typing import Any

BROKER_NAME = "aitutor_supervisor.exe"
MAX_FRAME_BYTES = 8192
PROTOCOL_VERSION = 1
PROTOCOL_TYPES = frozenset({"HELLO", "AUTHENTICATE", "READY", "HEARTBEAT", "STATUS", "COMPLETE", "ERROR"})
SESSION_KDF_DOMAIN = b"MITRA-AITUTOR-WINDOWS-SESSION-HMAC-V1"
PIPE_ID_PREFIX = "mitra-aitutor-"


def valid_pipe_identifier(value: str) -> bool:
    return (isinstance(value, str) and len(value) == len(PIPE_ID_PREFIX) + 32
            and value.startswith(PIPE_ID_PREFIX)
            and all(ch in "0123456789abcdef" for ch in value[len(PIPE_ID_PREFIX):]))


def derive_session_key(secret: bytes, installation_uuid: str, transaction_id: str,
                       session_id: str, protocol_version: int = 2,
                       pipe_identifier: str = "") -> bytes:
    """Keyed BLAKE2b KDF; fields use BE lengths and UTF-8 bytes."""
    if len(secret) != 32 or protocol_version != 2:
        raise BrokerUnavailable("invalid session KDF inputs")
    if not valid_pipe_identifier(pipe_identifier):
        raise BrokerUnavailable("invalid transport identifier")
    fields = [SESSION_KDF_DOMAIN, installation_uuid.encode("utf-8"),
              transaction_id.encode("utf-8"), session_id.encode("utf-8"),
              pipe_identifier.encode("ascii")]
    message = len(fields[0]).to_bytes(2, "big") + fields[0]
    message += protocol_version.to_bytes(4, "big")
    for field in fields[1:]:
        if len(field) > 65535:
            raise BrokerUnavailable("session KDF field is too long")
        message += len(field).to_bytes(2, "big") + field
    return hashlib.blake2b(message, key=secret, digest_size=32).digest()


class SessionValidator:
    """Strict version 1 protocol ordering, identity and HMAC validator."""
    def __init__(self, secret: bytes, installation_uuid: str, transaction_id: str, session_id: str) -> None:
        self.secret = secret
        self.installation_uuid = str(uuid.UUID(installation_uuid))
        self.transaction_id = str(uuid.UUID(transaction_id))
        if not session_id or len(session_id) != 32 or any(c not in "0123456789abcdef" for c in session_id):
            raise BrokerUnavailable("invalid session id")
        self.session_id = session_id
        self.sequence = 0
        self.terminal = False

    def accept(self, message: dict[str, object]) -> str:
        required = {"version", "type", "installation_uuid", "transaction_id", "session_id", "sequence", "authentication"}
        if self.terminal or set(message) != required:
            raise BrokerUnavailable("invalid or terminal protocol message")
        kind = message["type"]
        if (message["version"] != PROTOCOL_VERSION or kind not in PROTOCOL_TYPES
                or message["installation_uuid"] != self.installation_uuid
                or message["transaction_id"] != self.transaction_id
                or message["session_id"] != self.session_id
                or type(message["sequence"]) is not int or message["sequence"] != self.sequence + 1):
            raise BrokerUnavailable("protocol identity, type or sequence rejected")
        body = {key: value for key, value in message.items() if key != "authentication"}
        expected = hmac.new(self.secret, _canonical_json(body), hashlib.sha256).hexdigest()
        if not isinstance(message["authentication"], str) or not hmac.compare_digest(expected, message["authentication"]):
            raise BrokerUnavailable("protocol authentication failed")
        self.sequence += 1
        self.terminal = kind in {"COMPLETE", "ERROR"}
        return kind


def validate_ready_ack(message: dict[str, object], session_key: bytes, installation_uuid: str,
                       transaction_id: str, session_id: str) -> None:
    validator = SessionValidator(session_key, installation_uuid, transaction_id, session_id)
    if validator.accept(message) != "READY" or message.get("sequence") != 1:
        raise BrokerUnavailable("supervisor acknowledgement rejected")
STAGED_SUPERVISOR_DIRNAME = "supervisor"
PROTOCOL_STATES = frozenset({"REQUESTED", "LOCK_ACQUIRED", "LAUNCHER_EXITED",
                             "SUPERVISOR_AUTHORIZED", "OPERATION_COMPLETED", "FAILED"})
_PROTOCOL_NEXT = {
    "REQUESTED": {"LOCK_ACQUIRED", "FAILED"},
    "LOCK_ACQUIRED": {"LAUNCHER_EXITED", "FAILED"},
    "LAUNCHER_EXITED": {"SUPERVISOR_AUTHORIZED", "FAILED"},
    "SUPERVISOR_AUTHORIZED": {"OPERATION_COMPLETED", "FAILED"},
    "OPERATION_COMPLETED": set(), "FAILED": set(),
}


class BrokerUnavailable(RuntimeError):
    """The broker could not be started or its private channel could not be established."""


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8", "strict")


def _encode_authenticated_request(token: bytes, payload: dict[str, object]) -> bytes:
    body = _canonical_json(payload)
    envelope = {"payload": payload, "mac": hmac.new(token, body, hashlib.sha256).hexdigest()}
    frame = _canonical_json(envelope)
    if not frame or len(frame) > MAX_FRAME_BYTES:
        raise BrokerUnavailable("pending handoff is too large")
    return len(frame).to_bytes(4, "little") + frame


def encode_frame(payload: dict[str, object]) -> bytes:
    """Encode a bounded length-prefixed JSON frame for the inherited pipe."""
    frame = _canonical_json(payload)
    if not frame or len(frame) > MAX_FRAME_BYTES:
        raise BrokerUnavailable("broker frame is empty or too large")
    return len(frame).to_bytes(4, "little") + frame


def decode_frame(frame: bytes) -> dict[str, object]:
    if len(frame) < 5 or int.from_bytes(frame[:4], "little") != len(frame) - 4 \
            or len(frame) - 4 > MAX_FRAME_BYTES:
        raise BrokerUnavailable("malformed broker frame")
    try:
        payload = json.loads(frame[4:].decode("utf-8", "strict"))
    except (ValueError, UnicodeError) as error:
        raise BrokerUnavailable("malformed broker JSON") from error
    if not isinstance(payload, dict):
        raise BrokerUnavailable("broker frame must contain an object")
    return payload


def _write_pipe_frame(handle: int, payload: dict[str, object]) -> None:
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    data = encode_frame(payload)
    written = wintypes.DWORD()
    buffer = ctypes.create_string_buffer(data)
    if not kernel32.WriteFile(wintypes.HANDLE(handle), buffer, len(data), ctypes.byref(written), None) \
            or written.value != len(data):
        raise BrokerUnavailable("broker pipe write failed")


def _read_pipe_frame(handle: int, timeout_seconds: float = 30.0) -> dict[str, object]:
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    deadline = time.monotonic() + timeout_seconds

    def read_exactly(size: int) -> bytes:
        result = bytearray()
        while len(result) < size:
            available = wintypes.DWORD()
            if not kernel32.PeekNamedPipe(wintypes.HANDLE(handle), None, 0, None,
                                          ctypes.byref(available), None):
                raise BrokerUnavailable("broker pipe disconnected")
            if available.value:
                amount = min(size - len(result), available.value)
                buffer = (ctypes.c_ubyte * amount)()
                read = wintypes.DWORD()
                if not kernel32.ReadFile(wintypes.HANDLE(handle), buffer, amount, ctypes.byref(read), None) or read.value == 0:
                    raise BrokerUnavailable("broker pipe disconnected")
                result.extend(bytes(buffer[:read.value]))
                continue
            if time.monotonic() >= deadline:
                raise BrokerUnavailable("broker pipe read timed out")
            time.sleep(0.01)
        return bytes(result)

    size = int.from_bytes(read_exactly(4), "little")
    if size == 0 or size > MAX_FRAME_BYTES:
        raise BrokerUnavailable("broker frame size is invalid")
    return decode_frame(size.to_bytes(4, "little") + read_exactly(size))


def _encode_protocol_message(token: bytes, *, state: str, installation_id: str,
                             launcher_pid: int, transaction_id: str,
                             sequence: int) -> bytes:
    """Encode a state acknowledgement bound to one installation and handoff."""
    if state not in PROTOCOL_STATES or launcher_pid <= 0 or sequence < 0:
        raise BrokerUnavailable("invalid ownership protocol message")
    try:
        installation_id = str(uuid.UUID(installation_id))
        transaction_id = str(uuid.UUID(transaction_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise BrokerUnavailable("invalid ownership protocol identity") from error
    return _encode_authenticated_request(token, {
        "installation_id": installation_id, "launcher_pid": launcher_pid,
        "sequence": sequence, "state": state, "transaction_id": transaction_id,
    })


class OwnershipProtocol:
    """Validate ordered, authenticated acknowledgements for one broker session."""

    def __init__(self, token: bytes, installation_id: str, launcher_pid: int,
                 transaction_id: str) -> None:
        self._token = token
        self.installation_id = str(uuid.UUID(installation_id))
        self.launcher_pid = launcher_pid
        self.transaction_id = str(uuid.UUID(transaction_id))
        self.state = "REQUESTED"
        self.sequence = 0

    def accept(self, frame: bytes) -> str:
        if len(frame) < 5 or int.from_bytes(frame[:4], "little") != len(frame) - 4:
            raise BrokerUnavailable("invalid ownership protocol frame")
        try:
            envelope = json.loads(frame[4:].decode("utf-8", "strict"))
            payload = envelope["payload"]
            mac = envelope["mac"]
            expected = hmac.new(self._token, _canonical_json(payload), hashlib.sha256).hexdigest()
        except (ValueError, KeyError, TypeError, UnicodeError) as error:
            raise BrokerUnavailable("invalid ownership protocol authentication") from error
        if not isinstance(mac, str) or not hmac.compare_digest(mac, expected):
            raise BrokerUnavailable("ownership protocol authentication failed")
        if (payload.get("installation_id") != self.installation_id
                or payload.get("launcher_pid") != self.launcher_pid
                or payload.get("transaction_id") != self.transaction_id
                or payload.get("sequence") != self.sequence
                or payload.get("state") not in _PROTOCOL_NEXT[self.state]):
            raise BrokerUnavailable("ownership protocol replay or invalid transition")
        self.state = payload["state"]
        self.sequence += 1
        return self.state


def _write_request_handle(handle: int, request: bytes) -> None:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    written = wintypes.DWORD()
    source = ctypes.create_string_buffer(request)
    if (not kernel32.WriteFile(wintypes.HANDLE(handle), source, len(request), ctypes.byref(written), None)
            or written.value != len(request)):
        raise OSError(ctypes.get_last_error(), "writing supervisor handoff failed")


def _wait_for_ready(process: subprocess.Popen[bytes], response_handle: int,
                    timeout_seconds: float = 10.0) -> None:
    """Wait without blocking forever if a launched broker never completes startup."""
    from ctypes import wintypes

    print(f"NATIVE_DIAGNOSTIC readiness_wait=started pid={process.pid} timeout_seconds={timeout_seconds}",
          file=sys.stderr, flush=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    kernel32.PeekNamedPipe.restype = wintypes.BOOL
    kernel32.ReadFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    kernel32.ReadFile.restype = wintypes.BOOL
    deadline = time.monotonic() + timeout_seconds
    while True:
        available = wintypes.DWORD()
        if not kernel32.PeekNamedPipe(wintypes.HANDLE(response_handle), None, 0,
                                      None, ctypes.byref(available), None):
            raise OSError(ctypes.get_last_error(), "checking supervisor startup failed")
        if available.value:
            ready = ctypes.c_ubyte()
            read = wintypes.DWORD()
            if (not kernel32.ReadFile(wintypes.HANDLE(response_handle), ctypes.byref(ready), 1,
                                      ctypes.byref(read), None) or read.value != 1 or ready.value != 1):
                raise OSError(ctypes.get_last_error(), "supervisor did not authenticate startup")
            print(f"NATIVE_DIAGNOSTIC readiness=authenticated pid={process.pid}",
                  file=sys.stderr, flush=True)
            return
        if process.poll() is not None:
            print(f"NATIVE_DIAGNOSTIC readiness=process_exited pid={process.pid} exit_code={process.returncode}",
                  file=sys.stderr, flush=True)
            raise BrokerUnavailable("supervisor exited before authenticating startup")
        if time.monotonic() >= deadline:
            print(f"NATIVE_DIAGNOSTIC readiness=timeout pid={process.pid}", file=sys.stderr, flush=True)
            raise BrokerUnavailable("supervisor startup timed out")
        time.sleep(0.01)


def _validated_broker_path(install_root: Path) -> Path:
    supplied_root = install_root.absolute()
    current = Path(supplied_root.anchor)
    for part in supplied_root.parts[1:]:
        current /= part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise BrokerUnavailable(f"installation root contains a link or reparse point: {current}")
    root = install_root.resolve(strict=True)
    if os.path.normcase(str(supplied_root)) != os.path.normcase(str(root)):
        raise BrokerUnavailable("installation root is not canonical")
    exe = root / "launcher" / BROKER_NAME
    current = Path(exe.anchor)
    for part in exe.parts[1:]:
        current /= part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise BrokerUnavailable(f"supervisor path contains a link or reparse point: {current}")
    info = exe.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise BrokerUnavailable("supervisor is not a private regular executable")
    return exe


def _reject_link_components(path: Path) -> None:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise BrokerUnavailable(f"supervisor data path contains a link or reparse point: {current}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cleanup_staged_brokers(data_dir: Path) -> tuple[Path, ...]:
    """Remove stale per-user broker copies; a running Windows image stays locked and is kept."""
    stage_dir = data_dir / "cache" / STAGED_SUPERVISOR_DIRNAME
    if not stage_dir.exists():
        return ()
    _reject_link_components(stage_dir)
    if not stage_dir.is_dir():
        raise BrokerUnavailable("per-user supervisor location is not a directory")
    removed: list[Path] = []
    for candidate in stage_dir.glob("aitutor_supervisor.*.exe"):
        try:
            item = candidate.lstat()
            if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
                continue
            candidate.unlink()
            removed.append(candidate)
        except OSError:
            # A running broker cannot be replaced or deleted. A later startup retries cleanup.
            continue
    return tuple(removed)


def _stage_broker_executable(source: Path, data_dir: Path) -> tuple[Path, str]:
    """Copy the verified app broker outside the replaceable app tree, keyed by its digest."""
    source = source.resolve(strict=True)
    source_stat = source.lstat()
    if not stat.S_ISREG(source_stat.st_mode) or source_stat.st_nlink != 1:
        raise BrokerUnavailable("packaged supervisor is not a private regular file")
    _reject_link_components(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = data_dir / "cache" / STAGED_SUPERVISOR_DIRNAME
    stage_dir.mkdir(parents=True, exist_ok=True)
    _reject_link_components(stage_dir)
    if not stage_dir.is_dir():
        raise BrokerUnavailable("per-user supervisor location is not a directory")

    cleanup_staged_brokers(data_dir)
    expected = _sha256_file(source)
    destination = stage_dir / f"aitutor_supervisor.{expected}.exe"
    if destination.exists():
        item = destination.lstat()
        if (not stat.S_ISREG(item.st_mode) or item.st_nlink != 1
                or _sha256_file(destination) != expected):
            raise BrokerUnavailable("staged supervisor binary was replaced or linked")
        return destination, expected

    temporary = stage_dir / f".aitutor_supervisor.{uuid.uuid4().hex}.tmp"
    try:
        with source.open("rb") as source_stream, temporary.open("xb") as target_stream:
            shutil.copyfileobj(source_stream, target_stream)
            target_stream.flush()
            os.fsync(target_stream.fileno())
        if _sha256_file(temporary) != expected:
            raise BrokerUnavailable("staged supervisor bytes do not match the packaged executable")
        try:
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            if _sha256_file(destination) != expected:
                raise BrokerUnavailable("staged supervisor destination was replaced")
        temporary.unlink(missing_ok=True)
        item = destination.lstat()
        if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
            raise BrokerUnavailable("staged supervisor is linked or not a regular file")
        return destination, expected
    finally:
        temporary.unlink(missing_ok=True)


class SupervisorBroker:
    """One prestarted native process with a one-use authenticated handoff channel."""

    def __init__(self, process: subprocess.Popen[bytes], request_handle: int,
                 response_handle: int, token: bytes, install_root: Path,
                 installation_id: str, data_dir: Path, staged_executable: Path) -> None:
        self.process = process
        self._request_handle = request_handle
        self._response_handle = response_handle
        self._token = token
        self.install_root = install_root
        self.installation_id = installation_id
        self.data_dir = data_dir
        self.staged_executable = staged_executable
        self._used = False

    def handoff(self, pending_sidecar: Path) -> None:
        """Send one authenticated request; caller must then shut the launcher down.

        The native process validates the request and waits for this launcher PID to exit.
        This milestone does not execute an installer.
        """
        if self._used or self.process.poll() is not None:
            raise BrokerUnavailable("supervisor handoff is unavailable or already used")
        sidecar_input = pending_sidecar.absolute()
        current = Path(sidecar_input.anchor)
        for part in sidecar_input.parts[1:]:
            current /= part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise BrokerUnavailable("pending sidecar path contains a link or reparse point")
        sidecar = sidecar_input.resolve(strict=True)
        if os.path.normcase(str(sidecar_input)) != os.path.normcase(str(sidecar)):
            raise BrokerUnavailable("pending sidecar path is not canonical")
        info = sidecar.lstat()
        if (not sidecar.is_file() or sidecar.is_symlink() or info.st_nlink != 1
                or info.st_size > 64 * 1024):
            raise BrokerUnavailable("pending sidecar is not a regular file")
        sidecar_digest = hashlib.sha256(sidecar.read_bytes()).hexdigest()
        payload = {
            "data_root": str(self.data_dir),
            "installation_id": self.installation_id,
            "launcher_pid": os.getpid(),
            "pending_sidecar": str(sidecar),
            "pending_sidecar_sha256": sidecar_digest,
            "pipe_identifier": PIPE_ID_PREFIX + secrets.token_hex(16),
            "protocol_version": 2,
            "root": str(self.install_root),
            "session_id": secrets.token_hex(16),
            "transaction_id": str(uuid.uuid4()),
        }
        try:
            request = _encode_authenticated_request(self._token, payload)
            _write_request_handle(self._request_handle, request)
            self._transaction_id = payload["transaction_id"]
            self._session_id = payload["session_id"]
            session_key = derive_session_key(self._token, self.installation_id,
                self._transaction_id, self._session_id, 2, payload["pipe_identifier"])
            ack = _read_pipe_frame(self._response_handle, timeout_seconds=30.0)
            receiver = SessionValidator(session_key, self.installation_id,
                self._transaction_id, self._session_id)
            if receiver.accept(ack) != "READY" or ack.get("sequence") != 1:
                raise BrokerUnavailable("supervisor READY acknowledgement rejected")
            status = {"version": 1, "type": "STATUS", "installation_uuid": self.installation_id,
                      "transaction_id": self._transaction_id, "session_id": self._session_id,
                      "sequence": 1}
            status["authentication"] = hmac.new(session_key, _canonical_json(status), hashlib.sha256).hexdigest()
            _write_pipe_frame(self._request_handle, status)
            response = _read_pipe_frame(self._response_handle, timeout_seconds=30.0)
            if receiver.accept(response) != "STATUS" or response.get("sequence") != 2:
                raise BrokerUnavailable("supervisor STATUS response rejected")
            self._used = True
            self._token = b""
            self._close_request()
            self.close()
        except (OSError, BrokerUnavailable) as error:
            self.close()
            raise BrokerUnavailable(f"supervisor handoff failed: {error}") from error

    def _close_request(self) -> None:
        if self._request_handle:
            import ctypes
            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(self._request_handle)
            self._request_handle = 0

    def close(self) -> None:
        self._close_request()
        if self._response_handle:
            import ctypes
            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(self._response_handle)
            self._response_handle = 0
        self._token = b""
        if not self._used and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        if not self._used and self.process.poll() is not None:
            try:
                self.staged_executable.unlink(missing_ok=True)
            except OSError:
                pass


def start_broker(install_root: Path, installation_id: str, data_dir: Path, lock_path: Path) -> SupervisorBroker:
    """Start a digest-checked per-user broker copy outside the replaceable app directory."""
    if sys.platform != "win32":
        raise BrokerUnavailable("the native supervisor broker is available only on Windows")
    try:
        canonical_id = str(uuid.UUID(installation_id))
        root = install_root.resolve(strict=True)
        lock_path = lock_path.absolute()
        expected_lock = root.parent / ".aitutor-update.lock"
        if os.path.normcase(str(lock_path)) != os.path.normcase(str(expected_lock)):
            raise BrokerUnavailable("installation lock path does not match app root")
        packaged_executable = _validated_broker_path(root)
        local_app_data_value = os.environ.get("LOCALAPPDATA")
        if not local_app_data_value:
            raise BrokerUnavailable("Windows per-user LOCALAPPDATA is unavailable")
        local_app_data = Path(local_app_data_value).resolve(strict=True)
        canonical_data = data_dir.absolute()
        if os.path.normcase(str(canonical_data)) != os.path.normcase(str(data_dir.resolve(strict=False))):
            raise BrokerUnavailable("per-user supervisor data path is not canonical")
        try:
            canonical_data.relative_to(local_app_data)
        except ValueError as error:
            raise BrokerUnavailable("supervisor data must remain inside this user's LOCALAPPDATA") from error
        if canonical_data == local_app_data:
            raise BrokerUnavailable("supervisor data must use an application-specific user directory")
        executable, executable_digest = _stage_broker_executable(packaged_executable, canonical_data)
        print(f"NATIVE_DIAGNOSTIC broker_stage=validated executable={executable} sha256={executable_digest} "
              f"cwd={root} parent_pid={os.getpid()}", file=sys.stderr, flush=True)
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE),
                                        ctypes.c_void_p, wintypes.DWORD]
        kernel32.CreatePipe.restype = wintypes.BOOL
        class SecurityAttributes(ctypes.Structure):
            _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p),
                        ("inherit", wintypes.BOOL)]

        security = SecurityAttributes(ctypes.sizeof(SecurityAttributes), None, True)
        request_read, request_write = wintypes.HANDLE(), wintypes.HANDLE()
        response_read, response_write = wintypes.HANDLE(), wintypes.HANDLE()
        process: subprocess.Popen[bytes] | None = None
        if not kernel32.CreatePipe(ctypes.byref(request_read), ctypes.byref(request_write),
                                   ctypes.byref(security), 0):
            error = ctypes.get_last_error()
            print(f"NATIVE_DIAGNOSTIC request_pipe=create_failed win32_error={error}", file=sys.stderr, flush=True)
            raise OSError(error, "CreatePipe(request) failed")
        print("NATIVE_DIAGNOSTIC request_pipe=create_success", file=sys.stderr, flush=True)
        if not kernel32.CreatePipe(ctypes.byref(response_read), ctypes.byref(response_write),
                                   ctypes.byref(security), 0):
            error = ctypes.get_last_error()
            kernel32.CloseHandle(request_read); kernel32.CloseHandle(request_write)
            print(f"NATIVE_DIAGNOSTIC response_pipe=create_failed win32_error={error}", file=sys.stderr, flush=True)
            raise OSError(error, "CreatePipe(response) failed")
        print("NATIVE_DIAGNOSTIC response_pipe=create_success", file=sys.stderr, flush=True)
        kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
        kernel32.SetHandleInformation.restype = wintypes.BOOL
        if not kernel32.SetHandleInformation(request_write, 1, 0):
            error = ctypes.get_last_error()
            print(f"NATIVE_DIAGNOSTIC request_pipe_parent_noninheritable=failed win32_error={error}",
                  file=sys.stderr, flush=True)
            raise OSError(error, "SetHandleInformation(request parent) failed")
        if not kernel32.SetHandleInformation(response_read, 1, 0):
            error = ctypes.get_last_error()
            print(f"NATIVE_DIAGNOSTIC response_pipe_parent_noninheritable=failed win32_error={error}",
                  file=sys.stderr, flush=True)
            raise OSError(error, "SetHandleInformation(response parent) failed")
        child_handles = [int(request_read.value), int(response_write.value)]
        for handle in child_handles:
            os.set_handle_inheritable(handle, True)
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {"handle_list": child_handles}
        token = secrets.token_bytes(32)
        command = [str(executable), "--broker", str(child_handles[0]), str(child_handles[1]),
                   str(root), str(os.getpid()), canonical_id, str(canonical_data),
                   str(packaged_executable), executable_digest, str(lock_path)]
        print(f"NATIVE_DIAGNOSTIC process_start=attempt executable={executable} sha256={executable_digest} "
              f"arguments={command[1:]} cwd={root} parent_pid={os.getpid()} "
              f"restricted_inherited_handle_count={len(child_handles)}", file=sys.stderr, flush=True)
        process = subprocess.Popen(command, close_fds=True, startupinfo=startup,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), cwd=str(root))
        print(f"NATIVE_DIAGNOSTIC process_start=success child_pid={process.pid}", file=sys.stderr, flush=True)
        kernel32.CloseHandle(request_read); request_read = wintypes.HANDLE()
        kernel32.CloseHandle(response_write); response_write = wintypes.HANDLE()
        for handle in child_handles:
            os.set_handle_inheritable(handle, False)
        # Bootstrap token is sent only through the restricted inherited request pipe.
        written = wintypes.DWORD()
        source = ctypes.create_string_buffer(token)
        if not kernel32.WriteFile(request_write, source, len(token), ctypes.byref(written), None) \
                or written.value != len(token):
            error = ctypes.get_last_error()
            print(f"NATIVE_DIAGNOSTIC bootstrap_pipe_write=failed win32_error={error} bytes={written.value}",
                  file=sys.stderr, flush=True)
            raise OSError(error, "supervisor broker bootstrap failed")
        print(f"NATIVE_DIAGNOSTIC bootstrap_pipe_write=success bytes={written.value}",
              file=sys.stderr, flush=True)
        _wait_for_ready(process, int(response_read.value))
        result = SupervisorBroker(process, int(request_write.value), int(response_read.value),
                                token, root, canonical_id, canonical_data, executable)
        request_write = wintypes.HANDLE(); response_read = wintypes.HANDLE()
        return result
    except (OSError, ValueError, RuntimeError) as error:
        winerror = getattr(error, "winerror", None)
        print(f"NATIVE_DIAGNOSTIC broker_start=failed exception={type(error).__name__} "
              f"winerror={winerror} message={error}", file=sys.stderr, flush=True)
        try:
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        staged = locals().get("executable")
        if isinstance(staged, Path) and (process is None or process.poll() is not None):
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass
        raise BrokerUnavailable(str(error)) from error
    finally:
        for handle in (locals().get("request_read"), locals().get("request_write"),
                       locals().get("response_read"), locals().get("response_write")):
            if handle and getattr(handle, "value", None):
                kernel32.CloseHandle(handle)
