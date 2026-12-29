"""Shared policy and persistent state for MITRA updates.

The engine is platform-neutral and never installs packages. Release authorization remains the
responsibility of ``aitutor_updates`` and native installation remains supervisor-gated.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
import stat
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import contextmanager
from typing import Mapping

TRANSACTION_STATES = frozenset({"prepared", "backup_created", "installation_in_progress", "installation_completed", "health_check_passed", "rollback_required", "rollback_in_progress", "rolled_back", "recovery_required", "completed"})
_TRANSACTION_NEXT = {
    "prepared": {"backup_created", "recovery_required"}, "backup_created": {"installation_in_progress", "rollback_required", "recovery_required"},
    "installation_in_progress": {"installation_completed", "rollback_required", "recovery_required"},
    "installation_completed": {"health_check_passed", "rollback_required", "recovery_required"},
    "health_check_passed": {"completed", "rollback_required"}, "rollback_required": {"rollback_in_progress", "recovery_required"},
    "rollback_in_progress": {"rolled_back", "recovery_required"}, "rolled_back": {"completed"},
    "recovery_required": {"rollback_required", "rollback_in_progress"}, "completed": set(),
}


@dataclass(frozen=True)
class UpdateTransaction:
    installation_id: str
    release_id: str
    previous_version: str
    target_version: str
    package_sha256: str
    state: str = "prepared"
    transaction_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    lifecycle: str = "active"
    owner_epoch: int = 1

    def validate(self) -> None:
        try:
            uuid.UUID(self.installation_id)
        except (ValueError, TypeError, AttributeError) as error:
            raise ManifestError("invalid transaction installation ID") from error
        if not self.release_id or not self.previous_version or not self.target_version or re.fullmatch(r"[0-9a-f]{64}", self.package_sha256) is None or self.state not in TRANSACTION_STATES:
            raise ManifestError("malformed update transaction")
        if not self.transaction_id or self.lifecycle not in {"active", "recovery", "terminal"} or type(self.owner_epoch) is not int or self.owner_epoch < 1:
            raise ManifestError("malformed transaction ownership")
        if (self.state in {"completed", "rolled_back"}) != (self.lifecycle == "terminal"):
            raise ManifestError("inconsistent transaction lifecycle")


def transition_transaction(transaction: UpdateTransaction, state: str) -> UpdateTransaction:
    transaction.validate()
    if state not in _TRANSACTION_NEXT[transaction.state]:
        raise ManifestError(f"invalid transaction transition: {transaction.state} -> {state}")
    lifecycle = "terminal" if state in {"completed", "rolled_back"} else ("recovery" if state == "recovery_required" else "active")
    return UpdateTransaction(transaction.installation_id, transaction.release_id, transaction.previous_version, transaction.target_version, transaction.package_sha256, state, transaction.transaction_id, lifecycle, transaction.owner_epoch)


def write_transaction(path: Path, transaction: UpdateTransaction) -> None:
    transaction.validate()
    write_update_state(path, {"kind": "update_transaction", **transaction.__dict__})


def read_transaction(path: Path) -> UpdateTransaction | None:
    data = read_update_state(path)
    if not data:
        return None
    if data.get("kind") != "update_transaction":
        raise ManifestError("inconsistent transaction record")
    try:
        if set(data) != {"schema", "kind", "installation_id", "release_id", "previous_version", "target_version", "package_sha256", "state", "transaction_id", "lifecycle", "owner_epoch"} or data.get("schema") != 1:
            raise ManifestError("unsupported transaction ownership schema")
        transaction = UpdateTransaction(**{key: data[key] for key in ("installation_id", "release_id", "previous_version", "target_version", "package_sha256", "state", "transaction_id", "lifecycle", "owner_epoch")})
        transaction.validate()
        return transaction
    except (KeyError, TypeError) as error:
        raise ManifestError("malformed transaction record") from error


# Only these paths are eligible for transaction snapshots. Mutable/user-facing state is
# deliberately outside the manifest, even when stored below the application directory.
REPLACEABLE_FILES = frozenset({"launcher/aitutor_launcher.py", "launcher/aitutor_update_engine.py", "launcher/aitutor_updates.py", "launcher/aitutor_downloader.py", "launcher/aitutor_install.py", "backend/aitutor_backend", "backend/aitutor_backend.exe"})


def _safe_file(root: Path, relative: str) -> Path:
    if relative not in REPLACEABLE_FILES or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ManifestError("path is not an explicitly replaceable application file")
    root = root.resolve(strict=True)
    path = root / relative
    current = root
    for part in Path(relative).parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 or (current == path and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)):
            raise ManifestError("unsafe application file path")
    return path


def create_backup(root: Path, backup_dir: Path, files: tuple[str, ...] | None = None) -> Path:
    if (backup_dir / "backup.json").exists():
        _load_backup(backup_dir)
        return backup_dir / "backup.json"
    selected = tuple(sorted(files or REPLACEABLE_FILES))
    if len(set(selected)) != len(selected):
        raise ManifestError("duplicate backup path")
    payload: dict[str, dict[str, object]] = {}
    backup_dir.mkdir(parents=True, exist_ok=True)
    for relative in selected:
        source = _safe_file(root, relative)
        if not source.is_file():
            continue
        data = source.read_bytes()
        destination = _safe_file(backup_dir, relative) if (backup_dir / relative).exists() else backup_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, destination)
        payload[relative] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    write_update_state(backup_dir / "backup.json", {"kind": "application_backup", "schema": 1, "files": payload})
    return backup_dir / "backup.json"


def _load_backup(backup_dir: Path) -> list[tuple[str, bytes, str]]:
    metadata = read_update_state(backup_dir / "backup.json")
    entries = metadata.get("files")
    if set(metadata) != {"schema", "kind", "files"} or metadata.get("schema") != 1 or metadata.get("kind") != "application_backup" or not isinstance(entries, dict):
        raise ManifestError("corrupt backup metadata")
    verified = []
    for relative, record in entries.items():
        source = _safe_file(backup_dir, relative)
        if not isinstance(record, dict) or set(record) != {"sha256", "size"} or type(record["size"]) is not int or record["size"] < 0:
            raise ManifestError("corrupt backup entry")
        try:
            data = source.read_bytes()
        except OSError as error:
            raise ManifestError("missing backup file") from error
        if len(data) != record["size"] or not isinstance(record["sha256"], str) or hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ManifestError("backup integrity check failed")
        verified.append((relative, data, record["sha256"]))
    actual = {p.relative_to(backup_dir).as_posix() for p in backup_dir.rglob("*") if p.is_file() and p.name != "backup.json"}
    if actual != {item[0] for item in verified}:
        raise ManifestError("unexpected backup files")
    return verified


def restore_backup(root: Path, backup_dir: Path) -> None:
    verified: list[tuple[Path, bytes, str]] = []
    for relative, data, digest in _load_backup(backup_dir):
        verified.append((_safe_file(root, relative), data, digest))
    for target, data, _ in verified:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, target)
    for target, _, digest in verified:
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise ManifestError("restored application verification failed")


@contextmanager
def installation_lock(app_root: Path, installation_id: str):
    """Use the install transaction lock shared with the Python installer and native helpers."""
    try:
        canonical = str(uuid.UUID(installation_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise ManifestError("invalid installation lock identity") from error
    try:
        from aitutor_install import InstallLockError, install_lock, load_or_create_installation_identity
    except ImportError:
        from .aitutor_install import InstallLockError, install_lock, load_or_create_installation_identity
    try:
        identity = load_or_create_installation_identity(app_root)
        if identity.installation_id != canonical:
            raise ManifestError("recovery installation identity mismatch")
        with install_lock(app_root):
            yield
    except InstallLockError as error:
        raise ManifestError(f"installation ownership unavailable: {error}") from error
    except Exception as error:
        raise ManifestError(f"installation ownership unavailable: {error}") from error


def inspect_supervisor_recovery(transaction_path: Path, app_root: Path, backup_dir: Path, *, installation_id: str, lock_dir: Path | None = None) -> str:
    """Inspect/recover snapshots only; this entry point never installs packages."""
    transaction: UpdateTransaction | None = None
    try:
        installation_id = str(uuid.UUID(installation_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise ManifestError("invalid recovery installation ID") from error
    if lock_dir is not None and lock_dir != app_root.parent:
        raise ManifestError("custom recovery lock directories are unsupported")
    lock = installation_lock(app_root, installation_id)
    try:
        lock.__enter__()
        transaction = read_transaction(transaction_path)
        if transaction is not None and transaction.installation_id != installation_id:
            raise ManifestError("transaction installation identity mismatch")
        if transaction is None or transaction.state in {"completed", "rolled_back"}:
            return "none"
        if transaction.state == "backup_created":
            read_update_state(backup_dir / "backup.json")
            return "backup_ready"
        if transaction.state == "recovery_required":
            # Retry is safe only when the durable state proves rollback was already
            # selected and the complete snapshot still validates. No process lease is
            # represented by this record, so callers must supply an exclusive supervisor.
            _load_backup(backup_dir)
            if transaction.previous_version == transaction.target_version:
                raise ManifestError("transaction versions are ambiguous")
            transaction = transition_transaction(transaction, "rollback_required")
            write_transaction(transaction_path, transaction)
        if transaction.state in {"rollback_required", "rollback_in_progress"}:
            _load_backup(backup_dir)
            if transaction.state == "rollback_required":
                transaction = transition_transaction(transaction, "rollback_in_progress")
                write_transaction(transaction_path, transaction)
            restore_backup(app_root, backup_dir)
            write_transaction(transaction_path, transition_transaction(transaction, "rolled_back"))
            return "rolled_back"
        if transaction.state != "recovery_required":
            write_transaction(transaction_path, transition_transaction(transaction, "recovery_required"))
        return "recovery_required"
    except (ManifestError, OSError, KeyError, TypeError) as recovery_error:
        if transaction is not None and transaction.state != "recovery_required":
            try:
                write_transaction(transaction_path, transition_transaction(transaction, "recovery_required"))
            except (ManifestError, OSError, KeyError, TypeError) as persistence_error:
                raise ManifestError(
                    f"recovery failed ({recovery_error}); persisting recovery_required failed ({persistence_error})"
                ) from recovery_error
        return "recovery_required"
    finally:
        if lock: lock.__exit__(None, None, None)

from aitutor_updates import ManifestError, compare_semver, parse_semver


@dataclass(frozen=True)
class UpdatePolicy:
    release_id: str
    version: str
    platform: str
    architecture: str
    variant: str
    channel: str
    rollout_percent: int
    paused: bool
    required: bool
    min_supported_version: str | None


@dataclass(frozen=True)
class PolicyDecision:
    eligible: bool
    required: bool = False
    reason: str = "eligible"
    rollout_bucket: int | None = None


def installation_id_path(data_dir: Path) -> Path:
    return data_dir / "config" / "update-installation-id"


def load_or_create_installation_id(data_dir: Path) -> str:
    """Load a stable per-installation update ID, creating it once with atomic publication."""
    destination = installation_id_path(data_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise ManifestError("update installation ID must not be a symlink")
    try:
        descriptor = os.open(destination, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        descriptor = None
    except (OSError, UnicodeError) as error:
        raise ManifestError(f"update installation ID cannot be read: {error}") from error
    if descriptor is not None:
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 64:
                os.close(descriptor)
                raise ManifestError("update installation ID file is not a private regular file")
            # Atomic publication uses link(temp, destination) followed immediately by unlink
            # of the temporary name. A concurrent first-start reader can observe that brief
            # two-link window; wait for the publisher to finish, but reject persistent links.
            for _ in range(50):
                if info.st_nlink == 1:
                    break
                time.sleep(0.002)
                info = os.fstat(descriptor)
            if info.st_nlink != 1:
                os.close(descriptor)
                raise ManifestError("update installation ID file is not a private regular file")
            with os.fdopen(descriptor, "r", encoding="ascii") as stream:
                raw = stream.read(65).strip()
            if not raw:
                raise ManifestError("existing update installation ID is empty")
            try:
                return str(uuid.UUID(raw))
            except ValueError as error:
                raise ManifestError("update installation ID is malformed") from error
        except (OSError, UnicodeError) as error:
            raise ManifestError(f"update installation ID cannot be read: {error}") from error
    candidate = str(uuid.uuid4())
    fd, temporary = tempfile.mkstemp(prefix=".update-installation-id.", dir=destination.parent)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(candidate + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            # Linking the complete, flushed temporary file publishes atomically and lets
            # simultaneous first starts converge on exactly one winning UUID.
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            return load_or_create_installation_id(data_dir)
        if os.name != "nt":
            directory_fd = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        return candidate
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def load_device_policy_installation_id(data_dir: Path) -> str:
    """Return the enrollment row ID without rotating existing IDs or tokens.

    New installations enroll with the canonical update UUID. Existing installations keep
    their historical `online.json` ID for device opt-out lookups while the UUID remains the
    rollout and pending-sidecar identity.
    """
    canonical_id = load_or_create_installation_id(data_dir)
    online_path = data_dir / "config" / "online.json"
    try:
        info = online_path.lstat()
    except FileNotFoundError:
        return canonical_id
    except OSError as error:
        raise ManifestError(f"enrollment identity cannot be inspected: {error}") from error
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400 or info.st_size > 64 * 1024):
        raise ManifestError("enrollment identity file is unsafe")
    try:
        with online_path.open("r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ManifestError(f"enrollment identity cannot be read: {error}") from error
    if not isinstance(data, dict):
        raise ManifestError("enrollment identity is malformed")
    value = data.get("install_id")
    if value is None:
        if data.get("token"):
            raise ManifestError("existing enrollment token has no device identity")
        return canonical_id
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value) is None:
        raise ManifestError("existing enrollment identity is malformed")
    return value


def rollout_bucket(installation_id: str, release_id: str) -> int:
    """Return a deterministic 0..99 bucket, requiring no network token or gateway state."""
    try:
        canonical_id = str(uuid.UUID(installation_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise ManifestError("installation ID must be a UUID") from error
    if not isinstance(release_id, str) or not release_id:
        raise ManifestError("release ID must be a non-empty string")
    digest = hashlib.sha256(b"MITRA-ROLLOUT\x00v1\x00" + canonical_id.encode("ascii")
                            + b"\x00" + release_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % 100


def evaluate_policy(
    policy: UpdatePolicy,
    *,
    installation_id: str,
    current_version: str,
    platform: str,
    architecture: str,
    variant: str,
    channel: str,
    global_enabled: bool,
    device_enabled: bool,
) -> PolicyDecision:
    """Evaluate authenticated policy after signature validation by the caller."""
    parse_semver(current_version)
    parse_semver(policy.version)
    if policy.min_supported_version is not None:
        parse_semver(policy.min_supported_version)
    if type(policy.rollout_percent) is not int or not 0 <= policy.rollout_percent <= 100:
        raise ManifestError("rollout_percent must be an integer from 0 through 100")
    if policy.channel not in {"pilot", "all"} or channel not in {"pilot", "all"}:
        raise ManifestError("channel must be pilot or all")
    if (policy.platform, policy.architecture, policy.variant) != (platform, architecture, variant):
        return PolicyDecision(False, reason="target_mismatch")
    if policy.channel != channel:
        return PolicyDecision(False, reason="channel_mismatch")
    if not global_enabled:
        return PolicyDecision(False, reason="globally_disabled")
    if not device_enabled:
        return PolicyDecision(False, reason="device_disabled")
    if policy.paused:
        return PolicyDecision(False, reason="paused")
    if policy.min_supported_version is not None and compare_semver(
        current_version, policy.min_supported_version
    ) < 0:
        # Marking a release required is still conditional on an already verified package; the
        # caller must never block ordinary/offline startup based on this decision alone.
        return PolicyDecision(True, required=policy.required, reason="below_minimum_supported")
    if compare_semver(policy.version, current_version) <= 0:
        return PolicyDecision(False, reason="not_newer")
    bucket = rollout_bucket(installation_id, policy.release_id)
    return PolicyDecision(bucket < policy.rollout_percent, required=policy.required,
                          reason="rollout" if bucket < policy.rollout_percent else "outside_rollout",
                          rollout_bucket=bucket)


@dataclass(frozen=True)
class UpdateSchedule:
    next_check_at: str | None
    retry_count: int
    skipped_versions: tuple[str, ...] = ()
    last_known_good: str | None = None


def next_check_after_failure(now: datetime, schedule: UpdateSchedule) -> UpdateSchedule:
    if now.tzinfo is None:
        raise ManifestError("schedule time must include a timezone")
    retry_at = now.astimezone(timezone.utc) + timedelta(minutes=15)
    return UpdateSchedule(retry_at.isoformat(), min(schedule.retry_count + 1, 3),
                          schedule.skipped_versions, schedule.last_known_good)


def read_update_state(path: Path) -> Mapping[str, object]:
    """Read persisted policy state; malformed state raises instead of being reset silently."""
    if path.is_symlink():
        raise ManifestError("update state must not be a symlink")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError, UnicodeError) as error:
        raise ManifestError(f"update state cannot be read: {error}") from error
    if not isinstance(value, dict) or type(value.get("schema")) is not int or value["schema"] != 1:
        raise ManifestError("update state has an unsupported or malformed schema")
    return value


def write_update_state(path: Path, value: Mapping[str, object]) -> None:
    """Atomically persist non-authorizing scheduler/retry state in the per-user data directory."""
    if path.is_symlink():
        raise ManifestError("update state must not be a symlink")
    document = dict(value)
    document["schema"] = 1
    try:
        encoded = (json.dumps(document, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8", "strict")
    except (TypeError, ValueError, UnicodeError) as error:
        raise ManifestError(f"update state cannot be serialized: {error}") from error
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise ManifestError("update state became a symlink before replacement")
        os.replace(temporary, path)
        if os.name != "nt":
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
