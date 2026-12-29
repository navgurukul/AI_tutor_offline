"""Secure, resumable downloading of AI Tutor application packages.

This module is phase 2's download and verification foundation. It does not
install or start an application, and it never writes to model or user-data
directories.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import math
import os
import re
import shutil
import ssl
import sys
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Mapping

from aitutor_updates import (
    ManifestError,
    CheckStatus,
    ReleaseEnvelope,
    ReleaseTrustStore,
    UpdateCheck,
    UpdatePackage,
    _https_url,
    verify_release_envelope,
    verify_release_package,
    parse_signed_release_document,
    signed_release_document,
)

CHUNK_SIZE = 1024 * 1024
MAX_UPDATE_PACKAGE_BYTES = 8 * 1024 * 1024 * 1024
USER_AGENT = "ai-tutor-updater/1"
PENDING_UPDATE_SCHEMA = 1
PENDING_UPDATE_SIDECAR_SUFFIX = ".release.json"
UPDATE_CACHE_RELATIVE_PATH = Path("cache") / "updates"
MAX_PENDING_SIDECAR_BYTES = 2 * 1024 * 1024


class DownloadStatus(str, Enum):
    DOWNLOADED = "downloaded"
    ALREADY_VERIFIED = "already_verified"
    NETWORK_ERROR = "network_error"
    BLOCKED = "blocked"
    DISK_FULL = "disk_full"
    BROKEN_PACKAGE = "broken_package"
    MISSING_SIGNATURE = "missing_signature"
    MISSING_TRUSTED_KEY = "missing_trusted_key"
    SIGNATURE_VERIFIER_UNAVAILABLE = "signature_verifier_unavailable"
    INVALID_SIGNATURE = "invalid_signature"
    ALREADY_RUNNING = "already_running"
    INVALID_PACKAGE = "invalid_package"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class DownloadProgress:
    done_bytes: int
    total_bytes: int
    downloaded_bytes: int
    item: str


@dataclass(frozen=True)
class PackageDownload:
    status: DownloadStatus
    path: Path | None = None
    sha256: str | None = None
    downloaded_bytes: int = 0
    message: str | None = None


class PackageDownloadError(Exception):
    def __init__(self, status: DownloadStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


class _DownloadCancelled(Exception):
    pass


@dataclass(frozen=True)
class PendingUpdate:
    """A package whose adjacent signed sidecar was validated against this install."""

    package_path: Path
    envelope: ReleaseEnvelope
    signature: str
    installation_id: str


class PendingUpdateError(ValueError):
    """Pending sidecar or package is malformed, unsafe, or unauthorized."""


def default_update_cache(data_dir: Path) -> Path:
    """Return the fixed per-user cache shared with the native Windows supervisor."""
    return Path(data_dir) / UPDATE_CACHE_RELATIVE_PATH


@dataclass(frozen=True)
class PendingRevalidation:
    eligible: bool
    reason: str
    pending: PendingUpdate | None = None


OpenUrl = Callable[[urllib.request.Request, float], object]
ProgressCallback = Callable[[DownloadProgress], None]


def load_trusted_public_key(
    *,
    environ: Mapping[str, str] | None = None,
    config_path: Path | None = None,
) -> str | bytes | Path | None:
    """Load an operator/bundle-provided Ed25519 public key without embedding a key.

    Supported environment variables:
    - AITUTOR_UPDATE_PUBLIC_KEY: PEM text or raw 32-byte key base64
    - AITUTOR_UPDATE_PUBLIC_KEY_FILE: path to a PEM or raw 32-byte base64 key file
    """
    values = environ if environ is not None else os.environ
    inline = values.get("AITUTOR_UPDATE_PUBLIC_KEY")
    if inline:
        return inline
    configured = values.get("AITUTOR_UPDATE_PUBLIC_KEY_FILE")
    if configured:
        path = Path(configured)
        if path.is_file():
            return path
    if config_path is not None and config_path.is_file():
        return config_path
    return None


def _is_disk_full(error: OSError) -> bool:
    return error.errno == 28 or getattr(error, "winerror", None) in (39, 112)


def _reject_symlink(path: Path) -> bool:
    try:
        return path.is_symlink()
    except OSError:
        return True


def _reject_reparse_components(path: Path) -> None:
    """Reject links and Windows reparse points in the cache path."""
    path = Path(os.path.abspath(path))
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            item = current.lstat()
        except FileNotFoundError:
            continue
        if (current.is_symlink()
                or getattr(item, "st_file_attributes", 0) & 0x400):
            raise PendingUpdateError(f"pending update path contains a link or reparse point: {current}")


def _pending_sidecar_path(package_path: Path) -> Path:
    """The sidecar is always adjacent to the internally named immutable package."""
    return package_path.with_name(package_path.name + PENDING_UPDATE_SIDECAR_SUFFIX)


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8", "strict")


def _write_pending_sidecar(package_path: Path, envelope: ReleaseEnvelope, signature: str,
                           installation_id: str) -> Path:
    """Atomically persist authenticated metadata after the package has verified."""
    filename = _immutable_package_name(
        UpdatePackage(envelope.package_url, envelope.package_sha256, envelope.package_size),
        envelope.package_url,
        signature,
    )
    if package_path.name != filename:
        raise PendingUpdateError("verified package path is not the derived immutable name")
    _reject_reparse_components(package_path.parent)
    package_stat = package_path.lstat()
    if (package_path.is_symlink() or not package_path.is_file() or package_stat.st_nlink != 1
            or getattr(package_stat, "st_file_attributes", 0) & 0x400):
        raise PendingUpdateError("verified package is linked or not a regular file")
    sidecar = _pending_sidecar_path(package_path)
    if sidecar.exists() or sidecar.is_symlink():
        item = sidecar.lstat()
        if (sidecar.is_symlink() or not sidecar.is_file() or item.st_nlink != 1
                or getattr(item, "st_file_attributes", 0) & 0x400):
            raise PendingUpdateError("pending sidecar path is linked or not a regular file")
    signed = json.loads(signed_release_document(envelope, signature))
    body = _canonical_json({
        "installation_id": installation_id,
        "package_file": filename,
        "schema_version": PENDING_UPDATE_SCHEMA,
        "signed_release": signed,
    })
    # Keep the atomic-write temporary basename short. Signed package names already
    # include a digest and signature fingerprint; repeating that name here can cross
    # MAX_PATH on Windows pytest temp roots and standard per-user installs.
    temporary = sidecar.with_name(f".aitutor-pending-{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(body)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, sidecar)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return sidecar


def load_pending_update(
    destination_dir: Path,
    *,
    installation_id: str,
    release_trust_store: ReleaseTrustStore,
    expected_channel: str,
    expected_platform: str,
    expected_architecture: str,
    expected_variant: str,
) -> PendingUpdate:
    """Load the sole adjacent sidecar in the fixed cache and re-verify all bindings.

    The sidecar never supplies a package path. Its package basename must equal the name
    derived from its signed envelope, URL, digest, and signature.
    """
    cache = Path(os.path.abspath(destination_dir))
    _reject_reparse_components(cache)
    if not cache.is_dir():
        raise PendingUpdateError("pending update cache is missing")
    sidecars = sorted(cache.glob(f"*{PENDING_UPDATE_SIDECAR_SUFFIX}"))
    if not sidecars:
        raise PendingUpdateError("pending update sidecar is missing")
    if len(sidecars) != 1:
        raise PendingUpdateError("pending update cache has multiple sidecars")
    sidecar = sidecars[0]
    _reject_reparse_components(sidecar)
    try:
        item = sidecar.lstat()
        if (not sidecar.is_file() or sidecar.is_symlink() or item.st_nlink != 1
                or getattr(item, "st_file_attributes", 0) & 0x400
                or item.st_size > MAX_PENDING_SIDECAR_BYTES):
            raise PendingUpdateError("pending sidecar is unsafe or too large")
        raw = sidecar.read_bytes()

        def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
            parsed: dict[str, object] = {}
            for key, value in pairs:
                if key in parsed:
                    raise ValueError(f"duplicate sidecar field: {key}")
                parsed[key] = value
            return parsed

        data = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=unique_fields)
    except PendingUpdateError:
        raise
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as error:
        raise PendingUpdateError(f"pending sidecar is unreadable or malformed: {error}") from error
    if not isinstance(data, dict) or set(data) != {
        "installation_id", "package_file", "schema_version", "signed_release"
    }:
        raise PendingUpdateError("pending sidecar has unknown or missing fields")
    if type(data["schema_version"]) is not int or data["schema_version"] != PENDING_UPDATE_SCHEMA:
        raise PendingUpdateError("unsupported pending sidecar schema")
    if raw != _canonical_json(data):
        raise PendingUpdateError("pending sidecar is not canonical JSON")
    try:
        if not isinstance(installation_id, str) or str(uuid.UUID(installation_id)) != installation_id:
            raise ValueError("expected installation ID is not canonical")
        recorded_id = data["installation_id"]
        if (not isinstance(recorded_id, str) or str(uuid.UUID(recorded_id)) != recorded_id
                or recorded_id != installation_id):
            raise ValueError("pending sidecar installation identity mismatch")
        if not isinstance(data["signed_release"], dict):
            raise ValueError("signed_release must be an object")
        envelope, signature = parse_signed_release_document(_canonical_json(data["signed_release"]))
        if envelope.schema_version != 2:
            raise ValueError("pending updates require signed release envelope v2")
        verified = verify_release_envelope(
            envelope, signature, release_trust_store,
            expected_channel=expected_channel,
            expected_platform=expected_platform,
            expected_architecture=expected_architecture,
        )
        if verified.variant != expected_variant:
            raise ValueError("pending release variant does not match this installation")
        package = UpdatePackage(verified.package_url, verified.package_sha256, verified.package_size)
        expected_name = _immutable_package_name(package, verified.package_url, signature)
        if (not isinstance(data["package_file"], str) or data["package_file"] != expected_name
                or Path(data["package_file"]).name != data["package_file"]):
            raise ValueError("pending package filename does not match signed release identity")
        package_path = cache / expected_name
        _reject_reparse_components(package_path)
        package_stat = package_path.lstat()
        if (not package_path.is_file() or package_path.is_symlink() or package_stat.st_nlink != 1
                or getattr(package_stat, "st_file_attributes", 0) & 0x400):
            raise ValueError("pending package is linked or not a regular file")
        verify_release_package(package_path, verified)
    except (ManifestError, OSError, TypeError, ValueError) as error:
        raise PendingUpdateError(f"pending update is invalid: {error}") from error
    return PendingUpdate(package_path, verified, signature, installation_id)


def revalidate_pending_update(*, update_cache: Path, app_path: Path, data_dir: Path,
                              build_json: Path, endpoint: str | None = None,
                              environ: Mapping[str, str] | None = None,
                              open_url: OpenUrl | None = None) -> PendingRevalidation:
    """Online, read-only revalidation before a later installation handoff.

    No installer is launched here. All unavailable, stale, or mismatched inputs refuse.
    """
    from aitutor_install import install_lock, load_or_create_installation_identity, read_recovery_state
    from aitutor_update_engine import (load_device_policy_installation_id,
                                       load_or_create_installation_id)
    from aitutor_updates import (ENDPOINT_ENV, CheckStatus, check_for_update,
                                 detect_platform, validate_build_identity)

    try:
        identity_data = json.loads(build_json.read_text(encoding="utf-8"))
        target = detect_platform()
        build_identity = validate_build_identity(
            identity_data,
            expected_platform="windows" if target.system == "windows" else "macos",
            expected_architecture=target.architecture,
        )
        installation_id = load_or_create_installation_id(data_dir)
        check_endpoint = endpoint
        with install_lock(app_path):
            device_installation_id = load_device_policy_installation_id(data_dir)
            install_identity = load_or_create_installation_identity(app_path)
            recovery = read_recovery_state(app_path, install_identity)
            if recovery.status != "clear":
                return PendingRevalidation(False, "recovery_state_unresolved")
            trust = __import__("aitutor_updates").production_release_trust_store()
            if trust is None:
                return PendingRevalidation(False, "production_trust_unavailable")
            pending = load_pending_update(
                update_cache, installation_id=installation_id, release_trust_store=trust,
                expected_channel=build_identity.update_channel,
                expected_platform=build_identity.platform,
                expected_architecture=build_identity.architecture,
                expected_variant=build_identity.install_variant,
            )
            if check_endpoint is None:
                env_values = environ if environ is not None else os.environ
                if not env_values.get(ENDPOINT_ENV):
                    settings_path = app_path / "config" / "launcher.json"
                    settings = json.loads(settings_path.read_text(encoding="utf-8"))
                    gateway = settings.get("llm_gateway") if isinstance(settings, dict) else None
                    if isinstance(gateway, str) and gateway.strip():
                        check_endpoint = f"{gateway.rstrip('/')}/tutor-release"
            result = check_for_update(
                build_identity.app_version, build_identity=identity_data,
                endpoint=check_endpoint, environ=environ, platform_target=target,
                installation_id=installation_id,
                device_installation_id=device_installation_id,
                open_url=open_url,
            )
            if result.status != CheckStatus.UPDATE_AVAILABLE or result.envelope is None:
                return PendingRevalidation(False, f"current_policy_{result.status.value}")
            current = result.envelope
            if (current.release_id, current.version, current.platform, current.architecture,
                current.variant, current.channel, current.package_url, current.package_sha256,
                current.package_size) != (pending.envelope.release_id, pending.envelope.version,
                pending.envelope.platform, pending.envelope.architecture, pending.envelope.variant,
                pending.envelope.channel, pending.envelope.package_url, pending.envelope.package_sha256,
                pending.envelope.package_size):
                return PendingRevalidation(False, "pending_release_no_longer_current")
            verify_release_package(pending.package_path, pending.envelope)
            return PendingRevalidation(True, "eligible", pending)
    except Exception as error:
        return PendingRevalidation(False, f"revalidation_refused:{type(error).__name__}")


@contextlib.contextmanager
def _download_lock(directory: Path):
    if _reject_symlink(directory):
        raise PackageDownloadError(
            DownloadStatus.INVALID_PACKAGE,
            f"temporary download directory is not safe: {directory}",
        )
    directory.mkdir(parents=True, exist_ok=True)
    if _reject_symlink(directory):
        raise PackageDownloadError(
            DownloadStatus.INVALID_PACKAGE,
            f"temporary download directory is not safe: {directory}",
        )
    try:
        _reject_reparse_components(directory)
    except PendingUpdateError as error:
        raise PackageDownloadError(DownloadStatus.INVALID_PACKAGE, str(error)) from error
    lock_path = directory / ".aitutor-update.lock"
    if _reject_symlink(lock_path):
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            raise PackageDownloadError(
                DownloadStatus.INVALID_PACKAGE,
                f"temporary lock is not safe: {lock_path}",
            )
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(lock_path, flags, 0o600)
    handle = os.fdopen(fd, "a+b")
    try:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise PackageDownloadError(
                DownloadStatus.ALREADY_RUNNING,
                f"another updater is downloading into {directory}",
            ) from error
        try:
            yield
        finally:
            if sys.platform == "win32":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_basename(url: str) -> str:
    from urllib.parse import urlsplit

    name = Path(urlsplit(url).path).name
    if not name or name in (".", ".."):
        return "AITutor-update.package"
    return "".join(character for character in name if character.isalnum() or character in ".-_")


def _immutable_package_name(package: UpdatePackage, package_url: str, envelope_signature: str | None = None) -> str:
    """Give each signed content identity its own cache name; never reuse URL names."""
    name = _safe_basename(package_url)
    stem, suffix = os.path.splitext(name)
    signature_fingerprint = hashlib.sha256(
        (envelope_signature or package.signature or "").encode("ascii", "ignore")
    ).hexdigest()[:32]
    return f"{stem[:72]}.{package.sha256.lower()}.{signature_fingerprint}{suffix[:16]}"


def _trusted_key_material(trusted_public_key: str | bytes | Path | None) -> bytes | None:
    if trusted_public_key is None:
        return None
    if isinstance(trusted_public_key, Path):
        try:
            return trusted_public_key.read_bytes()
        except OSError:
            return None
    if isinstance(trusted_public_key, bytes):
        return trusted_public_key
    candidate = trusted_public_key.strip()
    if "BEGIN PUBLIC KEY" in candidate:
        return candidate.encode("ascii")
    try:
        return base64.b64decode(candidate, validate=True)
    except (ValueError, base64.binascii.Error):
        return candidate.encode("utf-8")


def verify_ed25519_signature(
    package_path: Path,
    sha256: str,
    signature: str,
    trusted_public_key: str | bytes | Path,
) -> PackageDownload:
    """Verify an Ed25519 signature over the package SHA-256 digest.

    The signature is base64. The trusted key accepts an Ed25519 PEM public key or
    raw 32-byte public key base64. No private key is needed or supported here.
    """
    if re.fullmatch(r"[0-9a-fA-F]{64}", sha256) is None:
        return PackageDownload(
            DownloadStatus.INVALID_PACKAGE,
            message="SHA-256 digest is not a 64-character hexadecimal value",
        )
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return PackageDownload(
            DownloadStatus.SIGNATURE_VERIFIER_UNAVAILABLE,
            message="the cryptography package is unavailable",
        )

    try:
        signature_bytes = base64.b64decode(signature, validate=True)
    except (ValueError, base64.binascii.Error):
        return PackageDownload(DownloadStatus.INVALID_SIGNATURE, message="signature is not valid base64")
    if len(signature_bytes) != 64:
        return PackageDownload(DownloadStatus.INVALID_SIGNATURE, message="signature is not 64 bytes")

    key_material = _trusted_key_material(trusted_public_key)
    if not key_material:
        return PackageDownload(
            DownloadStatus.MISSING_TRUSTED_KEY,
            message="the trusted AI Tutor public key is unavailable",
        )
    try:
        if key_material.lstrip().startswith(b"-----BEGIN PUBLIC KEY-----"):
            public_key = serialization.load_pem_public_key(key_material)
            if not isinstance(public_key, Ed25519PublicKey):
                raise ValueError("public key is not Ed25519")
        elif len(key_material) == 32:
            public_key = Ed25519PublicKey.from_public_bytes(key_material)
        else:
            return PackageDownload(
                DownloadStatus.MISSING_TRUSTED_KEY,
                message="trusted public key must be a PEM public key or raw 32-byte base64 key",
            )
        public_key.verify(signature_bytes, bytes.fromhex(sha256))
    except InvalidSignature:
        return PackageDownload(DownloadStatus.INVALID_SIGNATURE, message="package signature does not verify")
    except (TypeError, ValueError, OSError) as error:
        return PackageDownload(
            DownloadStatus.MISSING_TRUSTED_KEY,
            message=f"trusted public key could not be loaded: {error}",
        )
    return PackageDownload(
        DownloadStatus.DOWNLOADED,
        path=package_path,
        sha256=sha256,
    )


def _response_status(response: object) -> int | None:
    status = getattr(response, "status", None)
    if status is None:
        getcode = getattr(response, "getcode", None)
        if getcode is not None:
            status = getcode()
    return status if isinstance(status, int) else None


def cleanup_incomplete_downloads(directory: Path) -> tuple[int, ...]:
    """Remove partial package files and return remaining verified package paths."""
    removed: list[int] = []
    if not directory.is_dir():
        return ()
    for partial in directory.glob("*.part"):
        try:
            removed.append(partial.stat().st_size)
            partial.unlink()
        except OSError:
            continue
    return tuple(removed)


def download_authorized_update(
    update: UpdateCheck,
    *,
    destination_dir: Path,
    release_trust_store: ReleaseTrustStore,
    expected_channel: str,
    expected_platform: str,
    expected_architecture: str,
    installation_id: str,
    timeout: float = 30.0,
    open_url: OpenUrl | None = None,
    progress: ProgressCallback | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PackageDownload:
    """Download only a result authorized by the signed automatic checker."""
    if (update.status != CheckStatus.UPDATE_AVAILABLE or update.package is None
            or update.envelope is None or update.envelope_signature is None):
        return PackageDownload(
            DownloadStatus.INVALID_PACKAGE,
            message="update result is not an authorized signed release",
        )
    return download_package(
        update.package,
        destination_dir=destination_dir,
        signed_envelope=update.envelope,
        envelope_signature=update.envelope_signature,
        release_trust_store=release_trust_store,
        expected_channel=expected_channel,
        expected_platform=expected_platform,
        expected_architecture=expected_architecture,
        installation_id=installation_id,
        timeout=timeout,
        open_url=open_url,
        progress=progress,
        cancelled=cancelled,
    )


def download_package(
    package: UpdatePackage,
    *,
    destination_dir: Path,
    trusted_public_key: str | bytes | Path | None = None,
    signed_envelope: ReleaseEnvelope | Mapping[str, object] | str | bytes | None = None,
    envelope_signature: str | None = None,
    release_trust_store: ReleaseTrustStore | None = None,
    expected_channel: str | None = None,
    expected_platform: str | None = None,
    expected_architecture: str | None = None,
    installation_id: str | None = None,
    timeout: float = 30.0,
    open_url: OpenUrl | None = None,
    progress: ProgressCallback | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PackageDownload:
    """Stream, resume, hash and authenticate one application package.

    A new-format release is accepted only when its complete metadata envelope
    verifies against a separately configured trust store. The legacy digest
    signature arguments remain for compatibility with existing test/build tools.
    """
    if (
        isinstance(package.size, bool)
        or not isinstance(package.size, int)
        or package.size < 0
        or not isinstance(package.sha256, str)
        or re.fullmatch(r"[0-9a-fA-F]{64}", package.sha256) is None
    ):
        return PackageDownload(
            DownloadStatus.INVALID_PACKAGE,
            message="package size or SHA-256 is invalid",
        )
    if package.size > MAX_UPDATE_PACKAGE_BYTES:
        return PackageDownload(
            DownloadStatus.INVALID_PACKAGE,
            message=f"package size exceeds the {MAX_UPDATE_PACKAGE_BYTES}-byte package limit",
        )
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or timeout <= 0
        or not math.isfinite(timeout)
    ):
        return PackageDownload(DownloadStatus.NETWORK_ERROR, message="download timeout must be positive")
    try:
        package_url = _https_url(package.url, "package.url")
    except ManifestError as error:
        return PackageDownload(DownloadStatus.INVALID_PACKAGE, message=str(error))
    verified_envelope: ReleaseEnvelope | None = None
    if signed_envelope is not None:
        if envelope_signature is None or release_trust_store is None:
            return PackageDownload(DownloadStatus.INVALID_SIGNATURE,
                                   message="signed envelope requires its signature and pinned trust store")
        try:
            verified_envelope = verify_release_envelope(
                signed_envelope, envelope_signature, release_trust_store,
                expected_channel=expected_channel, expected_platform=expected_platform,
                expected_architecture=expected_architecture,
            )
        except ManifestError as error:
            status = (DownloadStatus.MISSING_TRUSTED_KEY if "unknown release signing key" in str(error)
                      else DownloadStatus.INVALID_SIGNATURE)
            return PackageDownload(status, message=str(error))
        if (verified_envelope.package_url != package.url
                or verified_envelope.package_sha256 != package.sha256.lower()
                or verified_envelope.package_size != package.size):
            return PackageDownload(DownloadStatus.INVALID_PACKAGE,
                                   message="package metadata does not match the signed release envelope")
        if verified_envelope.schema_version == 2:
            try:
                if (not isinstance(installation_id, str)
                        or str(uuid.UUID(installation_id)) != installation_id):
                    raise ValueError("a canonical installation ID is required for signed envelope v2")
            except ValueError as error:
                return PackageDownload(DownloadStatus.INVALID_PACKAGE, message=str(error))
    elif not package.signature:
        return PackageDownload(
            DownloadStatus.MISSING_SIGNATURE,
            message="the update package has no digital signature",
        )
    if verified_envelope is None and trusted_public_key is None:
        return PackageDownload(
            DownloadStatus.MISSING_TRUSTED_KEY,
            message="no AI Tutor trusted public key is configured",
        )

    final_name = _immutable_package_name(package, package_url, envelope_signature)
    final = destination_dir / final_name
    partial = destination_dir / f"{final_name}.part"
    downloaded_this_run = 0
    have = 0

    try:
        destination_dir.mkdir(parents=True, exist_ok=True)
        with _download_lock(destination_dir):
            def cancellation_result() -> PackageDownload | None:
                if cancelled is None or not cancelled():
                    return None
                # Automatic downloads are disposable. Never leave a partial file that
                # could later be mistaken for a complete staged update.
                partial.unlink(missing_ok=True)
                return PackageDownload(DownloadStatus.CANCELLED, message="automatic download was disabled")

            stopped = cancellation_result()
            if stopped is not None:
                return stopped
            if _reject_symlink(partial):
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    return PackageDownload(
                        DownloadStatus.INVALID_PACKAGE,
                        message=f"unsafe partial package path: {partial}",
                    )
            if _reject_symlink(final):
                return PackageDownload(
                    DownloadStatus.INVALID_PACKAGE,
                    message=f"unsafe final package path: {final}",
                )
            if partial.is_file():
                have = partial.stat().st_size
                if have > package.size:
                    partial.unlink()
                    have = 0
            if final.is_file():
                if final.stat().st_size == package.size:
                    digest = _sha256_file(final)
                    if digest == package.sha256:
                        verified = _verify_and_report_final(
                            final,
                            package,
                            trusted_public_key,
                            progress,
                            0,
                            verified_envelope,
                            envelope_signature,
                            installation_id,
                            cancelled,
                        )
                        if verified.status == DownloadStatus.DOWNLOADED:
                            return PackageDownload(
                                DownloadStatus.ALREADY_VERIFIED,
                                path=final,
                                sha256=package.sha256,
                            )
                        return verified
                # A final path is immutable and may be referenced by an unresolved
                # recovery journal. Preserve it and write a separate retry candidate.
                final_name = f"{Path(final_name).stem}.retry-{uuid.uuid4().hex}{Path(final_name).suffix}"
                final = destination_dir / final_name
                partial = destination_dir / f"{final_name}.part"
                have = 0

            free = shutil.disk_usage(destination_dir).free
            required = max(0, package.size - have)
            if required > free:
                return PackageDownload(
                    DownloadStatus.DISK_FULL,
                    message=f"need {required} bytes of free temporary storage",
                )

            if have == package.size:
                digest = _sha256_file(partial)
                if digest == package.sha256:
                    os.replace(partial, final)
                    return _verify_and_report_final(
                        final,
                        package,
                        trusted_public_key,
                        progress,
                        downloaded_this_run,
                        verified_envelope,
                        envelope_signature,
                        installation_id,
                        cancelled,
                    )
                partial.unlink()
                have = 0

            request = urllib.request.Request(
                package_url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"},
            )
            if have:
                request.add_header("Range", f"bytes={have}-")
            opener = open_url or urllib.request.urlopen
            try:
                response = opener(request, timeout)
            except urllib.error.HTTPError as error:
                if error.code == 416 and partial.is_file():
                    error.close()
                    if partial.stat().st_size == package.size:
                        digest = _sha256_file(partial)
                        if digest == package.sha256:
                            os.replace(partial, final)
                            return _verify_and_report_final(
                                final,
                                package,
                                trusted_public_key,
                                progress,
                                downloaded_this_run,
                                verified_envelope,
                                envelope_signature,
                                installation_id,
                                cancelled,
                            )
                        partial.unlink(missing_ok=True)
                    else:
                        partial.unlink(missing_ok=True)
                if error.code in (408, 429) or error.code >= 500:
                    return PackageDownload(
                        DownloadStatus.NETWORK_ERROR,
                        message=f"server returned HTTP {error.code}",
                    )
                return PackageDownload(
                    DownloadStatus.BLOCKED,
                    message=f"server returned HTTP {error.code}",
                )
            except (
                urllib.error.URLError,
                ssl.SSLError,
                http.client.HTTPException,
                OSError,
            ) as error:
                return PackageDownload(DownloadStatus.NETWORK_ERROR, message=str(error))

            with response:
                status = _response_status(response)
                if status not in (200, 206):
                    return PackageDownload(
                        DownloadStatus.BLOCKED,
                        message=f"server returned HTTP {status}",
                    )
                geturl = getattr(response, "geturl", None)
                if geturl is not None:
                    try:
                        _https_url(geturl(), "package redirect")
                    except ManifestError as error:
                        return PackageDownload(DownloadStatus.BLOCKED, message=str(error))

                headers = getattr(response, "headers", {})
                content_length = headers.get("Content-Length")
                if content_length is not None:
                    try:
                        declared_length = int(content_length)
                    except ValueError:
                        return PackageDownload(
                            DownloadStatus.BLOCKED,
                            message="server returned an invalid Content-Length",
                        )
                    if status == 200 and declared_length != package.size:
                        return PackageDownload(
                            DownloadStatus.BLOCKED,
                            message=f"server declared {declared_length} bytes, not {package.size}",
                        )
                    if status == 206 and have:
                        if declared_length < 0:
                            return PackageDownload(
                                DownloadStatus.BLOCKED,
                                message="server returned a negative Content-Length",
                            )

                mode = "wb"
                expected_total = package.size
                if have and status == 206:
                    headers = getattr(response, "headers", {})
                    content_range = headers.get("Content-Range")
                    try:
                        unit, range_and_total = content_range.split(" ", 1)
                        start_text, total_text = range_and_total.split("/", 1)
                        start = int(start_text.split("-", 1)[0])
                        response_total = int(total_text)
                    except (AttributeError, ValueError):
                        partial.unlink(missing_ok=True)
                        have = 0
                        mode = "wb"
                    else:
                        if unit.lower() != "bytes" or start != have or response_total != package.size:
                            partial.unlink(missing_ok=True)
                            have = 0
                            mode = "wb"
                        else:
                            mode = "ab"
                elif have:
                    have = 0
                    mode = "wb"

                if progress is not None:
                    progress(DownloadProgress(have, expected_total, 0, final_name))
                digest = hashlib.sha256()
                if mode == "ab" and partial.is_file():
                    with partial.open("rb") as existing:
                        for chunk in iter(lambda: existing.read(CHUNK_SIZE), b""):
                            digest.update(chunk)

                try:
                    with partial.open(mode) as output:
                        while True:
                            if cancelled is not None and cancelled():
                                raise _DownloadCancelled
                            chunk = response.read(CHUNK_SIZE)
                            if not chunk:
                                break
                            if cancelled is not None and cancelled():
                                raise _DownloadCancelled
                            have += len(chunk)
                            downloaded_this_run += len(chunk)
                            if have > package.size:
                                partial.unlink(missing_ok=True)
                                return PackageDownload(
                                    DownloadStatus.BROKEN_PACKAGE,
                                    message=f"server sent more than {package.size} bytes",
                                )
                            output.write(chunk)
                            digest.update(chunk)
                            if progress is not None:
                                progress(
                                    DownloadProgress(
                                        have,
                                        package.size,
                                        downloaded_this_run,
                                        final_name,
                                    )
                                )
                        output.flush()
                        os.fsync(output.fileno())
                except _DownloadCancelled:
                    partial.unlink(missing_ok=True)
                    return PackageDownload(DownloadStatus.CANCELLED,
                                           message="automatic download was disabled")
                except (OSError, http.client.HTTPException) as error:
                    if isinstance(error, OSError) and _is_disk_full(error):
                        return PackageDownload(
                            DownloadStatus.DISK_FULL,
                            message="temporary storage is full",
                        )
                    return PackageDownload(
                        DownloadStatus.NETWORK_ERROR,
                        message=str(error),
                    )

            if have != package.size:
                return PackageDownload(
                    DownloadStatus.NETWORK_ERROR,
                    message=f"connection ended at {have} of {package.size} bytes",
                )
            stopped = cancellation_result()
            if stopped is not None:
                return stopped
            actual = digest.hexdigest()
            if actual != package.sha256:
                partial.unlink(missing_ok=True)
                return PackageDownload(
                    DownloadStatus.BROKEN_PACKAGE,
                    sha256=actual,
                    message=f"SHA-256 mismatch: got {actual}",
                )
            os.replace(partial, final)
            return _verify_and_report_final(
                final,
                package,
                trusted_public_key,
                progress,
                downloaded_this_run,
                verified_envelope,
                envelope_signature,
                installation_id,
                cancelled,
            )
    except PackageDownloadError as error:
        return PackageDownload(error.status, message=str(error))
    except OSError as error:
        if _is_disk_full(error):
            return PackageDownload(DownloadStatus.DISK_FULL, message="temporary storage is full")
        return PackageDownload(DownloadStatus.NETWORK_ERROR, message=str(error))


def _verify_and_report_final(
    final: Path,
    package: UpdatePackage,
    trusted_public_key: str | bytes | Path | None,
    progress: ProgressCallback | None,
    downloaded_this_run: int,
    envelope: ReleaseEnvelope | None = None,
    envelope_signature: str | None = None,
    installation_id: str | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PackageDownload:
    if cancelled is not None and cancelled():
        return PackageDownload(DownloadStatus.CANCELLED, message="automatic download was disabled")
    if envelope is not None:
        try:
            verify_release_package(final, envelope)
            verified_ok = True
        except ManifestError as error:
            return PackageDownload(DownloadStatus.BROKEN_PACKAGE, message=str(error))
    else:
        verified = verify_ed25519_signature(
            final,
            package.sha256,
            package.signature or "",
            trusted_public_key,  # checked before transfer in the legacy path
        )
        verified_ok = verified.status == DownloadStatus.DOWNLOADED
    if verified_ok:
        if cancelled is not None and cancelled():
            return PackageDownload(DownloadStatus.CANCELLED, message="automatic download was disabled")
        if envelope is not None and envelope.schema_version == 2:
            if envelope_signature is None or installation_id is None:
                return PackageDownload(
                    DownloadStatus.INVALID_PACKAGE,
                    message="signed envelope v2 pending metadata is incomplete",
                )
            try:
                _write_pending_sidecar(final, envelope, envelope_signature, installation_id)
            except (OSError, PendingUpdateError, ManifestError, ValueError) as error:
                return PackageDownload(
                    DownloadStatus.INVALID_PACKAGE,
                    message=f"could not persist verified pending metadata: {error}",
                )
        if progress is not None:
            progress(
                DownloadProgress(
                    package.size,
                    package.size,
                    downloaded_this_run,
                    final.name,
                )
            )
        return PackageDownload(
            DownloadStatus.DOWNLOADED,
            path=final,
            sha256=package.sha256,
            downloaded_bytes=downloaded_this_run,
        )
    # Do not delete an immutable final candidate here. It may be referenced by a
    # durable recovery record; callers can safely retain or manually quarantine it.
    return verified if envelope is None else PackageDownload(
        DownloadStatus.BROKEN_PACKAGE, message="signed release package verification failed"
    )
