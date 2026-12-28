"""Create signed release documents for already-built AI Tutor packages.

The signing key is read only from the protected release job environment and is
never written to disk. This tool does not publish releases itself.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

LAUNCHER = Path(__file__).resolve().parents[1] / "launcher"
sys.path.insert(0, str(LAUNCHER))
import aitutor_updates as updates  # noqa: E402


class SigningConfigurationError(ValueError):
    pass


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
            digest = hasher.hexdigest()
            envelope = updates.ReleaseEnvelope(
                schema_version=updates.RELEASE_ENVELOPE_SCHEMA,
                version=version,
                channel=channel,
                platform=platform_name,
                architecture=architecture,
                package_url=release_base + quote(destination.name, safe="-._"),
                package_size=size,
                package_sha256=digest,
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
            release_document = updates.signed_release_document(envelope, signature)
            document_path = output_dir / f"{destination.name}.release.json"
            signature_path = output_dir / f"{destination.name}.sig"
            _atomic_write(document_path, release_document)
            _atomic_write(signature_path, (signature + "\n").encode("ascii"))
            signed_paths.extend((destination, document_path, signature_path))
    return tuple(signed_paths)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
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
    args = parser.parse_args(argv)
    try:
        private_key, key_id = load_signing_credentials()
        paths = sign_package_tree(
            args.packages_root, args.output_dir, version=args.version, channel=args.channel,
            repository=args.repository, tag=args.tag, private_key=private_key, key_id=key_id,
            rollout_percent=args.rollout_percent, paused=args.paused, required=args.required,
            min_supported_version=args.min_supported_version,
        )
    except (SigningConfigurationError, updates.ManifestError, OSError) as error:
        print(f"::error::Signed release generation failed: {error}", file=sys.stderr)
        return 1
    for path in paths:
        print(f"Prepared signed release asset: {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
