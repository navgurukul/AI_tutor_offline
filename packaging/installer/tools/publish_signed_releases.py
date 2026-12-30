"""Prepare signed release documents, validate uploaded assets, and activate Supabase rows.

The ``prepare`` command signs metadata using a protected runtime key but makes no network
requests. The ``activate`` command verifies the public pin and downloaded GitHub assets before
making the Supabase upsert that exposes a release to clients.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

LAUNCHER = Path(__file__).resolve().parents[1] / "launcher"
sys.path.insert(0, str(LAUNCHER))
import aitutor_updates as updates  # noqa: E402


class SigningConfigurationError(ValueError):
    pass


def _decode_public_pin(key_id: str, encoded_public_key: str) -> tuple[bytes, updates.ReleaseTrustStore]:
    if not key_id:
        raise SigningConfigurationError("AITUTOR_UPDATE_SIGNING_KEY_ID is required")
    if not encoded_public_key:
        raise SigningConfigurationError("AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64 is required")
    try:
        updates.validate_key_id(key_id)
        public_key = base64.b64decode(encoded_public_key, validate=True)
    except (updates.ManifestError, ValueError, base64.binascii.Error) as error:
        raise SigningConfigurationError("approved Ed25519 public key configuration is invalid") from error
    if len(public_key) != 32:
        raise SigningConfigurationError("approved Ed25519 public key must decode to 32 bytes")
    return public_key, updates.ReleaseTrustStore({key_id: public_key})


def validate_supabase_destination(supabase_url: str, approved_host: str) -> str:
    """Return the canonical project origin after exact administrator-host validation.

    The deployed project ref is deliberately configuration, not inferred from the local CLI
    ``project_id`` or accepted from the URL being validated.
    """
    if (not isinstance(approved_host, str) or not approved_host or
            approved_host != approved_host.strip() or approved_host != approved_host.lower()):
        raise SigningConfigurationError("AITUTOR_UPDATE_SUPABASE_HOST must be an explicit lowercase hostname")
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.supabase\.co", approved_host) is None:
        raise SigningConfigurationError("AITUTOR_UPDATE_SUPABASE_HOST must be the approved Supabase project hostname")
    origin = f"https://{approved_host}"
    if not isinstance(supabase_url, str) or supabase_url not in (origin, origin + "/"):
        raise SigningConfigurationError(
            "SUPABASE_URL must exactly match the HTTPS root URL for AITUTOR_UPDATE_SUPABASE_HOST"
        )
    try:
        parts = urlsplit(supabase_url)
        port = parts.port
    except ValueError as error:
        raise SigningConfigurationError("SUPABASE_URL is malformed") from error
    if (parts.scheme != "https" or parts.username is not None or parts.password is not None or
            port is not None or parts.netloc.casefold() != approved_host or
            parts.path not in ("", "/") or parts.query or parts.fragment):
        raise SigningConfigurationError(
            "SUPABASE_URL must be the HTTPS root URL for AITUTOR_UPDATE_SUPABASE_HOST, without credentials, port, path, query, or fragment"
        )
    return origin


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward credential-bearing service-role POST requests to redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open_without_redirect(request: urllib.request.Request, *, timeout: int):
    opener = urllib.request.build_opener(_NoRedirectHandler)
    return opener.open(request, timeout=timeout)


def _package_asset_name(envelope: updates.ReleaseEnvelope) -> str:
    parsed = urlsplit(envelope.package_url)
    name = unquote(parsed.path.rsplit("/", 1)[-1])
    if not name or name in {".", ".."} or Path(name).name != name or "\\" in name:
        raise SigningConfigurationError("release package URL has an unsafe asset name")
    return name


def _verify_asset(path: Path, envelope: updates.ReleaseEnvelope) -> None:
    if not path.is_file() or path.is_symlink():
        raise SigningConfigurationError(f"release package asset is missing or linked: {path.name}")
    if path.stat().st_size != envelope.package_size:
        raise SigningConfigurationError(f"release package size does not match signed metadata: {path.name}")
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    if not secrets.compare_digest(hasher.hexdigest(), envelope.package_sha256):
        raise SigningConfigurationError(f"release package digest does not match signed metadata: {path.name}")


def validate_release_documents(
    output_dir: Path, *, key_id: str, trust_store: updates.ReleaseTrustStore,
    package_assets_dir: Path | None = None,
) -> tuple[tuple[updates.ReleaseEnvelope, str, Path], ...]:
    documents = sorted(output_dir.glob("*.release.json"))
    if not documents:
        raise SigningConfigurationError("no signed release documents were found")
    validated = []
    for path in documents:
        try:
            envelope, signature = updates.parse_signed_release_document(path.read_bytes())
            envelope = updates.verify_release_envelope(envelope, signature, trust_store)
        except (OSError, updates.ManifestError) as error:
            raise SigningConfigurationError(f"signed release document is invalid: {path.name}") from error
        if envelope.key_id != key_id:
            raise SigningConfigurationError(f"release document uses an unexpected key ID: {path.name}")
        package_name = _package_asset_name(envelope)
        package_dir = package_assets_dir if package_assets_dir is not None else output_dir
        _verify_asset(package_dir / package_name, envelope)
        signature_path = output_dir / f"{path.name.removesuffix('.release.json')}.sig"
        try:
            if signature_path.read_bytes() != (signature + "\n").encode("ascii"):
                raise SigningConfigurationError(f"detached signature asset does not match document: {signature_path.name}")
        except OSError as error:
            raise SigningConfigurationError(f"detached signature asset is missing: {signature_path.name}") from error
        validated.append((envelope, signature, path))
    return tuple(validated)


def verify_downloaded_release_assets(
    output_dir: Path, downloaded_assets_dir: Path, *, key_id: str,
    trust_store: updates.ReleaseTrustStore,
) -> tuple[tuple[updates.ReleaseEnvelope, str, Path], ...]:
    """Verify uploaded release documents, detached signatures, and package bytes."""
    validated = validate_release_documents(
        output_dir, key_id=key_id, trust_store=trust_store,
        package_assets_dir=downloaded_assets_dir,
    )
    for _envelope, _signature, document_path in validated:
        remote_doc = downloaded_assets_dir / document_path.name
        signature_name = f"{document_path.name.removesuffix('.release.json')}.sig"
        remote_sig = downloaded_assets_dir / signature_name
        try:
            if remote_doc.read_bytes() != document_path.read_bytes():
                raise SigningConfigurationError(f"uploaded release document differs: {document_path.name}")
            if remote_sig.read_bytes() != (output_dir / signature_name).read_bytes():
                raise SigningConfigurationError(f"uploaded detached signature differs: {signature_name}")
        except OSError as error:
            raise SigningConfigurationError(f"uploaded release metadata is missing: {document_path.name}") from error
    return validated


def publish_release_rows(
    output_dir: Path, *, supabase_url: str, approved_host: str, service_role_key: str,
    key_id: str, encoded_public_key: str, downloaded_assets_dir: Path,
    opener=None,
) -> int:
    """Activate only previously uploaded assets verified against the approved public pin."""
    origin = validate_supabase_destination(supabase_url, approved_host)
    if not service_role_key:
        raise SigningConfigurationError("SUPABASE_SERVICE_ROLE_KEY is required")
    _public_key, trust_store = _decode_public_pin(key_id, encoded_public_key)
    documents = verify_downloaded_release_assets(
        output_dir, downloaded_assets_dir, key_id=key_id, trust_store=trust_store,
    )
    rows = [{
        "release_id": envelope.release_id,
        "manifest_contract": envelope.manifest_contract,
        "version": envelope.version,
        "platform": envelope.platform,
        "architecture": envelope.architecture,
        "variant": envelope.variant,
        "channel": envelope.channel,
        "url": envelope.package_url,
        "sha256": envelope.package_sha256,
        "size_bytes": envelope.package_size,
        "rollout_percent": envelope.rollout_percent,
        "paused": envelope.paused,
        "required": envelope.required,
        "min_supported_version": envelope.minimum_supported_version,
        "notes": list(envelope.notes),
        "signing_key_id": envelope.key_id,
        "envelope_signature": signature,
    } for envelope, signature, _path in documents]
    request = urllib.request.Request(
        f"{origin}/rest/v1/tutor_app_releases?on_conflict=version,platform,architecture,variant,channel",
        data=json.dumps(rows, separators=(",", ":")).encode("utf-8"),
        headers={
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
        method="POST",
    )
    request_opener = opener or _open_without_redirect
    try:
        with request_opener(request, timeout=30) as response:
            status = getattr(response, "status", None)
            if status not in (200, 201, 204):
                raise SigningConfigurationError(f"Supabase release publish returned unexpected HTTP status {status}")
    except urllib.error.HTTPError as error:
        # Do not surface response bodies that could echo request details.
        raise SigningConfigurationError(f"Supabase release publish returned HTTP {error.code}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise SigningConfigurationError(f"Supabase release publish failed: {type(error).__name__}") from error
    return len(rows)


def load_signing_credentials(environ: dict[str, str] | None = None):
    values = os.environ if environ is None else environ
    encoded = values.get("AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64", "")
    key_id = values.get("AITUTOR_UPDATE_SIGNING_KEY_ID", "")
    if not encoded:
        raise SigningConfigurationError("AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64 is required")
    if not key_id:
        raise SigningConfigurationError("AITUTOR_UPDATE_SIGNING_KEY_ID is required")
    try:
        seed = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as error:
        raise SigningConfigurationError("release signing private key is not valid Base64") from error
    if len(seed) != 32:
        raise SigningConfigurationError("release signing private key must decode to a 32-byte Ed25519 seed")
    try:
        updates.validate_key_id(key_id)
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        private_key = Ed25519PrivateKey.from_private_bytes(seed)
    except (updates.ManifestError, ImportError, ValueError) as error:
        raise SigningConfigurationError(f"release signing credentials are invalid: {error}") from error
    return private_key, key_id


def verify_public_key_pin(private_key: object, encoded_public_key: str) -> bytes:
    """Fail closed unless the signing secret matches the administrator-approved public pin."""
    if not encoded_public_key:
        raise SigningConfigurationError("AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64 is required")
    try:
        configured = base64.b64decode(encoded_public_key, validate=True)
        from cryptography.hazmat.primitives import serialization
        derived = private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    except (ValueError, base64.binascii.Error, AttributeError) as error:
        raise SigningConfigurationError("approved Ed25519 public key configuration is invalid") from error
    if len(configured) != 32 or not secrets.compare_digest(configured, derived):
        raise SigningConfigurationError("release private key does not match the approved public key pin")
    return configured


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _package_platform(directory_name: str) -> tuple[str, str, str]:
    if directory_name == "windows-online" or directory_name == "windows-lite":
        return "windows", "x86_64", ".exe"
    if directory_name == "macos-arm64":
        return "macos", "arm64", ".pkg"
    if directory_name == "macos-x86_64":
        return "macos", "x86_64", ".pkg"
    raise SigningConfigurationError(f"unrecognized package directory: {directory_name}")


def sign_package_tree(
    packages_root: Path,
    output_dir: Path,
    *,
    version: str,
    channel: str,
    repository: str,
    tag: str,
    private_key: object,
    key_id: str,
    rollout_percent: int = 100,
    paused: bool = False,
    required: bool = False,
    min_supported_version: str | None = None,
) -> tuple[Path, ...]:
    updates.parse_semver(version)
    if type(rollout_percent) is not int or not 0 <= rollout_percent <= 100:
        raise SigningConfigurationError("rollout_percent must be from 0 through 100")
    if min_supported_version is not None:
        updates.parse_semver(min_supported_version)
    if not repository or "/" not in repository or not tag:
        raise SigningConfigurationError("repository and release tag are required")
    output_dir.mkdir(parents=True, exist_ok=True)
    package_dirs = ("windows-online", "windows-lite", "macos-arm64", "macos-x86_64")
    signed_paths: list[Path] = []
    release_base = f"https://github.com/{repository}/releases/download/{quote(tag, safe='')}/"
    for directory_name in package_dirs:
        package_dir = packages_root / directory_name
        platform_name, architecture, suffix = _package_platform(directory_name)
        packages = sorted(path for path in package_dir.glob(f"*{suffix}") if path.is_file())
        if not packages:
            raise SigningConfigurationError(f"required built package is missing: {package_dir}")
        for source in packages:
            if source.is_symlink():
                raise SigningConfigurationError(f"package is linked: {source.name}")
            destination = output_dir / source.name
            if destination.exists():
                raise SigningConfigurationError(f"package asset name collision: {source.name}")
            shutil.copyfile(source, destination)
            size = destination.stat().st_size
            hasher = hashlib.sha256()
            with destination.open("rb") as package_stream:
                for chunk in iter(lambda: package_stream.read(1024 * 1024), b""):
                    hasher.update(chunk)
            envelope = updates.ReleaseEnvelope(
                schema_version=updates.RELEASE_ENVELOPE_SCHEMA,
                version=version,
                channel=channel,
                platform=platform_name,
                architecture=architecture,
                package_url=release_base + quote(destination.name, safe="-._"),
                package_size=size,
                package_sha256=hasher.hexdigest(),
                key_id=key_id,
                notes=(),
                manifest_contract="mitra-release-envelope/2",
                release_id=f"{tag}:{directory_name}:{destination.name}",
                variant=("lite" if directory_name == "windows-lite" else
                         "online" if directory_name == "windows-online" else "standard"),
                rollout_percent=rollout_percent,
                paused=paused,
                required=required,
                minimum_supported_version=min_supported_version,
            )
            signature = updates.sign_release_envelope(envelope, private_key)
            document_path = output_dir / f"{destination.name}.release.json"
            signature_path = output_dir / f"{destination.name}.sig"
            _atomic_write(document_path, updates.signed_release_document(envelope, signature))
            _atomic_write(signature_path, (signature + "\n").encode("ascii"))
            signed_paths.extend((destination, document_path, signature_path))
    return tuple(signed_paths)


def _add_prepare_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--packages-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", choices=("pilot", "all"), default="all")
    parser.add_argument("--rollout-percent", type=int, default=100)
    parser.add_argument("--paused", action="store_true")
    parser.add_argument("--required", action="store_true")
    parser.add_argument("--min-supported-version")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--tag", required=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="sign and locally validate release assets without network access")
    _add_prepare_arguments(prepare)
    activate = commands.add_parser("activate", help="verify uploaded assets and activate Supabase release rows")
    activate.add_argument("--output-dir", type=Path, required=True)
    activate.add_argument("--downloaded-assets-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        key_id = os.environ.get("AITUTOR_UPDATE_SIGNING_KEY_ID", "")
        encoded_public_key = os.environ.get("AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64", "")
        public_key, trust_store = _decode_public_pin(key_id, encoded_public_key)
        if args.command == "prepare":
            private_key, private_key_id = load_signing_credentials()
            derived_public_key = verify_public_key_pin(
                private_key, encoded_public_key,
            )
            if private_key_id != key_id or not secrets.compare_digest(derived_public_key, public_key):
                raise SigningConfigurationError("signing key ID or public key does not match the approved pin")
            paths = sign_package_tree(
                args.packages_root, args.output_dir, version=args.version, channel=args.channel,
                repository=args.repository, tag=args.tag, private_key=private_key, key_id=private_key_id,
                rollout_percent=args.rollout_percent, paused=args.paused, required=args.required,
                min_supported_version=args.min_supported_version,
            )
            validate_release_documents(args.output_dir, key_id=key_id, trust_store=trust_store)
            for path in paths:
                print(f"Prepared signed release asset: {path.name}")
            return 0
        count = publish_release_rows(
            args.output_dir,
            supabase_url=os.environ.get("SUPABASE_URL", ""),
            approved_host=os.environ.get("AITUTOR_UPDATE_SUPABASE_HOST", ""),
            service_role_key=os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""),
            key_id=key_id,
            encoded_public_key=encoded_public_key,
            downloaded_assets_dir=args.downloaded_assets_dir,
        )
        print(f"Activated {count} signed release row(s) in Supabase")
        return 0
    except (SigningConfigurationError, updates.ManifestError, OSError) as error:
        print(f"::error::Release publication failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
