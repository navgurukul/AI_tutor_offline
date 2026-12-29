"""Foundations for checking AI Tutor updates.

This module is intentionally independent of the launcher and installers:
it has no startup side effects, performs no package download or installation,
and uses only the Python standard library.
"""

from __future__ import annotations

import json
import base64
import hashlib
import math
import platform
import re
import socket
import ssl
import http.client
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from types import MappingProxyType
import uuid

SCHEMA_VERSION = 1
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_UPDATE_PACKAGE_BYTES = 8 * 1024 * 1024 * 1024
USER_AGENT = "ai-tutor-updater/1"
RELEASE_ENVELOPE_SCHEMA = 2
RELEASE_ENVELOPE_DOMAIN = b"AI-TUTOR-RELEASE-ENVELOPE\x00v1\x00"
RELEASE_ENVELOPE_V2_DOMAIN = b"AI-TUTOR-RELEASE-ENVELOPE\x00v2\x00"
TRUST_STORE_DOMAIN = b"AI-TUTOR-TRUST-STORE\x00v1\x00"
_KEY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
ENDPOINT_ENV = "AITUTOR_UPDATE_URL"

PYPROJECT = Path(__file__).resolve().parents[3] / "backend" / "pyproject.toml"


class ManifestError(ValueError):
    """A manifest does not satisfy the update contract."""


@dataclass(frozen=True, order=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: tuple[str, ...] = ()
    raw: str = ""


_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def parse_semver(value: object) -> SemVer:
    """Parse SemVer 2.0.0 for the update versions we publish."""
    if not isinstance(value, str) or not value:
        raise ManifestError("version must be a non-empty Semantic Version string")
    match = _SEMVER_RE.fullmatch(value)
    if match is None:
        raise ManifestError(f"invalid Semantic Version: {value!r}")
    prerelease = tuple(match.group(4).split(".")) if match.group(4) else ()
    build = tuple(match.group(5).split(".")) if match.group(5) else ()
    for identifier in prerelease:
        if identifier.isdigit() and len(identifier) > 1 and identifier.startswith("0"):
            raise ManifestError(f"invalid Semantic Version: {value!r}")
    return SemVer(
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        prerelease,
        build,
        value,
    )


def compare_semver(left: object, right: object) -> int:
    """Return -1, 0 or 1 by SemVer precedence; build metadata is ignored."""
    a = parse_semver(left)
    b = parse_semver(right)
    if (a.major, a.minor, a.patch) != (b.major, b.minor, b.patch):
        return -1 if (a.major, a.minor, a.patch) < (b.major, b.minor, b.patch) else 1
    if not a.prerelease and not b.prerelease:
        return 0
    if not a.prerelease:
        return 1
    if not b.prerelease:
        return -1
    for a_part, b_part in zip(a.prerelease, b.prerelease):
        if a_part == b_part:
            continue
        a_numeric = a_part.isdigit()
        b_numeric = b_part.isdigit()
        if a_numeric and b_numeric:
            return -1 if int(a_part) < int(b_part) else 1
        if a_numeric != b_numeric:
            return -1 if a_numeric else 1
        return -1 if a_part < b_part else 1
    return -1 if len(a.prerelease) < len(b.prerelease) else (
        1 if len(a.prerelease) > len(b.prerelease) else 0
    )


def read_app_version(pyproject: Path | None = None) -> str:
    """Read the canonical application version from backend/pyproject.toml."""
    import tomllib

    path = pyproject or PYPROJECT
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        version = data.get("project", {}).get("version")
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ManifestError(f"could not read application version: {error}") from error
    if not isinstance(version, str):
        raise ManifestError("backend/pyproject.toml has no project.version")
    parse_semver(version)
    return version


def read_build_app_version(build_json: Path) -> str:
    """Read the app_version written by the payload build into config/build.json."""
    try:
        data = json.loads(build_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ManifestError(f"could not read build app version: {error}") from error
    if not isinstance(data, dict):
        raise ManifestError("config/build.json must contain a JSON object")
    version = data.get("app_version")
    parse_semver(version)
    return version


def resolve_app_version(
    pyproject: Path | None = None,
    build_json: Path | None = None,
) -> str:
    """Return packaged build metadata when it exists; otherwise the source project version.

    This is the only intended precedence rule: config/build.json is authoritative for an
    installed package, while backend/pyproject.toml is authoritative in source checkouts.
    """
    if build_json is not None and build_json.is_file():
        return read_build_app_version(build_json)
    return read_app_version(pyproject)


@dataclass(frozen=True)
class BuildIdentity:
    app_version: str
    update_channel: str
    install_variant: str
    platform: str
    architecture: str


def validate_build_identity(
    value: object, *, expected_platform: str, expected_architecture: str
) -> BuildIdentity:
    """Validate installed payload update identity without applying version fallbacks."""
    fields = {"app_version", "update_channel", "install_variant", "platform", "architecture"}
    if not isinstance(value, dict) or not fields.issubset(value):
        raise ManifestError("build metadata is missing update identity fields")
    version = value["app_version"]
    parse_semver(version)
    channel, variant = value["update_channel"], value["install_variant"]
    target_platform, architecture = value["platform"], value["architecture"]
    if channel not in {"pilot", "all"}:
        raise ManifestError("build update_channel is unsupported")
    allowed = {"windows": {"x86_64": {"online", "lite"}},
               "macos": {"x86_64": {"standard"}, "arm64": {"standard"}}}
    if target_platform not in allowed or architecture not in allowed[target_platform] or variant not in allowed[target_platform][architecture]:
        raise ManifestError("build platform, architecture, or variant is unsupported")
    if (target_platform, architecture) != (expected_platform, expected_architecture):
        raise ManifestError("build target does not match runtime platform or architecture")
    return BuildIdentity(version, channel, variant, target_platform, architecture)


@dataclass(frozen=True)
class UpdatePackage:
    url: str
    sha256: str
    size: int
    signature: str | None = None


@dataclass(frozen=True)
class UpdateManifest:
    schema: int
    version: str
    published_at: str
    minimum_supported_version: str | None
    notes: tuple[str, ...]
    packages: Mapping[str, UpdatePackage]


@dataclass(frozen=True)
class ReleaseEnvelope:
    """Authenticated metadata for exactly one downloadable release package."""

    schema_version: int
    version: str
    channel: str
    platform: str
    architecture: str
    package_url: str
    package_size: int
    package_sha256: str
    key_id: str
    notes: tuple[str, ...] = ()
    manifest_contract: str = ""
    release_id: str = ""
    variant: str = ""
    rollout_percent: int = 100
    paused: bool = False
    required: bool = False
    minimum_supported_version: str | None = None


@dataclass(frozen=True)
class ReleaseTrustStore:
    """Pinned release keys supplied by trusted application configuration.

    This object is not itself a root of trust. Production callers must construct
    it from keys embedded in the installed supervisor/application, never from
    downloaded metadata, environment variables, or writable user configuration.
    """

    public_keys: Mapping[str, bytes]
    revoked_key_ids: frozenset[str] = frozenset()
    sequence: int = 0

    def __post_init__(self) -> None:
        checked: dict[str, bytes] = {}
        for key_id, key in self.public_keys.items():
            validate_key_id(key_id)
            if not isinstance(key, bytes) or len(key) != 32:
                raise ManifestError(f"trusted key {key_id!r} must be a raw 32-byte Ed25519 key")
            checked[key_id] = bytes(key)
        revoked = frozenset(self.revoked_key_ids)
        if any(not isinstance(item, str) for item in revoked):
            raise ManifestError("revoked key IDs must be strings")
        for item in revoked:
            validate_key_id(item)
        if type(self.sequence) is not int or self.sequence < 0:
            raise ManifestError("trust-store sequence must be a non-negative integer")
        object.__setattr__(self, "public_keys", MappingProxyType(checked))
        object.__setattr__(self, "revoked_key_ids", revoked)


# Release builds generate this module into the payload from the approved public-key repository
# variable. It is part of the original installed application, never read from update metadata,
# process environment, or writable user configuration.
try:
    from aitutor_release_trust import RELEASE_KEY_ID, RELEASE_PUBLIC_KEY_B64

    if RELEASE_KEY_ID and RELEASE_PUBLIC_KEY_B64:
        _release_public_key = base64.b64decode(RELEASE_PUBLIC_KEY_B64, validate=True)
        PRODUCTION_RELEASE_TRUST_STORE: ReleaseTrustStore | None = ReleaseTrustStore(
            {RELEASE_KEY_ID: _release_public_key}
        )
    else:
        PRODUCTION_RELEASE_TRUST_STORE = None
except (ImportError, ValueError, base64.binascii.Error):
    PRODUCTION_RELEASE_TRUST_STORE = None


def production_release_trust_store() -> ReleaseTrustStore | None:
    """Return the build-pinned production store, or None when not configured."""
    return PRODUCTION_RELEASE_TRUST_STORE


def validate_key_id(value: object) -> str:
    if not isinstance(value, str) or _KEY_ID_RE.fullmatch(value) is None:
        raise ManifestError("key_id must be 1-64 lowercase ASCII letters, digits, '.', '_' or '-'")
    return value


def _envelope_dict(envelope: ReleaseEnvelope) -> dict[str, object]:
    if envelope.schema_version == 2:
        return {
            "architecture": envelope.architecture,
            "channel": envelope.channel,
            "key_id": envelope.key_id,
            "manifest_contract": envelope.manifest_contract,
            "min_supported_version": envelope.minimum_supported_version,
            "notes": list(envelope.notes),
            "paused": envelope.paused,
            "platform": envelope.platform,
            "release_id": envelope.release_id,
            "required": envelope.required,
            "rollout_percent": envelope.rollout_percent,
            "schema_version": envelope.schema_version,
            "sha256": envelope.package_sha256,
            "size_bytes": envelope.package_size,
            "url": envelope.package_url,
            "variant": envelope.variant,
            "version": envelope.version,
        }
    return {
        "architecture": envelope.architecture,
        "channel": envelope.channel,
        "key_id": envelope.key_id,
        "notes": list(envelope.notes),
        "package_sha256": envelope.package_sha256,
        "package_size": envelope.package_size,
        "package_url": envelope.package_url,
        "platform": envelope.platform,
        "schema_version": envelope.schema_version,
        "version": envelope.version,
    }


def _canonical_json_bytes(value: object) -> bytes:
    """Serialize the restricted envelope JSON profile deterministically.

    Envelope object keys are fixed ASCII strings, numeric fields are integers,
    and strings must be valid Unicode scalar values. Under those restrictions,
    sorted-key compact UTF-8 JSON is deterministic without an extra dependency.
    """
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8", "strict")
    except (TypeError, ValueError, UnicodeError) as error:
        raise ManifestError(f"value cannot be represented as canonical envelope JSON: {error}") from error


def canonicalize_release_envelope(envelope: ReleaseEnvelope | Mapping[str, object]) -> bytes:
    parsed = parse_release_envelope(envelope)
    return _canonical_json_bytes(_envelope_dict(parsed))


def parse_release_envelope(payload: ReleaseEnvelope | Mapping[str, object] | str | bytes) -> ReleaseEnvelope:
    """Validate an envelope; wire JSON must already use the canonical form."""
    if isinstance(payload, ReleaseEnvelope):
        data: object = _envelope_dict(payload)
    elif isinstance(payload, Mapping):
        data = dict(payload)
    else:
        if isinstance(payload, bytes):
            try:
                text = payload.decode("utf-8", "strict")
            except UnicodeDecodeError as error:
                raise ManifestError("release envelope is not UTF-8") from error
            raw = payload
        elif isinstance(payload, str):
            text = payload
            try:
                raw = text.encode("utf-8", "strict")
            except UnicodeEncodeError as error:
                raise ManifestError("release envelope contains invalid Unicode") from error
        else:
            raise ManifestError("release envelope must be an object or JSON text")
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ManifestError("release envelope is too large")
        try:
            data = _strict_json(text)
        except (ValueError, json.JSONDecodeError) as error:
            raise ManifestError(f"release envelope is not unambiguous JSON: {error}") from error
        if not isinstance(data, dict):
            raise ManifestError("release envelope must be a JSON object")
        checked = _release_envelope_from_dict(data)
        if raw != _canonical_json_bytes(_envelope_dict(checked)):
            raise ManifestError("release envelope JSON is not in canonical form")
        return checked
    return _release_envelope_from_dict(data)


def _release_envelope_from_dict(data: object) -> ReleaseEnvelope:
    if not isinstance(data, dict):
        raise ManifestError("release envelope has unknown or missing fields")
    schema = data.get("schema_version")
    if type(schema) is not int or schema not in {1, 2}:
        raise ManifestError(f"unsupported release envelope schema: {schema!r}")
    fields_v1 = {"schema_version", "version", "channel", "platform", "architecture",
                 "package_url", "package_size", "package_sha256", "key_id", "notes"}
    fields_v2 = {"schema_version", "manifest_contract", "release_id", "version", "platform",
                 "architecture", "variant", "channel", "url", "sha256", "size_bytes",
                 "rollout_percent", "paused", "required", "min_supported_version", "notes", "key_id"}
    if set(data) != (fields_v1 if schema == 1 else fields_v2):
        raise ManifestError("release envelope has unknown or missing fields")
    if schema == 2:
        if data["manifest_contract"] != "mitra-release-envelope/2":
            raise ManifestError("unknown manifest contract")
        if not isinstance(data["release_id"], str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", data["release_id"]
        ):
            raise ManifestError("release_id is invalid")
        if not isinstance(data["channel"], str) or data["channel"] not in {"pilot", "all"}:
            raise ManifestError("channel must be pilot or all")
        if not isinstance(data["variant"], str) or data["variant"] not in {"online", "lite", "standard"}:
            raise ManifestError("variant is unsupported")
        if type(data["rollout_percent"]) is not int or not 0 <= data["rollout_percent"] <= 100:
            raise ManifestError("rollout_percent must be an integer from 0 through 100")
        if type(data["paused"]) is not bool or type(data["required"]) is not bool:
            raise ManifestError("paused and required must be booleans")
        minimum = data["min_supported_version"]
        if minimum is not None:
            parse_semver(minimum)
        url_value, size_value, digest_value = data["url"], data["size_bytes"], data["sha256"]
    else:
        minimum = None
        url_value, size_value, digest_value = data["package_url"], data["package_size"], data["package_sha256"]
    version = parse_semver(data["version"]).raw
    channel = data["channel"]
    if not isinstance(channel, str) or re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,31}", channel) is None:
        raise ManifestError("channel must be a lowercase ASCII identifier")
    platform_name = data["platform"]
    if not isinstance(platform_name, str) or platform_name not in {"windows", "macos"}:
        raise ManifestError("platform must be windows or macos")
    architecture = data["architecture"]
    if not isinstance(architecture, str) or architecture not in {"x86_64", "arm64"}:
        raise ManifestError("architecture must be x86_64 or arm64")
    if platform_name == "windows" and architecture != "x86_64":
        raise ManifestError("unsupported Windows architecture")
    package_url = _https_url(url_value, "url" if schema == 2 else "package_url")
    size = size_value
    if not _is_int(size) or size <= 0 or size > MAX_UPDATE_PACKAGE_BYTES:
        raise ManifestError("package_size must be a positive bounded integer")
    digest = digest_value
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-fA-F]{64}", digest) is None:
        raise ManifestError("package_sha256 must be a 64-character hexadecimal SHA-256")
    key_id = validate_key_id(data["key_id"])
    notes = data["notes"]
    if not isinstance(notes, list) or len(notes) > 100 or any(not isinstance(item, str) for item in notes):
        raise ManifestError("notes must be an array of at most 100 strings")
    try:
        for value in [version, channel, platform_name, architecture, package_url, key_id, *notes]:
            value.encode("utf-8", "strict")
    except UnicodeEncodeError as error:
        raise ManifestError("release envelope contains invalid Unicode") from error
    variant = data.get("variant", "")
    if schema == 2:
        if platform_name == "windows" and architecture != "x86_64":
            raise ManifestError("unsupported Windows architecture")
        if platform_name == "windows" and variant not in {"online", "lite"}:
            raise ManifestError("Windows variant must be online or lite")
        if platform_name == "macos" and variant != "standard":
            raise ManifestError("macOS variant must be standard")
    return ReleaseEnvelope(
        schema, version, channel, platform_name, architecture, package_url, size,
        digest.lower(), key_id, tuple(notes),
        data.get("manifest_contract", ""), data.get("release_id", ""), variant,
        data.get("rollout_percent", 100), data.get("paused", False),
        data.get("required", False), minimum,
    )


def _load_ed25519_private_key(private_key: object):
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        if isinstance(private_key, Ed25519PrivateKey):
            return private_key
        if isinstance(private_key, bytes) and len(private_key) == 32:
            return Ed25519PrivateKey.from_private_bytes(private_key)
    except ImportError as error:
        raise ManifestError("Ed25519 verifier is unavailable") from error
    raise ManifestError("private key must be an Ed25519 key or raw 32-byte seed")


def _load_ed25519_public_key(public_key: object):
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        if isinstance(public_key, Ed25519PublicKey):
            return public_key
        if isinstance(public_key, bytes) and len(public_key) == 32:
            return Ed25519PublicKey.from_public_bytes(public_key)
    except ImportError as error:
        raise ManifestError("Ed25519 verifier is unavailable") from error
    raise ManifestError("trusted public key must be an Ed25519 key or raw 32-byte key")


def sign_release_envelope(envelope: ReleaseEnvelope | Mapping[str, object], private_key: object) -> str:
    """Return standard-base64 Ed25519 signature over the domain-separated envelope."""
    parsed = parse_release_envelope(envelope)
    domain = RELEASE_ENVELOPE_V2_DOMAIN if parsed.schema_version == 2 else RELEASE_ENVELOPE_DOMAIN
    message = domain + canonicalize_release_envelope(parsed)
    try:
        return base64.b64encode(_load_ed25519_private_key(private_key).sign(message)).decode("ascii")
    except (TypeError, ValueError) as error:
        raise ManifestError(f"could not sign release envelope: {error}") from error


def verify_release_envelope(
    payload: ReleaseEnvelope | Mapping[str, object] | str | bytes,
    signature: str,
    trust_store: ReleaseTrustStore,
    *, expected_channel: str | None = None, expected_platform: str | None = None,
    expected_architecture: str | None = None,
) -> ReleaseEnvelope:
    """Verify metadata against the caller's separately pinned trust store."""
    if not isinstance(trust_store, ReleaseTrustStore):
        raise ManifestError("a separately configured ReleaseTrustStore is required")
    envelope = parse_release_envelope(payload)
    if envelope.key_id in trust_store.revoked_key_ids:
        raise ManifestError(f"release signing key is revoked: {envelope.key_id}")
    key = trust_store.public_keys.get(envelope.key_id)
    if key is None:
        raise ManifestError(f"unknown release signing key: {envelope.key_id}")
    if expected_channel is not None and envelope.channel != expected_channel:
        raise ManifestError("release channel does not match policy")
    if expected_platform is not None and envelope.platform != expected_platform:
        raise ManifestError("release platform does not match this system")
    if expected_architecture is not None and envelope.architecture != expected_architecture:
        raise ManifestError("release architecture does not match this system")
    try:
        signature_bytes = base64.b64decode(signature, validate=True)
        if len(signature_bytes) != 64:
            raise ValueError("signature must be 64 bytes")
        _load_ed25519_public_key(key).verify(
            signature_bytes,
            (RELEASE_ENVELOPE_V2_DOMAIN if envelope.schema_version == 2 else RELEASE_ENVELOPE_DOMAIN)
            + canonicalize_release_envelope(envelope),
        )
    except Exception as error:
        try:
            from cryptography.exceptions import InvalidSignature
        except ImportError:
            InvalidSignature = ()  # type: ignore[assignment]
        if isinstance(error, InvalidSignature) or isinstance(error, (ValueError, TypeError)):
            raise ManifestError("release envelope signature is invalid") from error
        raise
    return envelope


def signed_release_document(envelope: ReleaseEnvelope | Mapping[str, object], signature: str) -> bytes:
    """Serialize the envelope plus detached signature as canonical transport JSON."""
    parsed = parse_release_envelope(envelope)
    try:
        raw_signature = base64.b64decode(signature, validate=True)
    except (ValueError, base64.binascii.Error) as error:
        raise ManifestError("release signature is not valid Base64") from error
    if len(raw_signature) != 64:
        raise ManifestError("release signature must be 64 bytes")
    return _canonical_json_bytes({"envelope": _envelope_dict(parsed), "signature": signature})


def parse_signed_release_document(payload: str | bytes) -> tuple[ReleaseEnvelope, str]:
    """Parse canonical transport JSON; rejects duplicate keys and extra fields."""
    if isinstance(payload, bytes):
        raw = payload
        try:
            text = payload.decode("utf-8", "strict")
        except UnicodeDecodeError as error:
            raise ManifestError("signed release document is not UTF-8") from error
    elif isinstance(payload, str):
        text = payload
        try:
            raw = text.encode("utf-8", "strict")
        except UnicodeEncodeError as error:
            raise ManifestError("signed release document contains invalid Unicode") from error
    else:
        raise ManifestError("signed release document must be JSON text")
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ManifestError("signed release document is too large")
    try:
        data = _strict_json(text)
    except (ValueError, json.JSONDecodeError) as error:
        raise ManifestError(f"signed release document is ambiguous or invalid: {error}") from error
    if not isinstance(data, dict) or set(data) != {"envelope", "signature"}:
        raise ManifestError("signed release document has unknown or missing fields")
    envelope = parse_release_envelope(data["envelope"])
    signature = data["signature"]
    if not isinstance(signature, str):
        raise ManifestError("release signature must be a Base64 string")
    canonical = signed_release_document(envelope, signature)
    if raw != canonical:
        raise ManifestError("signed release document is not canonical")
    return envelope, signature


def verify_release_package(path: Path, envelope: ReleaseEnvelope) -> None:
    """Verify package length and digest against an already verified envelope."""
    envelope = parse_release_envelope(envelope)
    try:
        if path.is_symlink() or not path.is_file():
            raise ManifestError("release package is missing or linked")
        if path.stat().st_size != envelope.package_size:
            raise ManifestError("release package size does not match signed envelope")
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as error:
        raise ManifestError(f"release package cannot be read: {error}") from error
    if digest.hexdigest() != envelope.package_sha256:
        raise ManifestError("release package SHA-256 does not match signed envelope")


def verify_trust_store_update(
    payload: Mapping[str, object] | str | bytes,
    signature: str,
    *, root_public_key: bytes,
    current: ReleaseTrustStore,
) -> ReleaseTrustStore:
    """Apply a sequential trust-store update signed by an independently pinned offline root."""
    if isinstance(payload, bytes):
        try:
            raw = payload
            data = _strict_json(payload.decode("utf-8", "strict"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
            raise ManifestError("trust-store update is invalid JSON") from error
    elif isinstance(payload, str):
        try:
            raw = payload.encode("utf-8", "strict")
            data = _strict_json(payload)
        except (UnicodeEncodeError, ValueError, json.JSONDecodeError) as error:
            raise ManifestError("trust-store update is invalid JSON") from error
    else:
        data = dict(payload)
        raw = _canonical_json_bytes(data)
    if not isinstance(data, dict) or set(data) != {"schema_version", "sequence", "keys", "revoked_key_ids"}:
        raise ManifestError("trust-store update has unknown or missing fields")
    if raw != _canonical_json_bytes(data):
        raise ManifestError("trust-store update is not canonical")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ManifestError("unsupported trust-store update schema")
    if type(data["sequence"]) is not int or data["sequence"] != current.sequence + 1:
        raise ManifestError("trust-store update sequence is stale or has a gap")
    keys_value = data["keys"]
    revoked_value = data["revoked_key_ids"]
    if not isinstance(keys_value, dict) or not isinstance(revoked_value, list):
        raise ManifestError("trust-store keys or revocation list is malformed")
    keys: dict[str, bytes] = {}
    try:
        for key_id, encoded in keys_value.items():
            validate_key_id(key_id)
            key = base64.b64decode(encoded, validate=True) if isinstance(encoded, str) else b""
            if len(key) != 32:
                raise ValueError("key must decode to 32 bytes")
            keys[key_id] = key
    except (ValueError, base64.binascii.Error) as error:
        raise ManifestError("trust-store contains an invalid public key") from error
    revoked = frozenset(validate_key_id(item) for item in revoked_value)
    if not current.revoked_key_ids.issubset(revoked):
        raise ManifestError("revoked keys cannot be reactivated")
    if not (set(current.public_keys) - set(keys)).issubset(revoked):
        raise ManifestError("removed trusted keys must be explicitly revoked")
    if set(keys).intersection(revoked):
        raise ManifestError("revoked keys cannot remain in the active key set")
    if not revoked.issubset(set(keys) | set(current.public_keys)):
        raise ManifestError("cannot revoke an unknown key")
    try:
        sig = base64.b64decode(signature, validate=True)
        _load_ed25519_public_key(root_public_key).verify(sig, TRUST_STORE_DOMAIN + raw)
    except Exception as error:
        raise ManifestError("offline-root trust-store signature is invalid") from error
    return ReleaseTrustStore(keys, revoked, data["sequence"])


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _https_url(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ManifestError(f"{field} must be a non-empty HTTPS URL")
    if any(character.isspace() or ord(character) < 32 for character in value):
        raise ManifestError(f"{field} must be a valid HTTPS URL")
    parsed = urlsplit(value)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ManifestError(f"{field} must be a non-empty HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise ManifestError(f"{field} must not contain URL credentials")
    if parsed.fragment:
        raise ManifestError(f"{field} must not contain a URL fragment")
    try:
        if parsed.hostname is None:
            raise ManifestError(f"{field} must be a valid HTTPS URL")
    except ValueError as error:
        raise ManifestError(f"{field} must be a valid HTTPS URL") from error
    return value


_RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
    r"(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def _published_timestamp(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ManifestError("published_at must be a non-empty RFC 3339 timestamp")
    if _RFC3339_RE.fullmatch(value) is None:
        raise ManifestError("published_at must be a valid RFC 3339 timestamp")
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ManifestError("published_at must be a valid RFC 3339 timestamp") from error
    if timestamp.tzinfo is None:
        raise ManifestError("published_at must include a timezone")
    return value


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"invalid JSON constant: {value}")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _strict_json(text: str) -> object:
    return json.loads(
        text,
        parse_constant=_reject_json_constant,
        object_pairs_hook=_reject_duplicate_keys,
    )


def parse_manifest(payload: str | bytes | Mapping[str, object]) -> UpdateManifest:
    """Parse and validate a version 1 update manifest."""
    if isinstance(payload, Mapping):
        data = dict(payload)
    else:
        if isinstance(payload, bytes):
            if len(payload) > MAX_MANIFEST_BYTES:
                raise ManifestError("manifest is too large")
            try:
                text = payload.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ManifestError("manifest is not valid UTF-8") from error
        else:
            if not isinstance(payload, str):
                raise ManifestError("manifest must be JSON text or an object")
            text = payload
        if len(text.encode("utf-8")) > MAX_MANIFEST_BYTES:
            raise ManifestError("manifest is too large")
        try:
            parsed = _strict_json(text)
        except json.JSONDecodeError as error:
            raise ManifestError(f"manifest is not valid JSON: {error.msg}") from error
        except ValueError as error:
            raise ManifestError(f"manifest is not valid JSON: {error}") from error
        if not isinstance(parsed, dict):
            raise ManifestError("manifest must be a JSON object")
        data = parsed

    schema = data.get("schema")
    if not _is_int(schema) or schema != SCHEMA_VERSION:
        raise ManifestError(f"unsupported manifest schema: {schema!r}")
    parse_semver(data.get("version"))
    version = data["version"]
    published_at = _published_timestamp(data.get("published_at"))

    minimum = data.get("minimum_supported_version")
    if minimum is not None:
        parse_semver(minimum)

    notes_value = data.get("notes", [])
    if not isinstance(notes_value, list) or not all(isinstance(note, str) for note in notes_value):
        raise ManifestError("notes must be an array of strings")

    packages_value = data.get("packages")
    if not isinstance(packages_value, dict) or not packages_value:
        raise ManifestError("packages must be a non-empty object")

    packages: dict[str, UpdatePackage] = {}
    for key, value in packages_value.items():
        if not isinstance(key, str) or not key:
            raise ManifestError("package keys must be non-empty strings")
        if not isinstance(value, dict):
            raise ManifestError(f"package {key} must be an object")
        url = _https_url(value.get("url"), f"packages.{key}.url")
        sha256 = value.get("sha256")
        if not isinstance(sha256, str) or re.fullmatch(r"[0-9a-fA-F]{64}", sha256) is None:
            raise ManifestError(f"packages.{key}.sha256 must be a 64-character hexadecimal SHA-256")
        size = value.get("size")
        if not _is_int(size) or size < 0:
            raise ManifestError(f"packages.{key}.size must be a non-negative integer")
        if size > MAX_UPDATE_PACKAGE_BYTES:
            raise ManifestError(
                f"packages.{key}.size exceeds the {MAX_UPDATE_PACKAGE_BYTES}-byte package limit"
            )
        signature = value.get("signature")
        if signature is not None and (not isinstance(signature, str) or not signature):
            raise ManifestError(f"packages.{key}.signature must be a non-empty string")
        packages[key] = UpdatePackage(url, sha256.lower(), size, signature)

    return UpdateManifest(
        schema=SCHEMA_VERSION,
        version=version,
        published_at=published_at,
        minimum_supported_version=minimum if isinstance(minimum, str) else None,
        notes=tuple(notes_value),
        packages=packages,
    )


@dataclass(frozen=True)
class PlatformTarget:
    key: str
    system: str
    architecture: str


def detect_platform(
    platform_system: str | None = None,
    machine: str | None = None,
) -> PlatformTarget:
    """Detect the manifest package key for Windows x86-64 and macOS arm64/x86-64."""
    system = (platform_system or platform.system()).strip().lower()
    architecture = (machine or platform.machine()).strip().lower()
    if system == "windows":
        if architecture in ("amd64", "x86_64", "x64"):
            return PlatformTarget("windows-x86_64", "windows", "x86_64")
    elif system == "darwin":
        if architecture in ("arm64", "aarch64"):
            return PlatformTarget("macos-arm64", "darwin", "arm64")
        if architecture in ("x86_64", "amd64", "x64"):
            return PlatformTarget("macos-x86_64", "darwin", "x86_64")
    return PlatformTarget("unsupported", system or "unknown", architecture or "unknown")


class CheckStatus(str, Enum):
    UPDATE_AVAILABLE = "update_available"
    UP_TO_DATE = "up_to_date"
    ENDPOINT_MISSING = "endpoint_missing"
    ENDPOINT_UNAVAILABLE = "endpoint_unavailable"
    NETWORK_ERROR = "network_error"
    INVALID_MANIFEST = "invalid_manifest"
    UNSUPPORTED_PLATFORM = "unsupported_platform"
    UNSUPPORTED_VERSION = "unsupported_version"
    TRUST_NOT_CONFIGURED = "trust_not_configured"
    INVALID_SIGNATURE = "invalid_signature"
    UNKNOWN_SIGNING_KEY = "unknown_signing_key"
    REVOKED_SIGNING_KEY = "revoked_signing_key"
    POLICY_MISMATCH = "policy_mismatch"
    UPDATES_DISABLED = "updates_disabled"
    PAUSED = "paused"
    OUTSIDE_ROLLOUT = "outside_rollout"
    UNKNOWN_CONTRACT = "unknown_contract"


@dataclass(frozen=True)
class UpdateCheck:
    status: CheckStatus
    manifest: UpdateManifest | None = None
    package: UpdatePackage | None = None
    message: str | None = None
    envelope: ReleaseEnvelope | None = None
    envelope_signature: str | None = None


OpenUrl = Callable[[urllib.request.Request, float], object]


def select_platform_package(
    manifest: UpdateManifest,
    platform_target: PlatformTarget,
) -> UpdatePackage | None:
    """Select exactly one validated package for a detected platform."""
    if platform_target.key == "unsupported":
        return None
    return manifest.packages.get(platform_target.key)


def check_legacy_manifest_for_update(
    current_version: str,
    *,
    endpoint: str | None = None,
    environ: Mapping[str, str] | None = None,
    platform_target: PlatformTarget | None = None,
    timeout: float = 10.0,
    open_url: OpenUrl | None = None,
) -> UpdateCheck:
    """Explicit compatibility checker; never authorizes the automatic update path."""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or timeout <= 0
        or not math.isfinite(timeout)
    ):
        return UpdateCheck(
            CheckStatus.NETWORK_ERROR,
            message="update timeout must be a positive finite number",
        )

    try:
        parse_semver(current_version)
    except ManifestError as error:
        return UpdateCheck(CheckStatus.UNSUPPORTED_VERSION, message=str(error))

    target = platform_target or detect_platform()
    if target.key == "unsupported":
        return UpdateCheck(
            CheckStatus.UNSUPPORTED_PLATFORM,
            message=f"unsupported platform: {target.system}/{target.architecture}",
        )

    source = endpoint
    if source is None:
        values = environ if environ is not None else __import__("os").environ
        source = values.get(ENDPOINT_ENV)
    if not isinstance(source, str) or not source.strip():
        return UpdateCheck(CheckStatus.ENDPOINT_MISSING, message=f"{ENDPOINT_ENV} is not configured")
    source = source.strip()
    try:
        source = _https_url(source, "update endpoint")
    except ManifestError as error:
        return UpdateCheck(
            CheckStatus.ENDPOINT_UNAVAILABLE,
            message=str(error),
        )

    request = urllib.request.Request(
        source,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    opener = open_url or urllib.request.urlopen
    try:
        with opener(request, timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            if status == 204:
                return UpdateCheck(CheckStatus.UP_TO_DATE,
                                   message="release service has no eligible update")
            if status is not None and status != 200:
                return UpdateCheck(
                    CheckStatus.ENDPOINT_UNAVAILABLE,
                    message=f"update endpoint returned HTTP {status}",
                )
            geturl = getattr(response, "geturl", None)
            if geturl is not None:
                try:
                    final_endpoint = geturl()
                    _https_url(final_endpoint, "update manifest redirect")
                except ManifestError as error:
                    return UpdateCheck(
                        CheckStatus.ENDPOINT_UNAVAILABLE,
                        message=str(error),
                    )
            body = response.read(MAX_MANIFEST_BYTES + 1)
    except urllib.error.HTTPError as error:
        return UpdateCheck(
            CheckStatus.ENDPOINT_UNAVAILABLE,
            message=f"update endpoint returned HTTP {error.code}",
        )
    except (
        urllib.error.URLError,
        socket.timeout,
        TimeoutError,
        http.client.HTTPException,
        ssl.SSLError,
        OSError,
    ) as error:
        return UpdateCheck(CheckStatus.NETWORK_ERROR, message=str(error))

    if isinstance(body, str):
        body = body.encode("utf-8")
    if not isinstance(body, bytes):
        return UpdateCheck(CheckStatus.INVALID_MANIFEST, message="update manifest response is not bytes")
    if len(body) > MAX_MANIFEST_BYTES:
        return UpdateCheck(CheckStatus.INVALID_MANIFEST, message="update manifest is too large")

    try:
        manifest = parse_manifest(body)
    except ManifestError as error:
        return UpdateCheck(CheckStatus.INVALID_MANIFEST, message=str(error))

    if manifest.minimum_supported_version is not None:
        if compare_semver(current_version, manifest.minimum_supported_version) < 0:
            return UpdateCheck(
                CheckStatus.UNSUPPORTED_VERSION,
                manifest=manifest,
                message=f"current version {current_version} is below minimum_supported_version "
                        f"{manifest.minimum_supported_version}",
            )

    package = select_platform_package(manifest, target)
    if package is None:
        return UpdateCheck(
            CheckStatus.UNSUPPORTED_PLATFORM,
            manifest=manifest,
            message=f"manifest has no package for {target.key}",
        )

    if compare_semver(manifest.version, current_version) <= 0:
        return UpdateCheck(CheckStatus.UP_TO_DATE, manifest=manifest, package=package)
    return UpdateCheck(
        CheckStatus.UPDATE_AVAILABLE,
        manifest=manifest,
        package=package,
    )


def _check_for_update_with_trust(
    current_version: str,
    *,
    build_identity: Mapping[str, object] | None,
    endpoint: str | None = None,
    environ: Mapping[str, str] | None = None,
    platform_target: PlatformTarget | None = None,
    channel: str | None = None,
    variant: str | None = None,
    installation_id: str | None = None,
    device_installation_id: str | None = None,
    global_updates_enabled: bool = True,
    device_updates_enabled: bool = True,
    configured_store: ReleaseTrustStore | None = None,
    timeout: float = 10.0,
    open_url: OpenUrl | None = None,
) -> UpdateCheck:
    """Check an automatic update feed; only verified signed envelopes authorize.

    `trust_store` is an explicit injection point for tests/build-pinned trust.
    Normal production calls use only `production_release_trust_store()`.
    Legacy schema-1 manifests are intentionally rejected here.
    """
    if build_identity is None:
        return UpdateCheck(CheckStatus.POLICY_MISMATCH, message="installed build identity is missing")
    target = platform_target or detect_platform()
    try:
        identity = validate_build_identity(
            dict(build_identity), expected_platform="windows" if target.system == "windows" else "macos",
            expected_architecture=target.architecture,
        )
    except (ManifestError, TypeError, ValueError) as error:
        return UpdateCheck(CheckStatus.POLICY_MISMATCH, message=f"installed build identity refused: {error}")
    if (current_version != identity.app_version
            or (channel is not None and channel != identity.update_channel)
            or (variant is not None and variant != identity.install_variant)):
        return UpdateCheck(CheckStatus.POLICY_MISMATCH, message="duplicate update arguments conflict with build identity")
    current_version, channel, variant = identity.app_version, identity.update_channel, identity.install_variant
    if (not isinstance(configured_store, ReleaseTrustStore)
            or not configured_store.public_keys):
        return UpdateCheck(
            CheckStatus.TRUST_NOT_CONFIGURED,
            message="no production release trust key is configured; automatic update authorization is disabled",
        )
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or timeout <= 0 or not math.isfinite(timeout)):
        return UpdateCheck(CheckStatus.NETWORK_ERROR, message="update timeout must be positive")
    try:
        parse_semver(current_version)
    except ManifestError as error:
        return UpdateCheck(CheckStatus.UNSUPPORTED_VERSION, message=str(error))
    if channel not in {"pilot", "all"}:
        return UpdateCheck(CheckStatus.POLICY_MISMATCH, message="channel policy is invalid")

    if target.key == "unsupported" or target.system not in {"windows", "darwin"}:
        return UpdateCheck(CheckStatus.UNSUPPORTED_PLATFORM,
                           message=f"unsupported platform: {target.system}/{target.architecture}")
    try:
        if not isinstance(installation_id, str) or str(uuid.UUID(installation_id)) != installation_id:
            raise ValueError("installation ID must be a canonical UUID")
        device_id = installation_id if device_installation_id is None else device_installation_id
        if not isinstance(device_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{8,64}", device_id) is None:
            raise ValueError("device installation ID is malformed")
    except (AttributeError, TypeError, ValueError) as error:
        return UpdateCheck(CheckStatus.POLICY_MISMATCH, message=str(error))
    source = endpoint
    if source is None:
        values = environ if environ is not None else __import__("os").environ
        source = values.get(ENDPOINT_ENV)
    if not isinstance(source, str) or not source.strip():
        return UpdateCheck(CheckStatus.ENDPOINT_MISSING,
                           message=f"{ENDPOINT_ENV} is not configured")
    try:
        source = _https_url(source.strip(), "update endpoint")
    except ManifestError as error:
        return UpdateCheck(CheckStatus.ENDPOINT_UNAVAILABLE, message=str(error))

    # The endpoint is a base function URL. Required target and installation context is always
    # generated from the validated local identity; endpoint query values cannot override it.
    parts = urlsplit(source)
    owned = {"platform", "architecture", "variant", "channel", "installation_id", "device_install_id"}
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key not in owned]
    query.extend((
        ("platform", "windows" if target.system == "windows" else "macos"),
        ("architecture", target.architecture),
        ("variant", identity.install_variant),
        ("channel", identity.update_channel),
        ("installation_id", installation_id),
        ("device_install_id", device_id),
    ))
    source = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))

    request = urllib.request.Request(
        source, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
    )
    try:
        with (open_url or urllib.request.urlopen)(request, timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            if status == 204:
                return UpdateCheck(CheckStatus.UP_TO_DATE,
                                   message="release service has no eligible update")
            if status is not None and status != 200:
                return UpdateCheck(CheckStatus.ENDPOINT_UNAVAILABLE,
                                   message=f"update endpoint returned HTTP {status}")
            geturl = getattr(response, "geturl", None)
            if geturl is not None:
                _https_url(geturl(), "signed release redirect")
            body = response.read(MAX_MANIFEST_BYTES + 1)
    except urllib.error.HTTPError as error:
        return UpdateCheck(CheckStatus.ENDPOINT_UNAVAILABLE,
                           message=f"update endpoint returned HTTP {error.code}")
    except (urllib.error.URLError, socket.timeout, TimeoutError, http.client.HTTPException,
            ssl.SSLError, OSError, ManifestError) as error:
        return UpdateCheck(CheckStatus.NETWORK_ERROR, message=str(error))

    if isinstance(body, str):
        try:
            body = body.encode("utf-8", "strict")
        except UnicodeEncodeError as error:
            return UpdateCheck(CheckStatus.INVALID_MANIFEST, message=str(error))
    if not isinstance(body, bytes) or len(body) > MAX_MANIFEST_BYTES:
        return UpdateCheck(CheckStatus.INVALID_MANIFEST,
                           message="signed release response is not bytes or exceeds the size limit")
    try:
        envelope, signature = parse_signed_release_document(body)
    except ManifestError as error:
        if "unknown manifest contract" in str(error):
            return UpdateCheck(CheckStatus.UNKNOWN_CONTRACT,
                               message=f"ignored unknown manifest contract: {error}")
        return UpdateCheck(CheckStatus.INVALID_MANIFEST, message=str(error))
    expected_variant = identity.install_variant
    if envelope.schema_version != 2:
        return UpdateCheck(CheckStatus.UNKNOWN_CONTRACT,
                           message="automatic update requires signed manifest contract version 2")
    try:
        verify_release_envelope(
            envelope, signature, configured_store, expected_channel=channel,
            expected_platform="windows" if target.system == "windows" else "macos",
            expected_architecture=target.architecture,
        )
    except ManifestError as error:
        message = str(error)
        if "unknown release signing key" in message:
            return UpdateCheck(CheckStatus.UNKNOWN_SIGNING_KEY, message=message)
        if "revoked" in message:
            return UpdateCheck(CheckStatus.REVOKED_SIGNING_KEY, message=message)
        if "does not match policy" in message or "does not match this system" in message:
            return UpdateCheck(CheckStatus.POLICY_MISMATCH, message=message)
        return UpdateCheck(CheckStatus.INVALID_SIGNATURE, message=message)

    if envelope.variant != expected_variant:
        return UpdateCheck(CheckStatus.POLICY_MISMATCH,
                           message="release variant does not match this installation")
    if compare_semver(envelope.version, current_version) <= 0:
        package = UpdatePackage(envelope.package_url, envelope.package_sha256, envelope.package_size)
        return UpdateCheck(CheckStatus.UP_TO_DATE, package=package, envelope=envelope,
                           envelope_signature=signature)
    if installation_id is None:
        return UpdateCheck(CheckStatus.POLICY_MISMATCH,
                           message="stable installation ID is required for rollout policy")
    from aitutor_update_engine import UpdatePolicy, evaluate_policy

    decision = evaluate_policy(
        UpdatePolicy(envelope.release_id, envelope.version, envelope.platform,
                     envelope.architecture, envelope.variant, envelope.channel,
                     envelope.rollout_percent, envelope.paused, envelope.required,
                     envelope.minimum_supported_version),
        installation_id=installation_id,
        current_version=current_version,
        platform="windows" if target.system == "windows" else "macos",
        architecture=target.architecture,
        variant=expected_variant,
        channel=channel,
        global_enabled=global_updates_enabled,
        device_enabled=device_updates_enabled,
    )
    if not decision.eligible:
        status = {
            "globally_disabled": CheckStatus.UPDATES_DISABLED,
            "device_disabled": CheckStatus.UPDATES_DISABLED,
            "paused": CheckStatus.PAUSED,
            "outside_rollout": CheckStatus.OUTSIDE_ROLLOUT,
        }.get(decision.reason, CheckStatus.POLICY_MISMATCH)
        return UpdateCheck(status, envelope=envelope, envelope_signature=signature,
                           message=decision.reason)

    package = UpdatePackage(envelope.package_url, envelope.package_sha256, envelope.package_size)
    if compare_semver(envelope.version, current_version) <= 0:
        return UpdateCheck(CheckStatus.UP_TO_DATE, package=package, envelope=envelope,
                           envelope_signature=signature)
    return UpdateCheck(CheckStatus.UPDATE_AVAILABLE, package=package, envelope=envelope,
                       envelope_signature=signature)


def check_for_update(current_version: str, **kwargs: object) -> UpdateCheck:
    """Production authorization; trust always comes from application-controlled pins."""
    if "trust_store" in kwargs or "configured_store" in kwargs:
        return UpdateCheck(CheckStatus.TRUST_NOT_CONFIGURED,
                           message="caller-supplied trust is forbidden for production update checks")
    return _check_for_update_with_trust(
        current_version, **kwargs, configured_store=production_release_trust_store()
    )


def check_for_update_for_testing(
    current_version: str, *, trust_store: ReleaseTrustStore, **kwargs: object
) -> UpdateCheck:
    """Explicit test-only checker using an ephemeral caller-provided trust store."""
    if not isinstance(trust_store, ReleaseTrustStore):
        return UpdateCheck(CheckStatus.TRUST_NOT_CONFIGURED,
                           message="test checker requires an explicit ReleaseTrustStore")
    return _check_for_update_with_trust(current_version, **kwargs, configured_store=trust_store)
