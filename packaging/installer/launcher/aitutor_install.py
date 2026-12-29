"""Independent, safe Phase 3 installation helper for AI Tutor updates.

This module is never called by normal launcher startup. It expects that the
downloaded package has already reached the download/verification layer and
re-verifies it before execution. It only replaces application directories,
never persistent model or user-data directories.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import ctypes
import hashlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
import uuid
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Mapping

try:
    from aitutor_downloader import (
        DownloadStatus,
        load_trusted_public_key,
        verify_ed25519_signature,
    )
except ImportError:
    from .aitutor_downloader import (
        DownloadStatus,
        load_trusted_public_key,
        verify_ed25519_signature,
    )

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"

BACKUP_MARGIN_BYTES = 512 * 1024 * 1024
MAX_UPDATE_PACKAGE_BYTES = 8 * 1024 * 1024 * 1024
CHECK_TIMEOUT_S = 600
INSTALL_TIMEOUT_S = 1800


class InstallStatus(str, Enum):
    INSTALLED = "installed"
    UNVERIFIED_PACKAGE = "unverified_package"
    APP_RUNNING = "app_running"
    UNSUPPORTED_PLATFORM = "unsupported_platform"
    APP_MISSING = "app_missing"
    DISK_FULL = "disk_full"
    PERMISSION_ERROR = "permission_error"
    INSTALL_FAILED = "install_failed"
    VERIFICATION_FAILED = "verification_failed"
    ROLLBACK_FAILED = "rollback_failed"
    PERSISTENT_DATA_CHANGED = "persistent_data_changed"
    INVALID_ARGUMENT = "invalid_argument"
    ROLLBACK_BLOCKED = "rollback_blocked"
    RECOVERY_UNAVAILABLE = "recovery_unavailable"


@dataclass(frozen=True)
class InstallRequest:
    package: Path
    sha256: str
    signature: str
    trusted_public_key: str | bytes | Path
    app_path: Path
    persistent_roots: tuple[Path, ...]
    log_path: Path | None
    manifest_version: str
    package_key: str
    target_platform: str
    target_architecture: str
    cleanup_package: bool = True


@dataclass(frozen=True)
class InstallResult:
    status: InstallStatus
    message: str
    backup_path: Path | None = None
    rollback_performed: bool = False


@dataclass(frozen=True)
class PersistenceEntry:
    kind: str
    size: int
    mtime_ns: int
    digest: str | None = None
    symlink_target: str | None = None
    backup_path: str | None = None
    mode: int | None = None
    uid: int | None = None
    gid: int | None = None
    xattrs: tuple[tuple[str, bytes], ...] = ()


@dataclass(frozen=True)
class PersistenceSnapshot:
    entries: dict[str, PersistenceEntry]
    roots: tuple[Path, ...]


class PersistenceSnapshotError(Exception):
    pass
RunCommand = Callable[
    [list[str], float, Mapping[str, str] | None],
    subprocess.CompletedProcess[str],
]
PortProbe = Callable[[int], bool]


class InstallLockError(Exception):
    pass


class RecoveryUnavailableError(InstallLockError):
    pass


_INSTALL_LOCK_CAPABILITY = object()


class InstallationLockLease:
    __slots__ = ("canonical_path", "_active", "_capability")

    def __init__(self, canonical_path: Path, capability: object) -> None:
        if capability is not _INSTALL_LOCK_CAPABILITY:
            raise TypeError("installation lock leases are issued only by install_lock")
        self.canonical_path = canonical_path
        self._active = True
        self._capability = capability

    def validate(self, path: Path) -> None:
        if (not self._active or self._capability is not _INSTALL_LOCK_CAPABILITY
                or self.canonical_path != path):
            raise InstallLockError("active installation lock lease required")


@dataclass(frozen=True)
class InstallationIdentity:
    canonical_app_path: Path
    installation_id: str
    owner_sid: str | None = None
    active_attempt_id: str | None = None


class RecoveryState(str, Enum):
    CLEAR = "clear"
    PREPARED = "prepared"
    INSTALLER_STARTING = "installer_starting"
    INSTALLER_RUNNING = "installer_running"
    VALIDATING = "validating"
    ROLLBACK_PENDING = "rollback_pending"
    COMPLETE = "complete"
    ROLLED_BACK = "rolled_back"
    MANUAL_RECOVERY = "manual_recovery"


RECOVERY_SCHEMA = 1


@dataclass(frozen=True)
class RecoveryRecord:
    schema_version: int
    installation_id: str
    canonical_installation_path: str
    owner_sid: str | None
    attempt_id: str
    state: RecoveryState
    job_identity: str | None
    backup_path: str
    package_path: str
    package_sha256: str
    diagnostic_log_path: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class RecoveryOutcome:
    status: str
    record: RecoveryRecord | None = None
    message: str = ""


_ACTIVE_LOCK: contextvars.ContextVar[InstallationLockLease | None] = contextvars.ContextVar("aitutor_install_lock", default=None)

_RECOVERY_LOCKS_GUARD = threading.Lock()
_RECOVERY_LOCKS: dict[str, threading.RLock] = {}


def _recovery_mutex(app_path: Path) -> threading.RLock:
    key = os.path.normcase(str(Path(os.path.abspath(app_path))))
    with _RECOVERY_LOCKS_GUARD:
        return _RECOVERY_LOCKS.setdefault(key, threading.RLock())


_RECOVERY_TRANSITIONS = {
    None: {RecoveryState.PREPARED},
    RecoveryState.CLEAR: {RecoveryState.PREPARED},
    RecoveryState.PREPARED: {RecoveryState.INSTALLER_STARTING, RecoveryState.MANUAL_RECOVERY},
    RecoveryState.INSTALLER_STARTING: {RecoveryState.INSTALLER_RUNNING, RecoveryState.MANUAL_RECOVERY},
    RecoveryState.INSTALLER_RUNNING: {RecoveryState.VALIDATING, RecoveryState.MANUAL_RECOVERY},
    RecoveryState.VALIDATING: {RecoveryState.COMPLETE, RecoveryState.ROLLBACK_PENDING, RecoveryState.MANUAL_RECOVERY},
    RecoveryState.ROLLBACK_PENDING: {RecoveryState.ROLLED_BACK, RecoveryState.MANUAL_RECOVERY},
    RecoveryState.COMPLETE: {RecoveryState.CLEAR},
    RecoveryState.ROLLED_BACK: {RecoveryState.CLEAR},
    RecoveryState.MANUAL_RECOVERY: set(),
}


def _canonical_app_path(app_path: Path, *, allow_missing: bool = False) -> Path:
    candidate = Path(os.path.abspath(app_path))
    # Reject links/reparse points in every existing component, including parents.
    _reject_reparse_components(candidate)
    if not candidate.exists() and allow_missing:
        try:
            canonical = candidate.parent.resolve(strict=True) / candidate.name
        except OSError as error:
            raise InstallLockError(f"application parent cannot be canonicalized: {app_path}: {error}") from error
    else:
        try:
            canonical = candidate.resolve(strict=True)
        except OSError as error:
            raise InstallLockError(f"application path cannot be canonicalized: {app_path}: {error}") from error
    if os.path.normcase(str(canonical)) != os.path.normcase(str(candidate)):
        raise InstallLockError(f"application path is not canonical: {app_path}")
    if not canonical.is_dir() and not (allow_missing and not canonical.exists()):
        raise InstallLockError(f"application path is not a directory: {canonical}")
    return canonical


def _reject_reparse_components(path: Path) -> None:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            item_stat = current.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(item_stat.st_mode)
                or getattr(item_stat, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise InstallLockError(f"path contains a symlink or reparse point: {current}")


def identity_metadata_path(app_path: Path) -> Path:
    return app_path.parent / f".{app_path.name}.aitutor-install.json"


def load_or_create_installation_identity(app_path: Path) -> InstallationIdentity:
    try:
        canonical = _canonical_app_path(app_path, allow_missing=True)
    except InstallLockError as error:
        raise RecoveryUnavailableError(f"installation identity path is unavailable: {error}") from error
    active_lock = _ACTIVE_LOCK.get()
    if active_lock is None or active_lock.canonical_path != canonical or not active_lock._active:
        with install_lock(canonical):
            return _load_or_create_identity_locked(canonical)
    return _load_or_create_identity_locked(canonical)


def _load_or_create_identity_locked(canonical: Path) -> InstallationIdentity:
    path = identity_metadata_path(canonical)
    if path.is_symlink():
        raise RecoveryUnavailableError(f"installation identity is a symlink: {path}")
    if path.exists():
        try:
            data = _read_state_json(path)
            if not isinstance(data, dict) or type(data.get("schema")) is not int or data.get("schema") not in (1, 2):
                raise ValueError("installation identity has invalid fields")
            expected_fields = {"schema", "installation_id", "canonical_app_path", "owner_sid"}
            if data["schema"] == 2:
                expected_fields.add("active_attempt_id")
            if set(data) != expected_fields:
                raise ValueError("installation identity has invalid fields")
            install_id = str(uuid.UUID(data["installation_id"]))
            if data.get("canonical_app_path") != str(canonical):
                raise ValueError("installation identity does not match canonical path")
            owner_sid = data.get("owner_sid")
            if owner_sid is not None and (not isinstance(owner_sid, str) or not owner_sid):
                raise ValueError("invalid owner SID")
            if WINDOWS and owner_sid != _current_owner_sid():
                raise ValueError("installation identity owner SID mismatch")
            active_attempt = data.get("active_attempt_id")
            if active_attempt is not None:
                active_attempt = str(uuid.UUID(active_attempt))
            return InstallationIdentity(canonical, install_id,
                owner_sid if isinstance(owner_sid, str) else None, active_attempt)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            raise RecoveryUnavailableError(f"installation identity is corrupt: {path}: {error}") from error
    if canonical.is_dir():
        raise RecoveryUnavailableError(
            f"identity metadata is missing for existing installation {canonical}; refusing UUID regeneration"
        )
    raise RecoveryUnavailableError(
        f"installation identity is missing for {canonical}; identity regeneration is disabled. "
        "Use explicit first-install initialization only when the application path does not exist."
    )


def initialize_installation_identity(app_path: Path) -> InstallationIdentity:
    """Initialize identity for a first install whose destination does not exist."""
    try:
        canonical = _canonical_app_path(app_path, allow_missing=True)
    except InstallLockError as error:
        raise RecoveryUnavailableError(f"installation identity path is unavailable: {error}") from error
    with install_lock(canonical):
        path = identity_metadata_path(canonical)
        if path.exists():
            return _load_or_create_identity_locked(canonical)
        if canonical.exists() or recovery_state_path(canonical).exists():
            raise RecoveryUnavailableError(
                "cannot initialize identity for an existing application or recovery journal"
            )
        identity = InstallationIdentity(canonical, str(uuid.uuid4()), _current_owner_sid(), None)
        _atomic_json(path, {
            "schema": 2, "installation_id": identity.installation_id,
            "canonical_app_path": str(canonical), "owner_sid": identity.owner_sid,
            "active_attempt_id": None,
        })
        return identity


def _persist_active_attempt(identity: InstallationIdentity, attempt_id: str | None) -> InstallationIdentity:
    if attempt_id is not None:
        attempt_id = str(uuid.UUID(attempt_id))
    _validate_active_lock(_ACTIVE_LOCK.get(), identity.canonical_app_path)
    updated = InstallationIdentity(identity.canonical_app_path, identity.installation_id,
        identity.owner_sid, attempt_id)
    _atomic_json(identity_metadata_path(identity.canonical_app_path), {
        "schema": 2, "installation_id": updated.installation_id,
        "canonical_app_path": str(updated.canonical_app_path), "owner_sid": updated.owner_sid,
        "active_attempt_id": updated.active_attempt_id,
    })
    return updated


def _current_token_sid(information_class: int) -> str:
    if not WINDOWS:
        raise OSError("Windows token information is unavailable on this platform")
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
                                            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise OSError(ctypes.get_last_error(), "OpenProcessToken failed")
    try:
        needed = wintypes.DWORD()
        advapi.GetTokenInformation(token, information_class, None, 0, ctypes.byref(needed))
        if not needed.value:
            raise OSError(ctypes.get_last_error(), "GetTokenInformation size query failed")
        buffer = ctypes.create_string_buffer(needed.value)
        if not advapi.GetTokenInformation(token, information_class, buffer, needed, ctypes.byref(needed)):
            raise OSError(ctypes.get_last_error(), "GetTokenInformation failed")
        sid = ctypes.cast(buffer, ctypes.POINTER(wintypes.LPVOID))[0]
        sid_text = wintypes.LPWSTR()
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
            raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW failed")
        try:
            return sid_text.value
        finally:
            kernel.LocalFree(ctypes.cast(sid_text, wintypes.HLOCAL))
    finally:
        kernel.CloseHandle(token)


def _current_owner_sid() -> str | None:
    """Return TOKEN_USER SID, which identifies the current process account."""
    if not WINDOWS:
        return None
    try:
        return _current_token_sid(1)  # TokenUser
    except (OSError, AttributeError):
        raise InstallLockError("could not establish current Windows user SID")


def _current_token_default_owner_sid() -> str:
    """Return TOKEN_OWNER SID, the default owner for newly created objects."""
    try:
        return _current_token_sid(4)  # TokenOwner
    except (OSError, AttributeError) as error:
        raise InstallLockError("could not establish current Windows token default owner SID") from error


def _windows_recovery_acl_snapshot(path: Path, sid: str, account: str | None = None) -> dict[str, object]:
    """Read the owner and every DACL ACE through Windows security APIs."""
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    snapshot: dict[str, object] = {
        "file_path": str(path),
        "parent_directory": str(path.parent),
        "token_user_sid": sid,
        "token_owner_sid": _current_token_default_owner_sid(),
    }
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    sid_text = wintypes.LPWSTR()
    sddl_text = wintypes.LPWSTR()
    control = wintypes.WORD()
    revision = wintypes.DWORD()
    dacl_present = wintypes.BOOL()
    dacl_defaulted = wintypes.BOOL()
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    advapi.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                                                     ctypes.POINTER(wintypes.DWORD)]
    advapi.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                                  ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    advapi.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    advapi.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi.GetAclInformation.restype = wintypes.BOOL
    advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetAce.restype = wintypes.BOOL
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL
    try:
        status = advapi.GetNamedSecurityInfoW(
            str(path), 1, 0x1 | 0x4, ctypes.byref(owner), None,
            ctypes.byref(dacl), None, ctypes.byref(descriptor),
        )
        if status:
            snapshot["security_descriptor_error"] = f"GetNamedSecurityInfoW returned {status}"
        else:
            if owner.value and advapi.ConvertSidToStringSidW(owner, ctypes.byref(sid_text)):
                snapshot["actual_owner_sid"] = sid_text.value
            if not advapi.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
                raise OSError(ctypes.get_last_error(), "GetSecurityDescriptorControl failed")
            snapshot["dacl_protected"] = bool(control.value & 0x1000)  # SE_DACL_PROTECTED
            if not advapi.GetSecurityDescriptorDacl(descriptor, ctypes.byref(dacl_present),
                                                     ctypes.byref(dacl), ctypes.byref(dacl_defaulted)):
                raise OSError(ctypes.get_last_error(), "GetSecurityDescriptorDacl failed")
            snapshot["dacl_present"] = bool(dacl_present.value)
            snapshot["dacl_is_null"] = bool(dacl_present.value and not dacl.value)
            snapshot["dacl_defaulted"] = bool(dacl_defaulted.value)
            aces: list[dict[str, object]] = []
            if dacl_present.value and dacl.value:
                class AclSizeInformation(ctypes.Structure):
                    _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD),
                                ("AclBytesFree", wintypes.DWORD)]

                size_info = AclSizeInformation()
                if not advapi.GetAclInformation(dacl, ctypes.byref(size_info), ctypes.sizeof(size_info), 2):
                    raise OSError(ctypes.get_last_error(), "GetAclInformation failed")
                for index in range(size_info.AceCount):
                    ace_ptr = ctypes.c_void_p()
                    if not advapi.GetAce(dacl, index, ctypes.byref(ace_ptr)):
                        raise OSError(ctypes.get_last_error(), f"GetAce({index}) failed")
                    raw = ctypes.cast(ace_ptr, ctypes.POINTER(ctypes.c_ubyte))
                    ace_type, ace_flags = raw[0], raw[1]
                    ace_size = int.from_bytes(bytes(raw[2:4]), "little")
                    record: dict[str, object] = {
                        "index": index, "type": ace_type, "flags": ace_flags,
                        "inherited": bool(ace_flags & 0x10), "size": ace_size,
                    }
                    # ACCESS_ALLOWED_ACE and ACCESS_DENIED_ACE have a mask followed by a SID.
                    # Object ACEs add an object-flags word and optional GUIDs before the SID.
                    if ace_type in (0, 1, 2, 9, 10):
                        mask_offset, sid_offset = 4, 8
                    elif ace_type in (5, 6, 7, 11, 12):
                        mask_offset = 4
                        object_flags = int.from_bytes(bytes(raw[8:12]), "little")
                        sid_offset = 12 + (16 if object_flags & 1 else 0) + (16 if object_flags & 2 else 0)
                    else:
                        mask_offset, sid_offset = None, None
                    if mask_offset is not None and sid_offset is not None and ace_size >= sid_offset + 8:
                        record["access_mask"] = int.from_bytes(bytes(raw[mask_offset:mask_offset + 4]), "little")
                        ace_sid = ctypes.cast(ctypes.byref(raw.contents, sid_offset), ctypes.c_void_p)
                        ace_sid_text = wintypes.LPWSTR()
                        if not advapi.ConvertSidToStringSidW(ace_sid, ctypes.byref(ace_sid_text)):
                            raise OSError(ctypes.get_last_error(), f"ConvertSidToStringSidW for ACE {index} failed")
                        try:
                            record["trustee_sid"] = ace_sid_text.value
                        finally:
                            kernel.LocalFree(ctypes.cast(ace_sid_text, wintypes.HLOCAL))
                    aces.append(record)
            snapshot["aces"] = aces
            class Trustee(ctypes.Structure):
                _fields_ = [("pMultipleTrustee", ctypes.c_void_p), ("MultipleTrusteeOperation", ctypes.c_int),
                            ("TrusteeForm", ctypes.c_int), ("TrusteeType", ctypes.c_int),
                            ("ptstrName", ctypes.c_void_p)]

            trustee_sid = ctypes.c_void_p()
            advapi.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
            advapi.ConvertStringSidToSidW.restype = wintypes.BOOL
            advapi.GetEffectiveRightsFromAclW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Trustee),
                                                          ctypes.POINTER(wintypes.DWORD)]
            advapi.GetEffectiveRightsFromAclW.restype = wintypes.DWORD
            try:
                if not advapi.ConvertStringSidToSidW(sid, ctypes.byref(trustee_sid)):
                    raise OSError(ctypes.get_last_error(), "ConvertStringSidToSidW for effective ACL check failed")
                trustee = Trustee(None, 0, 0, 1, trustee_sid)  # TRUSTEE_IS_SID, TRUSTEE_IS_USER
                effective_rights = wintypes.DWORD()
                status = advapi.GetEffectiveRightsFromAclW(dacl, ctypes.byref(trustee),
                                                           ctypes.byref(effective_rights))
                if status:
                    raise OSError(status, "GetEffectiveRightsFromAclW failed")
                snapshot["effective_acl_rights"] = effective_rights.value
            finally:
                if trustee_sid:
                    kernel.LocalFree(ctypes.cast(trustee_sid, wintypes.HLOCAL))
            sddl_length = wintypes.DWORD()
            if descriptor.value and advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, 1, 0x1 | 0x4, ctypes.byref(sddl_text), ctypes.byref(sddl_length),
            ):
                snapshot["actual_owner_and_dacl_sddl"] = sddl_text.value
            else:
                snapshot["security_descriptor_error"] = (
                    f"ConvertSecurityDescriptorToStringSecurityDescriptorW failed: {ctypes.get_last_error()}"
                )
    finally:
        if sid_text:
            kernel.LocalFree(ctypes.cast(sid_text, wintypes.HLOCAL))
        if sddl_text:
            kernel.LocalFree(ctypes.cast(sddl_text, wintypes.HLOCAL))
        if descriptor.value:
            kernel.LocalFree(ctypes.cast(descriptor, wintypes.HLOCAL))
    return snapshot


def _verify_windows_recovery_acl(path: Path, *, before: dict[str, object] | None = None) -> None:
    sid = _current_owner_sid()
    if not sid:
        raise OSError("current process user SID is unavailable for recovery-state ACL validation")
    snapshot = _windows_recovery_acl_snapshot(path, sid)
    rejection_conditions = _windows_recovery_acl_rejections(snapshot, sid)
    if rejection_conditions:
        diagnostic = {
            "rejection_conditions": rejection_conditions,
            "before_acl_change": before,
            "after_acl_change": snapshot,
        }
        raise OSError(
            "recovery state ACL grants access beyond the current owner SID; diagnostics="
            + json.dumps(diagnostic, sort_keys=True, default=str)
        )


def _windows_recovery_acl_rejections(snapshot: dict[str, object], sid: str) -> list[str]:
    """Enforce owner=TOKEN_USER and one protected, exact full-control ACE."""
    rejection: list[str] = []
    if snapshot.get("actual_owner_sid") != sid:
        rejection.append("owner_sid_does_not_match_token_user")
    if not snapshot.get("dacl_present") or snapshot.get("dacl_is_null"):
        rejection.append("dacl_missing_or_unrestricted")
    if not snapshot.get("dacl_protected"):
        rejection.append("dacl_is_not_protected")
    if snapshot.get("effective_acl_rights") != 0x001F01FF:
        rejection.append("token_user_effective_acl_rights_are_not_exact_file_full_control")
    aces = snapshot.get("aces")
    if not isinstance(aces, list) or len(aces) != 1:
        rejection.append("dacl_does_not_contain_exactly_one_ace")
        return rejection
    ace = aces[0]
    if not isinstance(ace, dict):
        rejection.append("dacl_ace_is_unparseable")
        return rejection
    if ace.get("type") != 0:
        rejection.append("dacl_ace_is_not_access_allowed")
    if ace.get("trustee_sid") != sid:
        rejection.append("dacl_ace_sid_does_not_match_token_user")
    if ace.get("access_mask") != 0x001F01FF:
        rejection.append("dacl_ace_does_not_grant_exact_file_full_control")
    if ace.get("flags") != 0 or ace.get("inherited"):
        rejection.append("dacl_ace_has_inheritance_or_special_flags")
    return rejection


def _create_windows_recovery_temp(path: Path) -> int:
    """Create a new recovery file with its owner and protected DACL at creation."""
    from ctypes import wintypes
    import msvcrt

    sid = _current_owner_sid()
    if not sid:
        raise InstallLockError("current process user SID is unavailable for recovery-state ACL setup")
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]

    descriptor = ctypes.c_void_p()
    sddl = f"O:{sid}D:P(A;;FA;;;{sid})"
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, ctypes.byref(descriptor), None,
    ):
        raise OSError(ctypes.get_last_error(), "could not construct protected recovery-state security descriptor")
    invalid_handle = wintypes.HANDLE(-1).value
    handle: object = invalid_handle
    file_created = False
    try:
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        handle = kernel.CreateFileW(
            str(path), 0x40000000, 0x7, ctypes.byref(attributes), 1, 0x80 | 0x00200000, None,
        )
        handle_value = handle if isinstance(handle, int) else handle.value
        if handle_value is None or handle_value == invalid_handle:
            raise OSError(ctypes.get_last_error(), "CreateFileW with protected recovery-state DACL failed")
        file_created = True
        fd = msvcrt.open_osfhandle(handle_value, os.O_WRONLY | os.O_BINARY)
        handle = invalid_handle
        return fd
    except BaseException as error:
        handle_value = handle if isinstance(handle, int) else getattr(handle, "value", None)
        close_error: OSError | None = None
        if handle_value is not None and handle_value != invalid_handle:
            if not kernel.CloseHandle(handle_value):
                close_error = OSError(ctypes.get_last_error(), "CloseHandle failed after recovery file creation error")
            handle = invalid_handle
        cleanup_error: OSError | None = None
        if file_created:
            try:
                path.unlink(missing_ok=True)
            except OSError as unlink_error:
                cleanup_error = unlink_error
        if close_error or cleanup_error:
            details = "; ".join(str(item) for item in (close_error, cleanup_error) if item)
            raise OSError(f"recovery temporary-file creation failed and cleanup was incomplete: {details}") from error
        raise
    finally:
        handle_value = handle if isinstance(handle, int) else getattr(handle, "value", None)
        if handle_value is not None and handle_value != invalid_handle:
            kernel.CloseHandle(handle_value)
        kernel.LocalFree(ctypes.cast(descriptor, wintypes.HLOCAL))


def _atomic_json(target: Path, data: dict[str, object]) -> None:
    _reject_reparse_components(target.parent)
    if target.is_symlink():
        raise InstallLockError(f"state path is a symlink: {target}")
    if target.exists() and not target.is_file():
        raise InstallLockError(f"state path is not a regular file: {target}")
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    if WINDOWS:
        try:
            fd = _create_windows_recovery_temp(temporary)
        except (OSError, AttributeError) as error:
            raise InstallLockError(f"could not secure recovery state ACL at creation: {error}") from error
    else:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        if WINDOWS:
            try:
                _verify_windows_recovery_acl(temporary)
                secured_fd = os.open(temporary, os.O_RDWR)
                try:
                    os.fsync(secured_fd)
                finally:
                    os.close(secured_fd)
            except (OSError, AttributeError) as error:
                raise InstallLockError(f"could not secure recovery state ACL: {error}") from error
        if WINDOWS:
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
            kernel.MoveFileExW.restype = wintypes.BOOL
            if not kernel.MoveFileExW(str(temporary), str(target), 0x1 | 0x8):
                raise OSError(ctypes.get_last_error(), "atomic write-through state replacement failed")
        else:
            os.replace(temporary, target)
        if hasattr(os, "O_DIRECTORY"):
            directory_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def recovery_state_path(app_path: Path) -> Path:
    return app_path.parent / f".{app_path.name}.aitutor-recovery.json"


def _read_state_json(path: Path) -> object:
    _reject_reparse_components(path.parent)
    try:
        before = path.lstat()
    except OSError:
        raise
    if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError("state record must be a non-linked regular file with one link")
    attributes = getattr(before, "st_file_attributes", 0)
    if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise ValueError("state record is a Windows reparse point")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or opened.st_dev != before.st_dev or opened.st_ino != before.st_ino):
            raise ValueError("state record changed while opening")
        if WINDOWS:
            _verify_windows_recovery_acl(path)
        def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
            result: dict[str, object] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"duplicate persisted field: {key}")
                result[key] = value
            return result

        with os.fdopen(fd, "r", encoding="utf-8", closefd=False) as handle:
            return json.load(handle, object_pairs_hook=unique_fields)
    finally:
        os.close(fd)


def _validate_state_path(value: object, field: str, installation_path: Path, *, backup: bool = False) -> str:
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError(f"invalid {field}")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError(f"invalid {field}")
    if str(path) != value:
        raise ValueError(f"{field} is not canonical")
    if backup:
        parent = path.parent.resolve(strict=True)
        expected_prefix = f".{installation_path.name}.aitutor-update-backup-"
        if parent != installation_path.parent or not path.name.startswith(expected_prefix):
            raise ValueError("backup path does not match installation sibling naming")
        suffix = path.name.removeprefix(expected_prefix)
        if len(suffix) != 32 or any(char not in "0123456789abcdef" for char in suffix):
            raise ValueError("invalid backup path")
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError("backup path is linked or not a directory")
        if path.exists():
            backup_stat = path.lstat()
            if getattr(backup_stat, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                raise ValueError("backup path is a reparse point")
    else:
        parent = path.parent.resolve(strict=True)
        if parent != path.parent:
            raise ValueError(f"{field} parent is not canonical")
        try:
            item_stat = path.lstat()
        except FileNotFoundError:
            item_stat = None
        if item_stat is not None and (stat.S_ISLNK(item_stat.st_mode) or item_stat.st_nlink != 1
                or getattr(item_stat, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise ValueError(f"{field} is linked or a reparse point")
    return str(path)


def _record_from_dict(data: object, identity: InstallationIdentity) -> RecoveryRecord:
    if not isinstance(data, dict) or set(data) != {
        "schema_version", "installation_id", "canonical_installation_path", "owner_sid", "attempt_id", "state",
        "job_identity", "backup_path", "package_path", "package_sha256", "diagnostic_log_path",
        "created_at", "updated_at",
    }:
        raise ValueError("recovery record has invalid fields")
    if type(data["schema_version"]) is not int or data["schema_version"] != RECOVERY_SCHEMA:
        raise ValueError("unsupported recovery schema")
    if (data["installation_id"] != identity.installation_id
            or data["canonical_installation_path"] != str(identity.canonical_app_path)
            or data["owner_sid"] != identity.owner_sid):
        raise ValueError("recovery record identity mismatch")
    attempt = str(uuid.UUID(data["attempt_id"]))
    digest = data["package_sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest.lower()):
        raise ValueError("invalid package SHA-256")
    state = RecoveryState(data["state"])
    backup_path = _validate_state_path(data["backup_path"], "backup_path", identity.canonical_app_path, backup=True)
    package_path = _validate_state_path(data["package_path"], "package_path", identity.canonical_app_path)
    job_identity = data["job_identity"]
    if job_identity is not None and (not isinstance(job_identity, str) or not job_identity or len(job_identity) > 256):
        raise ValueError("invalid job_identity")
    diagnostic_path = data["diagnostic_log_path"]
    if diagnostic_path is not None:
        diagnostic_path = _validate_state_path(diagnostic_path, "diagnostic_log_path", identity.canonical_app_path)
    parsed_times = []
    for key in ("created_at", "updated_at"):
        if not isinstance(data[key], str):
            raise ValueError(f"invalid {key}")
        parsed = datetime.fromisoformat(data[key].replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{key} must include a timezone")
        parsed_times.append(parsed)
    if parsed_times[1] < parsed_times[0]:
        raise ValueError("updated_at precedes created_at")
    return RecoveryRecord(RECOVERY_SCHEMA, identity.installation_id, str(identity.canonical_app_path),
        identity.owner_sid, attempt, state, job_identity, backup_path, package_path, digest.lower(),
        diagnostic_path, data["created_at"], data["updated_at"])


def read_recovery_state(app_path: Path, identity: InstallationIdentity | None = None) -> RecoveryOutcome:
    persisted_identity = load_or_create_installation_identity(app_path)
    if (identity is not None and (identity.installation_id != persisted_identity.installation_id
            or identity.canonical_app_path != persisted_identity.canonical_app_path
            or identity.owner_sid != persisted_identity.owner_sid)):
        raise RecoveryUnavailableError("installation identity changed while reading recovery state")
    identity = persisted_identity
    path = recovery_state_path(identity.canonical_app_path)
    try:
        path.lstat()
    except FileNotFoundError:
        if identity.active_attempt_id is not None:
            raise RecoveryUnavailableError("active attempt marker exists but recovery record is missing")
        return RecoveryOutcome("clear")
    try:
        import json

        if not path.is_file():
            raise ValueError("recovery record is not a regular file")
        record = _record_from_dict(_read_state_json(path), identity)
        if identity.active_attempt_id != record.attempt_id:
            raise ValueError("installation active-attempt marker does not match recovery record")
        return RecoveryOutcome("unresolved", record, "manual recovery required")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        raise RecoveryUnavailableError(f"recovery state is unreadable or corrupt: {path}; manual recovery required: {error}") from error


def transition_recovery_state(identity: InstallationIdentity, state: RecoveryState, *, lock: InstallationLockLease, attempt_id: str,
                              backup_path: Path, package_path: Path, package_sha256: str,
                              diagnostic_log_path: Path | None = None, job_identity: str | None = None) -> RecoveryRecord:
    _validate_active_lock(lock, identity.canonical_app_path)
    # Lock order is always OS installation lock, then this in-process mutex.
    with _recovery_mutex(identity.canonical_app_path):
        return _transition_recovery_state_locked(identity, state, lock=lock, attempt_id=attempt_id,
            backup_path=backup_path, package_path=package_path, package_sha256=package_sha256,
            diagnostic_log_path=diagnostic_log_path, job_identity=job_identity)


def _transition_recovery_state_locked(identity: InstallationIdentity, state: RecoveryState, *, lock: InstallationLockLease, attempt_id: str,
                                      backup_path: Path, package_path: Path, package_sha256: str,
                                      diagnostic_log_path: Path | None = None, job_identity: str | None = None) -> RecoveryRecord:
    _validate_active_lock(lock, identity.canonical_app_path)
    if not isinstance(state, RecoveryState):
        raise InstallLockError("recovery state must be a RecoveryState value")
    if state in {RecoveryState.VALIDATING, RecoveryState.COMPLETE, RecoveryState.ROLLED_BACK}:
        raise RecoveryUnavailableError("this transition requires a trusted platform supervisor; no supervisor is installed")
    outcome = read_recovery_state(identity.canonical_app_path, identity)
    identity = load_or_create_installation_identity(identity.canonical_app_path)
    previous = outcome.record
    if state not in _RECOVERY_TRANSITIONS[previous.state if previous else None]:
        raise InstallLockError(f"invalid recovery transition to {state.value}; manual recovery required")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if not isinstance(package_sha256, str) or len(package_sha256) != 64 or any(c not in "0123456789abcdef" for c in package_sha256.lower()):
        raise InstallLockError("invalid package SHA-256")
    if previous and (previous.installation_id != identity.installation_id
                     or previous.owner_sid != identity.owner_sid
                     or previous.package_sha256 != package_sha256.lower()
                     or previous.package_path != str(package_path)
                     or identity.active_attempt_id != previous.attempt_id):
        raise InstallLockError("recovery identity, owner, package or digest cannot change during an attempt")
    initialize_attempt_marker = state == RecoveryState.PREPARED
    if initialize_attempt_marker:
        if previous is not None or identity.active_attempt_id is not None:
            raise InstallLockError("an attempt is already active for this installation")
    record = RecoveryRecord(RECOVERY_SCHEMA, identity.installation_id, str(identity.canonical_app_path),
        identity.owner_sid, str(uuid.UUID(attempt_id)), state, job_identity, str(backup_path), str(package_path), package_sha256.lower(),
        str(diagnostic_log_path) if diagnostic_log_path else None, previous.created_at if previous else now, now)
    if previous and (previous.attempt_id != record.attempt_id or previous.backup_path != record.backup_path):
        raise InstallLockError("recovery attempt identity cannot change")
    payload = asdict(record) | {"state": record.state.value}
    if _record_from_dict(payload, identity) != record:
        raise InstallLockError("recovery transition did not produce a valid record")
    if initialize_attempt_marker:
        identity = _persist_active_attempt(identity, record.attempt_id)
    _atomic_json(recovery_state_path(identity.canonical_app_path), payload)
    if _record_from_dict(_read_state_json(recovery_state_path(identity.canonical_app_path)), identity) != record:
        raise InstallLockError("published recovery record did not verify")
    return record


def operation_permitted(app_path: Path, identity: InstallationIdentity | None = None) -> bool:
    return read_recovery_state(app_path, identity).record is None


def finalize_recovery_state(app_path: Path, *, attempt_id: str, lock: InstallationLockLease,
                            identity: InstallationIdentity | None = None) -> None:
    """Refuse terminal finalization until a trusted platform supervisor exists."""
    identity = identity or load_or_create_installation_identity(app_path)
    _validate_active_lock(lock, identity.canonical_app_path)
    raise RecoveryUnavailableError(
        f"attempt {attempt_id} cannot be finalized without trusted supervisor authorization"
    )


def resolve_manual_recovery(
    app_path: Path, *, attempt_id: str, operator: str, resolution: str, details: str,
    operator_attests_processes_stopped: bool, lock: InstallationLockLease,
    identity: InstallationIdentity | None = None,
) -> Path:
    """Record an operator decision without authorizing resumption or cleanup."""
    identity = identity or load_or_create_installation_identity(app_path)
    _validate_active_lock(lock, identity.canonical_app_path)
    with _recovery_mutex(identity.canonical_app_path):
        return _record_manual_recovery_decision(app_path, attempt_id=attempt_id, operator=operator,
            resolution=resolution, details=details,
            operator_attests_processes_stopped=operator_attests_processes_stopped,
            lock=lock, identity=identity)


def _record_manual_recovery_decision(
    app_path: Path, *, attempt_id: str, operator: str, resolution: str, details: str,
    operator_attests_processes_stopped: bool, lock: InstallationLockLease,
    identity: InstallationIdentity,
) -> Path:
    if type(operator_attests_processes_stopped) is not bool or not operator_attests_processes_stopped:
        raise InstallLockError("manual operator must record an explicit process-stop attestation")
    if not isinstance(operator, str) or not operator.strip() or not isinstance(details, str) or not details.strip():
        raise InstallLockError("manual recovery requires operator identity and non-empty audit details")
    if resolution not in {"restored_backup", "accepted_current_install"}:
        raise InstallLockError("unsupported manual recovery resolution")
    audit_path = recovery_state_path(identity.canonical_app_path).with_name(
        f".{identity.canonical_app_path.name}.aitutor-recovery-{attempt_id}.resolved.json"
    )
    attempt_id = str(uuid.UUID(attempt_id))
    outcome = read_recovery_state(app_path, identity)
    identity = load_or_create_installation_identity(identity.canonical_app_path)
    record = outcome.record
    if record is None:
        raise InstallLockError("manual recovery decision requires an unresolved manual recovery record")
    if (record.attempt_id != attempt_id or identity.active_attempt_id != attempt_id
            or record.state != RecoveryState.MANUAL_RECOVERY):
        raise InstallLockError("manual recovery resolution does not match an unresolved manual attempt")
    audit = {
        "schema_version": 1, "installation_id": identity.installation_id,
        "canonical_installation_path": str(identity.canonical_app_path), "owner_sid": identity.owner_sid,
        "attempt_id": attempt_id, "operator": operator.strip(), "resolution": resolution,
        "details": details.strip(), "operator_attests_processes_stopped": True,
        "resolved_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    try:
        existing_audit = _read_state_json(audit_path)
    except FileNotFoundError:
        existing_audit = None
    if existing_audit is None:
        _atomic_json(audit_path, audit)
    elif (not isinstance(existing_audit, dict)
          or any(existing_audit.get(key) != audit[key] for key in audit if key != "resolved_at")):
        raise RecoveryUnavailableError("manual recovery audit entry conflicts with this resolution")
    # The receipt records operator input only. Keep journal and active marker
    # intact; a later trusted recovery procedure must separately authorize resume.
    return audit_path


def _fsync_directory(path: Path) -> None:
    if hasattr(os, "O_DIRECTORY"):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _validate_active_lock(lock: InstallationLockLease, path: Path) -> None:
    if _ACTIVE_LOCK.get() is not lock:
        raise InstallLockError("the current installation lock context is required")
    lock.validate(path)


def installation_lock_path(app_path: Path) -> Path:
    """Return the canonical lock pathname shared with native supervisors."""
    canonical = _canonical_app_path(Path(app_path), allow_missing=True)
    return canonical.parent / ".aitutor-update.lock"


@contextlib.contextmanager
def install_lock(app_path: Path):
    lock_path = installation_lock_path(app_path)
    handle = None
    acquiring_windows_lock = False
    try:
        app_path.parent.mkdir(parents=True, exist_ok=True)
        if _is_symlink(lock_path):
            raise PermissionError(f"updater lock is a symlink: {lock_path}")
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(lock_path, flags, 0o600)
        handle = os.fdopen(fd, "a+b")
        opened_stat = os.fstat(handle.fileno())
        path_stat = lock_path.lstat()
        if (stat.S_ISLNK(path_stat.st_mode) or path_stat.st_nlink != 1
                or getattr(path_stat, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                or (opened_stat.st_dev, opened_stat.st_ino) != (path_stat.st_dev, path_stat.st_ino)):
            raise PermissionError(f"updater lock changed or is linked: {lock_path}")
        if WINDOWS:
            import msvcrt

            handle.seek(0)
            acquiring_windows_lock = True
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        if handle is not None:
            handle.close()
        raise InstallLockError(
            f"another AI Tutor updater is already installing: {lock_path}"
        ) from error
    except PermissionError as error:
        if handle is not None:
            handle.close()
        if WINDOWS and acquiring_windows_lock:
            raise InstallLockError(
                f"another AI Tutor updater is already installing: {lock_path}"
            ) from error
        raise InstallLockError(
            f"could not open updater lock due to permissions: {lock_path}: {error}"
        ) from error
    except OSError as error:
        if handle is not None:
            handle.close()
        raise InstallLockError(
            f"could not open or acquire updater lock {lock_path}: {error}"
        ) from error
    canonical = Path(os.path.abspath(app_path))
    lease = InstallationLockLease(canonical, _INSTALL_LOCK_CAPABILITY)
    token = _ACTIVE_LOCK.set(lease)
    try:
        yield lease
    finally:
        _ACTIVE_LOCK.reset(token)
        lease._active = False
        try:
            if WINDOWS:
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


class WindowsJobAccounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", ctypes.c_uint32),
        ("TotalProcesses", ctypes.c_uint32),
        ("ActiveProcesses", ctypes.c_uint32),
        ("TotalTerminatedProcesses", ctypes.c_uint32),
    ]


class WindowsStartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("lpReserved", ctypes.c_void_p),
        ("lpDesktop", ctypes.c_void_p),
        ("lpTitle", ctypes.c_void_p),
        ("dwX", ctypes.c_uint32), ("dwY", ctypes.c_uint32),
        ("dwXSize", ctypes.c_uint32), ("dwYSize", ctypes.c_uint32),
        ("dwXCountChars", ctypes.c_uint32), ("dwYCountChars", ctypes.c_uint32),
        ("dwFillAttribute", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
        ("wShowWindow", ctypes.c_uint16), ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", ctypes.c_void_p),
        ("hStdOutput", ctypes.c_void_p), ("hStdError", ctypes.c_void_p),
    ]


class WindowsProcessInformation(ctypes.Structure):
    _fields_ = [("hProcess", ctypes.c_void_p), ("hThread", ctypes.c_void_p),
                ("dwProcessId", ctypes.c_uint32), ("dwThreadId", ctypes.c_uint32)]


class WindowsJobBasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class WindowsIoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class WindowsJobExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", WindowsJobBasicLimitInformation),
        ("IoInfo", WindowsIoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _set_windows_api_signature(
    kernel32: object,
    name: str,
    argtypes: list[object],
    restype: object,
) -> None:
    function = getattr(kernel32, name, None)
    if function is None:
        return
    try:
        function.argtypes = argtypes
        function.restype = restype
    except (AttributeError, TypeError):
        pass


def configure_windows_job(kernel32: object, job: object) -> bool:
    import ctypes
    from ctypes import wintypes

    if not job:
        return False
    _set_windows_api_signature(
        kernel32,
        "SetInformationJobObject",
        [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD],
        wintypes.BOOL,
    )
    limits = WindowsJobExtendedLimitInformation()
    limits.BasicLimitInformation.LimitFlags = 0x2000
    return bool(kernel32.SetInformationJobObject(
        job,
        9,
        ctypes.byref(limits),
        ctypes.sizeof(limits),
    ))


def assign_windows_process(kernel32: object, job: object, pid: int) -> bool:
    from ctypes import wintypes

    if not job:
        return False
    _set_windows_api_signature(
        kernel32,
        "OpenProcess",
        [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
        wintypes.HANDLE,
    )
    _set_windows_api_signature(
        kernel32,
        "AssignProcessToJobObject",
        [wintypes.HANDLE, wintypes.HANDLE],
        wintypes.BOOL,
    )
    _set_windows_api_signature(
        kernel32,
        "CloseHandle",
        [wintypes.HANDLE],
        wintypes.BOOL,
    )
    process_handle = kernel32.OpenProcess(0x0001 | 0x0200, False, pid)
    if not _is_valid_windows_handle(process_handle):
        return False
    try:
        return bool(kernel32.AssignProcessToJobObject(job, process_handle))
    finally:
        kernel32.CloseHandle(process_handle)


def _is_valid_windows_handle(handle: object) -> bool:
    """Recognize null and pointer-sized INVALID_HANDLE_VALUE representations."""
    if handle is None:
        return False
    try:
        value = int(handle)
    except (TypeError, ValueError):
        return bool(handle)
    pointer_bits = ctypes.sizeof(ctypes.c_void_p) * 8
    invalid_value = (1 << pointer_bits) - 1
    return value != 0 and (value & invalid_value) != invalid_value


def terminate_windows_job(kernel32: object, job: object) -> bool:
    from ctypes import wintypes

    if not job:
        return False
    _set_windows_api_signature(
        kernel32,
        "TerminateJobObject",
        [wintypes.HANDLE, wintypes.UINT],
        wintypes.BOOL,
    )
    return bool(kernel32.TerminateJobObject(job, 124))


def windows_job_active_processes(kernel32: object, job: object) -> int | None:
    import ctypes
    from ctypes import wintypes

    if not job:
        return None
    _set_windows_api_signature(
        kernel32,
        "QueryInformationJobObject",
        [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ],
        wintypes.BOOL,
    )
    accounting = WindowsJobAccounting()
    returned = wintypes.DWORD()
    if not kernel32.QueryInformationJobObject(
        job,
        1,
        ctypes.byref(accounting),
        ctypes.sizeof(accounting),
        ctypes.byref(returned),
    ):
        return None
    return int(accounting.ActiveProcesses)


def close_windows_handle(kernel32: object, handle: object) -> bool:
    from ctypes import wintypes

    if not handle:
        return False
    _set_windows_api_signature(
        kernel32,
        "CloseHandle",
        [wintypes.HANDLE],
        wintypes.BOOL,
    )
    return bool(kernel32.CloseHandle(handle))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def default_run_command(
    args: list[str],
    timeout: float,
    environ: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one command synchronously without claiming process-tree ownership."""
    return subprocess.run(
        args, capture_output=True, text=True, timeout=timeout,
        env=dict(environ) if environ is not None else None, check=False,
    )

def default_port_probe(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def ensure_processes_stopped(
    port_probe: PortProbe = default_port_probe,
    persistent_roots: tuple[Path, ...] = (),
) -> InstallResult | None:
    for port in (8756, 11435):
        if port_probe(port):
            return InstallResult(
                InstallStatus.APP_RUNNING,
                f"AI Tutor process is still reachable on localhost:{port}",
            )
    if MACOS:
        for root in persistent_roots:
            lock_path = root / "launcher.lock"
            if not lock_path.is_file():
                continue
            try:
                import fcntl

                handle = lock_path.open("a+")
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    handle.close()
                    return InstallResult(
                        InstallStatus.APP_RUNNING,
                        "AI Tutor launcher lock is still held",
                    )
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()
            except OSError:
                continue
    if WINDOWS:
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.CreateMutexW(None, False, "Global\\AITutor-Test.Launcher")
            if handle:
                try:
                    if ctypes.get_last_error() == 183:
                        return InstallResult(
                            InstallStatus.APP_RUNNING,
                            "AI Tutor launcher mutex is still held",
                        )
                finally:
                    kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            pass
    return None


def default_windows_app_path(environ: Mapping[str, str] | None = None) -> Path:
    values = environ if environ is not None else os.environ
    local = values.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Programs" / "AITutor-Test"


def default_macos_app_path() -> Path:
    return Path.home() / "Applications" / "AI Tutor (test build).app"


def default_persistent_roots(environ: Mapping[str, str] | None = None) -> tuple[Path, ...]:
    values = environ if environ is not None else os.environ
    if WINDOWS:
        local = values.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return (base / "AITutor-Test",)
    return (Path.home() / "Library" / "Application Support" / "AITutor-Test",)


def _is_symlink(path: Path) -> bool:
    try:
        return path.is_symlink()
    except OSError:
        return True


def _xattrs(path: Path) -> tuple[tuple[str, bytes], ...]:
    if not hasattr(os, "listxattr"):
        return ()
    try:
        names = sorted(os.listxattr(path, follow_symlinks=False))
        return tuple((name, os.getxattr(path, name, follow_symlinks=False)) for name in names)
    except (AttributeError, OSError):
        return ()


def _path_metadata(path: Path) -> tuple[int, int, int, tuple[tuple[str, bytes], ...]]:
    stat = path.stat(follow_symlinks=False)
    return stat.st_mode & 0xFFFF, getattr(stat, "st_uid", -1), getattr(stat, "st_gid", -1), _xattrs(path)


def restore_path_metadata(path: Path, entry: PersistenceEntry) -> None:
    if entry.mode is not None:
        try:
            os.chmod(path, entry.mode, follow_symlinks=False)
        except (NotImplementedError, OSError):
            pass
    if hasattr(os, "lchown") and entry.uid is not None and entry.uid >= 0:
        try:
            os.lchown(path, entry.uid, entry.gid if entry.gid is not None else -1)
        except (AttributeError, PermissionError, OSError):
            pass
    if hasattr(os, "setxattr"):
        for name, value in entry.xattrs:
            try:
                os.setxattr(path, name, value, follow_symlinks=False)
            except (AttributeError, PermissionError, OSError):
                pass


def _safe_backup_name(app_path: Path) -> Path:
    return app_path.with_name(
        f".{app_path.name}.aitutor-update-backup-{uuid.uuid4().hex}"
    )


def _snapshot_file(path: Path, backup_root: Path | None = None) -> PersistenceEntry:
    stat = path.stat()
    mode, uid, gid, xattrs = _path_metadata(path)
    digest = None
    backup_path = None
    relative = path.as_posix().lower()
    if backup_root is not None:
        digest = _sha256_file(path)
        backup = backup_root / (hashlib.sha256(str(path).encode("utf-8")).hexdigest())
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        shutil.copystat(path, backup, follow_symlinks=True)
        backup_path = str(backup)
    return PersistenceEntry(
        "file",
        stat.st_size,
        stat.st_mtime_ns,
        digest,
        None,
        backup_path,
        mode,
        uid,
        gid,
        xattrs,
    )


def _is_expected_macos_postinstall_path(path: Path, roots: tuple[Path, ...]) -> bool:
    if not MACOS:
        return False
    for root in roots:
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            continue
        if relative in ("data/user-library.db", "data/tutor.db"):
            return True
    return False


def _protected_persistent_path(path: Path, roots: tuple[Path, ...]) -> bool:
    lower = path.as_posix().lower()
    excluded = (
        "/logs/",
        "/log/",
        "/browser/",
        "/cache/",
        "/.cache/",
        "/application support/google/",
    )
    if any(marker in f"/{lower.strip('/')}/" for marker in excluded):
        return False
    for root in roots:
        try:
            relative = path.relative_to(root).parts
        except ValueError:
            continue
        if relative:
            top = relative[0].lower()
            if top in ("data", "models", "config", "profiles", "ollama", "model"):
                return True
    return False


def snapshot_persistent_roots(
    roots: Iterable[Path],
    backup_root: Path | None = None,
) -> PersistenceSnapshot:
    snapshot_entries: dict[str, PersistenceEntry] = {}
    root_paths = tuple(Path(root) for root in roots)
    try:
        for root in root_paths:
            if not root.exists():
                continue
            if _is_symlink(root):
                snapshot_entries[str(root)] = PersistenceEntry(
                    "symlink", 0, 0, None, str(root.resolve(strict=False)),
                )
                continue
            root_stat = root.stat()
            mode, uid, gid, xattrs = _path_metadata(root)
            snapshot_entries[str(root)] = PersistenceEntry(
                "directory", root_stat.st_size, root_stat.st_mtime_ns,
                None, None, None, mode, uid, gid, xattrs,
            )
            for path in sorted(root.rglob("*"), key=lambda item: str(item)):
                if not _protected_persistent_path(path, root_paths):
                    continue
                if _is_symlink(path):
                    try:
                        target = os.readlink(path)
                    except OSError:
                        target = ""
                    target_path = Path(target)
                    if not target_path.is_absolute():
                        target_path = path.parent / target_path
                    target_size = 0
                    target_mtime = 0
                    target_digest = None
                    if target_path.is_file():
                        target_stat = target_path.stat()
                        target_size = target_stat.st_size
                        target_mtime = target_stat.st_mtime_ns
                        if target_size <= 256 * 1024 * 1024:
                            target_digest = _sha256_file(target_path)
                    snapshot_entries[str(path)] = PersistenceEntry(
                        "symlink",
                        target_size,
                        target_mtime,
                        target_digest,
                        target,
                        None,
                        None,
                        None,
                        None,
                        (),
                    )
                    continue
                if path.is_dir():
                    stat = path.stat()
                    mode, uid, gid, xattrs = _path_metadata(path)
                    snapshot_entries[str(path)] = PersistenceEntry(
                        "directory",
                        stat.st_size,
                        stat.st_mtime_ns,
                        None,
                        None,
                        None,
                        mode,
                        uid,
                        gid,
                        xattrs,
                    )
                elif path.is_file():
                    snapshot_entries[str(path)] = _snapshot_file(path, backup_root)
    except (OSError, shutil.Error) as error:
        raise PersistenceSnapshotError(f"could not stage persistent rollback data: {error}") from error
    return PersistenceSnapshot(snapshot_entries, root_paths)


def verify_persistent_roots(
    before: PersistenceSnapshot,
) -> InstallResult | None:
    try:
        current = snapshot_persistent_roots(before.roots)
    except PersistenceSnapshotError as error:
        return InstallResult(
            InstallStatus.PERSISTENT_DATA_CHANGED,
            str(error),
        )
    for raw_path in set(current.entries) - set(before.entries):
        if _is_expected_macos_postinstall_path(Path(raw_path), before.roots):
            continue
        return InstallResult(
            InstallStatus.PERSISTENT_DATA_CHANGED,
            f"new persistent path appeared: {raw_path}",
        )
    for raw_path, expected in before.entries.items():
        path = Path(raw_path)
        actual_entry = current.entries.get(raw_path)
        if actual_entry is None:
            return InstallResult(
                InstallStatus.PERSISTENT_DATA_CHANGED,
                f"persistent path disappeared: {path}",
            )
        if not path.exists() and not path.is_symlink():
            return InstallResult(
                InstallStatus.PERSISTENT_DATA_CHANGED,
                f"persistent path disappeared: {path}",
            )
        if _is_symlink(path):
            if expected.kind != "symlink":
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent path became a symlink: {path}",
                )
            try:
                target = os.readlink(path)
            except OSError:
                target = ""
            if target != expected.symlink_target:
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent symlink changed target: {path}",
                )
            target_path = Path(target)
            if not target_path.is_absolute():
                target_path = path.parent / target_path
            if target_path.is_file():
                target_stat = target_path.stat()
                if target_stat.st_size != expected.size or target_stat.st_mtime_ns != expected.mtime_ns:
                    return InstallResult(
                        InstallStatus.PERSISTENT_DATA_CHANGED,
                        f"external persistent symlink target changed: {target_path}",
                    )
                if expected.digest is not None:
                    if _sha256_file(target_path) != expected.digest:
                        return InstallResult(
                            InstallStatus.PERSISTENT_DATA_CHANGED,
                            f"external persistent symlink target content changed: {target_path}",
                        )
            elif expected.size != 0 or expected.mtime_ns != 0:
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"external persistent symlink target disappeared: {target_path}",
                )
            continue
        if expected.kind == "directory":
            if not path.is_dir():
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent directory changed type: {path}",
                )
            stat = path.stat(follow_symlinks=False)
            if expected.mode is not None and (stat.st_mode & 0xFFFF) != expected.mode:
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent directory mode changed: {path}",
                )
            if hasattr(stat, "st_uid") and expected.uid is not None:
                if stat.st_uid != expected.uid or getattr(stat, "st_gid", -1) != expected.gid:
                    return InstallResult(
                        InstallStatus.PERSISTENT_DATA_CHANGED,
                        f"persistent directory ownership changed: {path}",
                    )
            if _xattrs(path) != expected.xattrs:
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent directory metadata changed: {path}",
                )
            continue
        if not path.is_file():
            return InstallResult(
                InstallStatus.PERSISTENT_DATA_CHANGED,
                f"persistent file changed type: {path}",
            )
        actual_stat = path.stat()
        if (
            actual_stat.st_size != expected.size
            or actual_stat.st_mtime_ns != expected.mtime_ns
        ):
            return InstallResult(
                InstallStatus.PERSISTENT_DATA_CHANGED,
                f"persistent file changed: {path}",
            )
        if expected.mode is not None and (actual_stat.st_mode & 0xFFFF) != expected.mode:
            return InstallResult(
                InstallStatus.PERSISTENT_DATA_CHANGED,
                f"persistent file mode changed: {path}",
            )
        if hasattr(actual_stat, "st_uid") and expected.uid is not None:
            if actual_stat.st_uid != expected.uid or getattr(actual_stat, "st_gid", -1) != expected.gid:
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent file ownership changed: {path}",
                )
        if _xattrs(path) != expected.xattrs:
            return InstallResult(
                InstallStatus.PERSISTENT_DATA_CHANGED,
                f"persistent file extended metadata changed: {path}",
            )
        if expected.digest is not None:
            actual_digest = _sha256_file(path)
            if actual_digest != expected.digest:
                return InstallResult(
                    InstallStatus.PERSISTENT_DATA_CHANGED,
                    f"persistent file content changed: {path}",
                )
    return None


def restore_persistent_roots(before: PersistenceSnapshot) -> InstallResult | None:
    """Restore snapshotted files and remove newly created persistent entries."""
    try:
        current = snapshot_persistent_roots(before.roots)
    except PersistenceSnapshotError as error:
        return InstallResult(
            InstallStatus.ROLLBACK_FAILED,
            str(error),
        )
    for raw_path, expected in before.entries.items():
        path = Path(raw_path)
        if expected.kind == "symlink":
            try:
                if path.is_symlink() or path.exists():
                    if path.is_dir() and not path.is_symlink():
                        shutil.rmtree(path)
                    else:
                        path.unlink(missing_ok=True)
                if expected.symlink_target is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.symlink_to(expected.symlink_target)
                restore_path_metadata(path, expected)
            except OSError as error:
                return InstallResult(
                    InstallStatus.ROLLBACK_FAILED,
                    f"could not restore persistent symlink {path}: {error}",
                )
            continue
        if expected.kind == "directory":
            try:
                restore_path_metadata(path, expected)
            except OSError as error:
                return InstallResult(
                    InstallStatus.ROLLBACK_FAILED,
                    f"could not restore persistent directory metadata {path}: {error}",
                )
            continue
        if expected.backup_path:
            backup = Path(expected.backup_path)
            if not backup.is_file():
                continue
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_name(f".{path.name}.aitutor-rollback")
                shutil.copy2(backup, temporary)
                os.replace(temporary, path)
                restore_path_metadata(path, expected)
            except OSError as error:
                return InstallResult(
                    InstallStatus.ROLLBACK_FAILED,
                    f"could not restore persistent file {path}: {error}",
                )
    for raw_path in sorted(set(current.entries) - set(before.entries), reverse=True):
        path = Path(raw_path)
        if _is_expected_macos_postinstall_path(path, before.roots):
            continue
        return InstallResult(
            InstallStatus.ROLLBACK_BLOCKED,
            f"installer created unknown persistent path; it was left untouched: {path}",
        )
    return None


def _verify_package(
    request: InstallRequest,
) -> InstallResult | None:
    if not request.package.is_file() or request.package.is_symlink():
        return InstallResult(
            InstallStatus.UNVERIFIED_PACKAGE,
            f"package is missing or unsafe: {request.package}",
        )
    try:
        package_size = request.package.stat().st_size
    except OSError as error:
        return InstallResult(
            InstallStatus.UNVERIFIED_PACKAGE,
            f"could not stat package: {error}",
        )
    if package_size > MAX_UPDATE_PACKAGE_BYTES:
        return InstallResult(
            InstallStatus.UNVERIFIED_PACKAGE,
            f"package exceeds the {MAX_UPDATE_PACKAGE_BYTES}-byte package limit",
        )
    try:
        actual = _sha256_file(request.package)
    except OSError as error:
        return InstallResult(
            InstallStatus.UNVERIFIED_PACKAGE,
            f"could not read package: {error}",
        )
    if actual.lower() != request.sha256.lower():
        return InstallResult(
            InstallStatus.UNVERIFIED_PACKAGE,
            f"package SHA-256 mismatch: got {actual}",
        )
    verified = verify_ed25519_signature(
        request.package,
        request.sha256.lower(),
        request.signature,
        request.trusted_public_key,
    )
    if verified.status != DownloadStatus.DOWNLOADED:
        return InstallResult(
            InstallStatus.UNVERIFIED_PACKAGE,
            f"package signature verification failed: {verified.message}",
        )
    return None


def _platform_architecture() -> str:
    if hasattr(os, "uname"):
        machine = os.uname().machine.lower()
    else:
        import platform
        machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    return machine or "unknown"


def _installed_app_version(app_path: Path, platform_name: str) -> str | None:
    build_json = (
        app_path / "config" / "build.json"
        if platform_name == "windows"
        else app_path / "Contents" / "Resources" / "app" / "config" / "build.json"
    )
    try:
        import json

        data = json.loads(build_json.read_text(encoding="utf-8"))
        value = data.get("app_version")
        return value if isinstance(value, str) else None
    except (OSError, ValueError):
        return None


def _validate_update_context(
    request: InstallRequest,
    platform_name: str,
) -> InstallResult | None:
    if platform_name not in ("windows", "macos"):
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"unsupported target platform: {platform_name}",
        )
    if request.target_platform != platform_name:
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"target platform {request.target_platform} does not match {platform_name}",
        )

    current_arch = (
        "x86_64" if platform_name == "windows" else _platform_architecture()
    )
    if request.target_architecture not in ("x86_64", "arm64"):
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"unsupported target architecture: {request.target_architecture}",
        )
    if request.target_architecture != current_arch:
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"target architecture {request.target_architecture} does not match {current_arch}",
        )

    expected_key = {
        "windows": "windows-x86_64",
        "macos": "macos-arm64" if current_arch == "arm64" else "macos-x86_64",
    }[platform_name]
    if request.package_key != expected_key:
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"package key {request.package_key} does not match {expected_key}",
        )

    try:
        from aitutor_updates import compare_semver, parse_semver

        parse_semver(request.manifest_version)
    except Exception as error:
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"invalid update manifest version: {error}",
        )
    installed = _installed_app_version(request.app_path, platform_name)
    if not installed:
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            "installed application version could not be read",
        )
    try:
        from aitutor_updates import compare_semver

        if compare_semver(request.manifest_version, installed) <= 0:
            return InstallResult(
                InstallStatus.INVALID_ARGUMENT,
                f"update version {request.manifest_version} is not newer than {installed}",
            )
    except Exception as error:
        return InstallResult(
            InstallStatus.INVALID_ARGUMENT,
            f"could not compare application versions: {error}",
        )
    return None


def validate_windows_pe_architecture(package: Path) -> str:
    """Return a supported Windows PE architecture or raise on malformed/unknown files."""
    try:
        with package.open("rb") as source:
            header = source.read(0x40)
            if len(header) < 0x40 or header[:2] != b"MZ":
                raise ValueError("malformed PE: missing MZ header")
            pe_offset = int.from_bytes(header[0x3C:0x40], "little")
            if pe_offset < 0x40 or pe_offset > package.stat().st_size - 24:
                raise ValueError("malformed PE: invalid PE header offset")
            source.seek(pe_offset)
            pe = source.read(24)
            if len(pe) < 24 or pe[:4] != b"PE\0\0":
                raise ValueError("malformed PE: missing PE signature")
            machine = int.from_bytes(pe[4:6], "little")
            if machine == 0x8664:
                return "x86_64"
            raise ValueError(f"unsupported PE machine architecture: 0x{machine:04x}")
    except OSError as error:
        raise ValueError(f"could not read PE package: {error}") from error


def _check_disk(
    app_path: Path,
    package: Path,
    persistent_roots: tuple[Path, ...] = (),
) -> InstallResult | None:
    try:
        package_size = package.stat().st_size
        free = shutil.disk_usage(app_path.parent).free
        app_size = sum(
            path.stat().st_size
            for path in app_path.rglob("*")
            if path.is_file() and not path.is_symlink()
        ) if app_path.exists() else 0
        persistent_backup_size = 0
        for root in persistent_roots:
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file() or path.is_symlink():
                    continue
                if _protected_persistent_path(path, persistent_roots):
                    persistent_backup_size += path.stat().st_size
    except OSError as error:
        return InstallResult(InstallStatus.DISK_FULL, f"could not check disk space: {error}")
    required = package_size + app_size + persistent_backup_size + BACKUP_MARGIN_BYTES
    if free < required:
        return InstallResult(
            InstallStatus.DISK_FULL,
            f"insufficient disk space: "
            f"{required} bytes required",
        )
    return None


def _backup(app_path: Path, backup: Path | None = None, *,
            lock: InstallationLockLease) -> tuple[Path | None, InstallResult | None]:
    """Create and verify a complete sibling copy before an authorized supervisor mutates app."""
    destination: Path | None = None
    owns_destination = False
    try:
        app_path = Path(os.path.abspath(app_path))
        _validate_active_lock(lock, app_path)
        if not app_path.is_dir() or app_path.is_symlink():
            return None, InstallResult(InstallStatus.APP_MISSING,
                "application directory is missing or linked; no backup was created")
        _reject_reparse_components(app_path)
        for item in app_path.rglob("*"):
            info = item.lstat()
            if (stat.S_ISLNK(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
                    or getattr(info, "st_file_attributes", 0) & 0x400):
                return None, InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
                    f"application backup refuses linked or reparse content: {item}")
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                return None, InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
                    f"application backup refuses unexpected file type: {item}")
        destination = backup or _safe_backup_name(app_path)
        destination = Path(os.path.abspath(destination))
        _validate_state_path(str(destination), "backup_path", app_path, backup=True)
        if destination.exists():
            return None, InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
                "backup destination already exists; refusing to replace recovery data")
        owns_destination = True
        shutil.copytree(app_path, destination, copy_function=shutil.copy2, symlinks=False)
        # Verify the copy before publishing it to recovery state. Include names, file types,
        # sizes and contents so a partial disk copy can never be treated as a valid backup.
        if _tree_digest(app_path) != _tree_digest(destination):
            shutil.rmtree(destination, ignore_errors=True)
            return None, InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
                "application backup verification failed")
        return destination, None
    except (InstallLockError, OSError, shutil.Error, ValueError) as error:
        if owns_destination and destination is not None and destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        return None, InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
            f"could not create a verified application backup: {error}")


def _tree_digest(root: Path) -> str:
    """Hash a tree without following links; reject any content unsafe to restore."""
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("tree root is missing or linked")
    _reject_reparse_components(root)
    digest = hashlib.sha256(b"MITRA-APP-TREE\x00v1\x00")
    entries = sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix())
    for path in entries:
        info = path.lstat()
        relative = path.relative_to(root).as_posix().encode("utf-8", "strict")
        if (stat.S_ISLNK(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError(f"tree contains linked or reparse content: {path}")
        if stat.S_ISDIR(info.st_mode):
            digest.update(b"D\x00" + relative + b"\x00")
        elif stat.S_ISREG(info.st_mode):
            digest.update(b"F\x00" + relative + b"\x00" + str(info.st_size).encode("ascii") + b"\x00")
            digest.update(bytes.fromhex(_sha256_file(path)))
        else:
            raise ValueError(f"tree contains unexpected file type: {path}")
    return digest.hexdigest()


def _restore(backup: Path, app_path: Path, *, lock: InstallationLockLease,
             expected_tree_digest: str) -> InstallResult | None:
    """Restore through a verified sibling staging copy; retain backup on every failure."""
    staged: Path | None = None
    displaced: Path | None = None
    try:
        app_path = Path(os.path.abspath(app_path))
        _validate_active_lock(lock, app_path)
        backup = Path(os.path.abspath(backup))
        _validate_state_path(str(backup), "backup_path", app_path, backup=True)
        if (not isinstance(expected_tree_digest, str) or len(expected_tree_digest) != 64
                or any(char not in "0123456789abcdef" for char in expected_tree_digest)):
            raise ValueError("expected backup digest is invalid")
        if (not backup.is_dir() or backup.is_symlink()
                or _tree_digest(backup) != expected_tree_digest):
            raise ValueError("verified backup is missing or unsafe")
        _reject_reparse_components(app_path.parent)
        staged = app_path.with_name(f".{app_path.name}.aitutor-restore-{uuid.uuid4().hex}")
        if staged.exists():
            raise ValueError("restore staging path already exists")
        shutil.copytree(backup, staged, copy_function=shutil.copy2, symlinks=False)
        if _tree_digest(backup) != _tree_digest(staged):
            raise ValueError("restore staging verification failed")
        if app_path.exists():
            _reject_reparse_components(app_path)
            displaced = app_path.with_name(f".{app_path.name}.aitutor-failed-{uuid.uuid4().hex}")
            os.replace(app_path, displaced)
        try:
            os.replace(staged, app_path)
            staged = None
        except OSError:
            if displaced is not None and not app_path.exists():
                os.replace(displaced, app_path)
                displaced = None
            raise
        if displaced is not None:
            shutil.rmtree(displaced)
            displaced = None
        return None
    except (InstallLockError, OSError, shutil.Error, ValueError) as error:
        if staged is not None:
            shutil.rmtree(staged, ignore_errors=True)
        return InstallResult(InstallStatus.ROLLBACK_FAILED,
            f"verified backup could not be restored; recovery data was retained: {error}",
            backup_path=backup, rollback_performed=False)


def _cleanup_backup(backup: Path, app_path: Path, lock: InstallationLockLease) -> InstallResult | None:
    try:
        _validate_active_lock(lock, Path(os.path.abspath(app_path)))
        recovery = read_recovery_state(app_path)
        if recovery.record is not None:
            return InstallResult(InstallStatus.ROLLBACK_BLOCKED,
                "backup is retained while recovery state is unresolved", backup_path=backup)
        backup = Path(os.path.abspath(backup))
        _validate_state_path(str(backup), "backup_path", Path(os.path.abspath(app_path)), backup=True)
        if backup.exists():
            _reject_reparse_components(backup)
            shutil.rmtree(backup)
        return None
    except (InstallLockError, OSError, shutil.Error, ValueError) as error:
        return InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
            f"backup cleanup refused: {error}", backup_path=backup)


def _remove_backup(backup: Path) -> InstallResult | None:
    return InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
        "backup removal requires the active installation lock and a clear recovery record",
        backup_path=backup)


def _cleanup_package(package: Path, app_path: Path, lock: InstallationLockLease) -> bool:
    return False


def _remove_package(package: Path) -> bool:
    return False


INNO_UNINSTALL_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\{2C10CE7B-4E18-4501-9596-3664A3B52DC1}_is1"
)


def snapshot_windows_side_effects(
    backup_dir: Path,
) -> dict[str, object]:
    snapshot: dict[str, object] = {
        "registry": "unavailable",
        "registry_status": "unavailable",
        "shortcuts": {},
    }
    if not WINDOWS:
        return snapshot
    try:
        import winreg

        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, INNO_UNINSTALL_KEY)
        except FileNotFoundError:
            snapshot["registry"] = None
            snapshot["registry_status"] = "missing"
        else:
            values: dict[str, tuple[object, int]] = {}
            try:
                index = 0
                while True:
                    try:
                        name, value, value_type = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    values[name] = (value, value_type)
                    index += 1
            finally:
                winreg.CloseKey(key)
            snapshot["registry"] = values
            snapshot["registry_status"] = "available"
    except (ImportError, OSError):
        snapshot["registry"] = "unavailable"

    for directory_name in (
        os.environ.get("APPDATA", ""),
        os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
    ):
        if not directory_name:
            continue
        roots = (
            (Path(directory_name) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
            if Path(directory_name).name.lower() != "desktop"
            else Path(directory_name),
        )
        for name in ("MITRA.lnk", "MITRA Logs.lnk"):
            candidate = roots / name
            if candidate.is_file():
                staged = backup_dir / ("start-menu-" if roots != Path(directory_name) else "desktop-")
                staged = staged.parent / f"{staged.name}{hashlib.sha256(str(candidate).encode()).hexdigest()}"
                try:
                    shutil.copy2(candidate, staged)
                    shortcuts = snapshot["shortcuts"]
                    if isinstance(shortcuts, dict):
                        shortcuts[str(candidate)] = str(staged)
                except OSError:
                    continue
    return snapshot


def restore_windows_side_effects(snapshot: dict[str, object]) -> InstallResult | None:
    if not WINDOWS:
        return None
    registry_status = snapshot.get("registry_status")
    if registry_status not in ("available", "missing"):
        return InstallResult(
            InstallStatus.ROLLBACK_BLOCKED,
            "Inno Setup uninstall registration state could not be captured; "
            "registry rollback is blocked",
        )
    try:
        import winreg

        registry = snapshot.get("registry")
        if registry_status == "missing":
            try:
                winreg.DeleteKey(
                    winreg.HKEY_CURRENT_USER,
                    INNO_UNINSTALL_KEY,
                )
            except FileNotFoundError:
                pass
            except OSError as error:
                return InstallResult(
                    InstallStatus.ROLLBACK_FAILED,
                    f"could not remove new Inno Setup uninstall registration: {error}",
                )
        elif isinstance(registry, dict):
            try:
                winreg.DeleteKey(
                    winreg.HKEY_CURRENT_USER,
                    INNO_UNINSTALL_KEY,
                )
            except FileNotFoundError:
                pass
            except OSError as error:
                return InstallResult(
                    InstallStatus.ROLLBACK_FAILED,
                    f"could not remove Inno Setup uninstall registration: {error}",
                )
            key = winreg.CreateKey(
                winreg.HKEY_CURRENT_USER,
                INNO_UNINSTALL_KEY,
            )
            try:
                for name, (value, value_type) in registry.items():
                    winreg.SetValueEx(key, name, 0, value_type, value)
            finally:
                winreg.CloseKey(key)
    except (ImportError, OSError) as error:
        return InstallResult(
            InstallStatus.ROLLBACK_FAILED,
            f"could not restore Inno Setup registry registration: {error}",
        )

    shortcuts = snapshot.get("shortcuts")
    if isinstance(shortcuts, dict):
        known = set(shortcuts)
        for directory_name in (
            os.environ.get("APPDATA", ""),
            os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
        ):
            if not directory_name:
                continue
            roots = (
                (Path(directory_name) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
                if Path(directory_name).name.lower() != "desktop"
                else Path(directory_name),
            )
            for name in ("MITRA.lnk", "MITRA Logs.lnk"):
                candidate = roots / name
                if str(candidate) not in known and candidate.is_file():
                    try:
                        candidate.unlink()
                    except OSError:
                        return InstallResult(
                            InstallStatus.ROLLBACK_FAILED,
                            f"could not remove installer-created shortcut: {candidate}",
                        )
        for candidate_text, staged_text in shortcuts.items():
            candidate = Path(candidate_text)
            staged = Path(staged_text)
            try:
                candidate.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(staged, candidate)
            except OSError as error:
                return InstallResult(
                    InstallStatus.ROLLBACK_FAILED,
                    f"could not restore shortcut: {candidate}: {error}",
                )
    return None


def windows_install_command(
    package: Path,
    log_path: Path,
) -> list[str]:
    return [
        str(package),
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/CLOSEAPPLICATIONS",
        f"/LOG={log_path}",
    ]


def macos_install_command(package: Path) -> list[str]:
    return [
        "/usr/sbin/installer",
        "-pkg",
        str(package),
        "-target",
        "CurrentUserHomeDirectory",
    ]


def _platform_name(explicit: str | None = None) -> str:
    if explicit is not None:
        return explicit.lower()
    if WINDOWS:
        return "windows"
    if MACOS:
        return "macos"
    return sys.platform.lower()


def _run_installer(
    request: InstallRequest,
    run_command: RunCommand,
    platform_name: str,
) -> InstallResult | None:
    """Refuse direct installer execution; Python callers are not supervisors."""
    return InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
        f"direct {platform_name} installer execution is disabled until a trusted platform supervisor is integrated")


def check_installed_application(
    app_path: Path,
    run_command: RunCommand,
    platform_name: str,
    expected_version: str,
    attempt_id: str | None = None,
) -> InstallResult | None:
    """Perform read-only build checks; process exit is not completion evidence."""
    if platform_name == "windows":
        python = app_path / "python" / "python.exe"
        launcher = app_path / "launcher" / "aitutor_launcher.py"
    elif platform_name == "macos":
        python = app_path / "Contents" / "Resources" / "app" / "python" / "bin" / "python3"
        launcher = app_path / "Contents" / "Resources" / "app" / "launcher" / "aitutor_launcher.py"
    else:
        return InstallResult(InstallStatus.UNSUPPORTED_PLATFORM, f"unsupported platform: {platform_name}")
    if not python.is_file() or not launcher.is_file():
        return InstallResult(InstallStatus.VERIFICATION_FAILED, "installed application launcher files are missing")
    installed_version = _installed_app_version(app_path, platform_name)
    if installed_version != expected_version:
        return InstallResult(InstallStatus.VERIFICATION_FAILED,
            f"installed build version is {installed_version!r}, expected {expected_version!r}")
    try:
        result = run_command([str(python), str(launcher), "--check"], CHECK_TIMEOUT_S, os.environ)
    except (OSError, subprocess.SubprocessError) as error:
        return InstallResult(InstallStatus.RECOVERY_UNAVAILABLE,
            f"launcher check outcome is uncertain: {error}")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return InstallResult(InstallStatus.VERIFICATION_FAILED,
            "installed application failed launcher --check" + (f": {detail[-2000:]}" if detail else ""))
    return None

def install_verified_update(
    request: InstallRequest,
    *,
    run_command: RunCommand = default_run_command,
    port_probe: PortProbe = default_port_probe,
    platform_name: str | None = None,
) -> InstallResult:
    """Validate an update request; Stage 2A refuses mutation without a supervisor."""
    platform = _platform_name(platform_name)
    if platform not in ("windows", "macos"):
        return InstallResult(
            InstallStatus.UNSUPPORTED_PLATFORM,
            f"unsupported platform: {platform}",
        )

    identity: InstallationIdentity | None = None
    active_install_lock: InstallationLockLease | None = None

    def finish(result: InstallResult) -> InstallResult:
        if request.cleanup_package and active_install_lock is not None and result.status not in {
            InstallStatus.ROLLBACK_BLOCKED, InstallStatus.ROLLBACK_FAILED, InstallStatus.RECOVERY_UNAVAILABLE
        }:
            _cleanup_package(request.package, request.app_path, active_install_lock)
        return result

    try:
        with install_lock(request.app_path) as lock:
            active_install_lock = lock
            identity = load_or_create_installation_identity(request.app_path)
            recovery = read_recovery_state(request.app_path, identity)
            if recovery.record is not None:
                return InstallResult(
                    InstallStatus.ROLLBACK_BLOCKED,
                    f"unresolved updater recovery state exists; manual recovery required: {recovery.record.state.value}",
                    backup_path=Path(recovery.record.backup_path),
                )
            running = ensure_processes_stopped(
                port_probe,
                request.persistent_roots,
            )
            if running is not None:
                return finish(running)
            if platform == "windows" and request.package.suffix.lower() != ".exe":
                return finish(InstallResult(
                    InstallStatus.INVALID_ARGUMENT,
                    "Windows update package must be an .exe Inno Setup installer",
                ))
            if platform == "macos" and request.package.suffix.lower() != ".pkg":
                return finish(InstallResult(
                    InstallStatus.INVALID_ARGUMENT,
                    "macOS update package must be a .pkg installer",
                ))
            context_error = _validate_update_context(request, platform)
            if context_error is not None:
                return finish(context_error)
            if platform == "windows" and request.target_architecture:
                try:
                    package_arch = validate_windows_pe_architecture(request.package)
                except ValueError as error:
                    return finish(InstallResult(
                        InstallStatus.INVALID_ARGUMENT,
                        str(error),
                    ))
                if package_arch != request.target_architecture:
                    return finish(InstallResult(
                        InstallStatus.INVALID_ARGUMENT,
                        f"package PE architecture {package_arch} does not match "
                        f"{request.target_architecture}",
                    ))
            unverified = _verify_package(request)
            if unverified is not None:
                return finish(unverified)
            disk = _check_disk(
                request.app_path,
                request.package,
                request.persistent_roots,
            )
            if disk is not None:
                return finish(disk)
            return finish(InstallResult(
                InstallStatus.RECOVERY_UNAVAILABLE,
                "platform recovery supervisor is not available; application was not modified",
                rollback_performed=False,
            ))
    except InstallLockError as error:
        return InstallResult(
            InstallStatus.RECOVERY_UNAVAILABLE if isinstance(error, RecoveryUnavailableError) else InstallStatus.PERMISSION_ERROR
            if ("permission" in str(error).lower() or "could not open" in str(error).lower())
            else InstallStatus.APP_RUNNING,
            str(error),
        )


def build_request_from_args(args: argparse.Namespace) -> InstallRequest:
    package = Path(args.package).expanduser().resolve()
    if WINDOWS:
        app_path = Path(args.app_path).expanduser() if args.app_path else default_windows_app_path()
        persistent_roots = (
            tuple(Path(value).expanduser() for value in args.persistent_root)
            if args.persistent_root
            else default_persistent_roots()
        )
    elif MACOS:
        app_path = Path(args.app_path).expanduser() if args.app_path else default_macos_app_path()
        persistent_roots = (
            tuple(Path(value).expanduser() for value in args.persistent_root)
            if args.persistent_root
            else default_persistent_roots()
        )
    else:
        app_path = Path(args.app_path).expanduser() if args.app_path else Path()
        persistent_roots = tuple(Path(value).expanduser() for value in args.persistent_root)

    trusted_key: str | bytes | Path | None = None
    if args.trusted_key_file:
        candidate = Path(args.trusted_key_file).expanduser()
        trusted_key = candidate if candidate.is_file() else candidate
    elif args.trusted_key:
        trusted_key = args.trusted_key
    else:
        # Production: do not load trust from environment variables.
        # Trust must come from the authorized release envelope v2.
        # If production trust is not configured, trust_not_configured will be
        # returned by _verify_package() below, refusing automatic installation.
        trusted_key = None

    log_path = Path(args.log).expanduser().resolve() if args.log else None
    return InstallRequest(
        package=package,
        sha256=args.sha256.lower(),
        signature=args.signature,
        trusted_public_key=trusted_key,
        app_path=app_path,
        persistent_roots=persistent_roots,
        log_path=log_path,
        manifest_version=args.manifest_version,
        package_key=args.package_key,
        target_platform=args.target_platform,
        target_architecture=args.target_architecture,
        cleanup_package=not getattr(args, "keep_package", False),
    )


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install an already downloaded and cryptographically verified AI Tutor update."
    )
    parser.add_argument("--package", required=True, help="verified Windows EXE or macOS PKG")
    parser.add_argument("--sha256", required=True, help="expected package SHA-256")
    parser.add_argument("--signature", required=True, help="base64 Ed25519 package signature")
    parser.add_argument("--trusted-key", help="inline trusted Ed25519 public key")
    parser.add_argument("--trusted-key-file", help="trusted Ed25519 public key file")
    parser.add_argument("--app-path", help="test or override application path")
    parser.add_argument(
        "--persistent-root",
        action="append",
        default=[],
        help="persistent root to preserve; may be repeated",
    )
    parser.add_argument("--log", help="Windows Inno Setup log path")
    parser.add_argument("--manifest-version", required=True, help="expected manifest release version")
    parser.add_argument("--package-key", required=True, help="platform package key from the manifest")
    parser.add_argument("--target-platform", required=True, choices=("windows", "macos"),
                        help="target operating system")
    parser.add_argument("--target-architecture", required=True, choices=("x86_64", "arm64"),
                        help="expected x86_64 or arm64 architecture")
    parser.add_argument("--keep-package", action="store_true", help="do not delete the package after the install attempt")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    request = build_request_from_args(args)
    result = install_verified_update(request)
    print(f"{result.status.value}: {result.message}")
    return 0 if result.status == InstallStatus.INSTALLED else 1


if __name__ == "__main__":
    raise SystemExit(main())
