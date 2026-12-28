"""Tests for the release-only signed-envelope publishing tool."""

from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
LAUNCHER = Path(__file__).resolve().parents[1] / "launcher"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(LAUNCHER))
import aitutor_updates as updates
import publish_signed_releases as publisher


def test_release_signing_fails_when_credentials_are_missing() -> None:
    with pytest.raises(publisher.SigningConfigurationError, match="PRIVATE_KEY_B64 is required"):
        publisher.load_signing_credentials({})
    with pytest.raises(publisher.SigningConfigurationError, match="KEY_ID is required"):
        publisher.load_signing_credentials({
            "AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64": base64.b64encode(b"k" * 32).decode()
        })


def test_release_signing_command_fails_closed_without_secret(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64", raising=False)
    monkeypatch.delenv("AITUTOR_UPDATE_SIGNING_KEY_ID", raising=False)
    result = publisher.main([
        "--packages-root", str(tmp_path / "missing"),
        "--output-dir", str(tmp_path / "out"),
        "--version", "1.2.3", "--channel", "all",
        "--repository", "example/aitutor", "--tag", "installer-1.2.3",
    ])
    assert result == 1
    assert not (tmp_path / "out").exists()


def test_release_tool_writes_package_and_signed_envelope_without_key_artifact(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    root = tmp_path / "packages"
    for name in ("windows-online", "windows-lite", "macos-arm64", "macos-x86_64"):
        directory = root / name
        directory.mkdir(parents=True)
        suffix = ".exe" if name.startswith("windows") else ".pkg"
        (directory / f"AITutor-{name}{suffix}").write_bytes(b"package:" + name.encode())
    private = Ed25519PrivateKey.generate()
    output = tmp_path / "ready"
    paths = publisher.sign_package_tree(
        root, output, version="1.2.3", channel="all", repository="example/aitutor",
        tag="installer-1.2.3", private_key=private, key_id="test-only-publish",
    )
    documents = sorted(output.glob("*.release.json"))
    signatures = sorted(output.glob("*.sig"))
    packages = [path for path in paths if path.suffix in {".exe", ".pkg"}]
    assert len(documents) == len(signatures) == len(packages) == 4
    public = private.public_key().public_bytes_raw()
    trust = updates.ReleaseTrustStore({"test-only-publish": public})
    for document in documents:
        envelope, signature = updates.parse_signed_release_document(document.read_bytes())
        updates.verify_release_envelope(envelope, signature, trust, expected_channel="all")
        package_path = output / Path(envelope.package_url).name
        updates.verify_release_package(package_path, envelope)
        assert envelope.package_sha256 == hashlib.sha256(package_path.read_bytes()).hexdigest()
    assert not any(path.name.endswith((".key", ".private")) for path in output.iterdir())
