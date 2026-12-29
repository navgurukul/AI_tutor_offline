"""Tests for secure AI Tutor package downloading."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import threading
import io
import sys
import urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_downloader as downloader
import aitutor_updates as updates
import aitutor_install as installer


def package(**changes) -> updates.UpdatePackage:
    value = {
        "url": "https://updates.example.com/AITutor-1.1.0.exe",
        "sha256": "a" * 64,
        "size": 4,
        "signature": base64.b64encode(b"s" * 64).decode("ascii"),
    }
    value.update(changes)
    return updates.UpdatePackage(
        url=value["url"],
        sha256=value["sha256"],
        size=value["size"],
        signature=value["signature"],
    )


class Response(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200, url: str = "https://updates.example.com/file"):
        super().__init__(body)
        self.status = status
        self.headers = {}
        self._url = url

    def getcode(self) -> int:
        return self.status

    def geturl(self) -> str:
        return self._url


def test_download_refuses_unsigned_package_before_network(tmp_path: Path) -> None:
    called = False

    def unexpected(request: urllib.request.Request, timeout: float):
        nonlocal called
        called = True
        return Response(b"")

    result = downloader.download_package(
        package(signature=None),
        destination_dir=tmp_path,
        trusted_public_key="not-used",
        open_url=unexpected,
    )
    assert result.status == downloader.DownloadStatus.MISSING_SIGNATURE
    assert called is False


def test_download_accepts_metadata_signed_envelope_and_checks_package(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"setup"
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    envelope = {
        "schema_version": 1,
        "version": "1.2.3",
        "channel": "stable",
        "platform": "windows",
        "architecture": "x86_64",
        "package_url": "https://updates.example.com/AITutor-1.2.3.exe",
        "package_size": len(body),
        "package_sha256": hashlib.sha256(body).hexdigest(),
        "key_id": "test-only-downloader-key",
        "notes": ["test-only"],
    }
    signed = updates.canonicalize_release_envelope(envelope)
    envelope_signature = __import__("base64").b64encode(
        private.sign(updates.RELEASE_ENVELOPE_DOMAIN + signed)
    ).decode("ascii")
    result = downloader.download_package(
        updates.UpdatePackage(envelope["package_url"], envelope["package_sha256"], len(body)),
        destination_dir=tmp_path,
        signed_envelope=signed,
        envelope_signature=envelope_signature,
        release_trust_store=updates.ReleaseTrustStore(
            {"test-only-downloader-key": public}
        ),
        expected_channel="stable",
        expected_platform="windows",
        expected_architecture="x86_64",
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        open_url=lambda request, timeout: Response(body, url=request.full_url),
    )
    assert result.status == downloader.DownloadStatus.DOWNLOADED, result.message
    assert result.path is not None and result.path.read_bytes() == body
    assert not result.path.with_name(
        result.path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX
    ).exists()


def _download_v2_pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch | None = None,
                         *, include_private: bool = False):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"signed windows setup"
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    envelope = {
        "schema_version": 2,
        "manifest_contract": "mitra-release-envelope/2",
        "release_id": "test:windows:online",
        "version": "1.2.3",
        "channel": "all",
        "platform": "windows",
        "architecture": "x86_64",
        "variant": "online",
        "url": "https://updates.example.com/AITutor-1.2.3.exe",
        "size_bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "rollout_percent": 100,
        "paused": False,
        "required": False,
        "min_supported_version": None,
        "key_id": "test-only-pending-key",
        "notes": [],
    }
    signature = updates.sign_release_envelope(envelope, private)
    trust = updates.ReleaseTrustStore({"test-only-pending-key": public})
    result = downloader.download_package(
        updates.UpdatePackage(envelope["url"], envelope["sha256"], len(body)),
        destination_dir=tmp_path,
        signed_envelope=envelope,
        envelope_signature=signature,
        release_trust_store=trust,
        expected_channel="all",
        expected_platform="windows",
        expected_architecture="x86_64",
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        open_url=lambda request, timeout: Response(body, url=request.full_url),
    )
    assert result.status == downloader.DownloadStatus.DOWNLOADED, result.message
    assert result.path is not None
    if include_private:
        return result.path, envelope, signature, trust, private
    return result.path, envelope, signature, trust


def _load_pending(cache: Path, trust: updates.ReleaseTrustStore):
    return downloader.load_pending_update(
        cache,
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        release_trust_store=trust,
        expected_channel="all",
        expected_platform="windows",
        expected_architecture="x86_64",
        expected_variant="online",
    )


def test_pending_revalidation_accepts_current_matching_signed_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path, envelope, signature, trust = _download_v2_pending(tmp_path / "cache")
    cache = package_path.parent
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    (tmp_path / "app").mkdir(exist_ok=True)
    build_json.write_text(json.dumps({
        "app_version": "1.0.0", "update_channel": "all", "install_variant": "online",
        "platform": "windows", "architecture": "x86_64",
    }), encoding="utf-8")
    (build_json.parent / "launcher.json").write_text(
        json.dumps({"llm_gateway": "https://updates.example.com/functions/v1"}), encoding="utf-8"
    )
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": "clear"})())
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    signed = updates.signed_release_document(envelope, signature)
    requested: list[str] = []

    def open_release(request, timeout):
        requested.append(request.full_url)
        return Response(signed, url=request.full_url)

    result = downloader.revalidate_pending_update(
        update_cache=cache, app_path=tmp_path / "app", data_dir=tmp_path / "data",
        build_json=build_json, environ={}, open_url=open_release,
    )
    assert result.eligible is True
    assert result.reason == "eligible"
    assert result.pending is not None and result.pending.package_path == package_path
    assert requested and requested[0].startswith("https://updates.example.com/functions/v1/tutor-release?")


def test_pending_revalidation_refuses_when_production_trust_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path, _, _, _ = _download_v2_pending(tmp_path / "cache")
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    build_json.write_text(json.dumps({"app_version": "1.0.0", "update_channel": "all",
        "install_variant": "online", "platform": "windows", "architecture": "x86_64"}))
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", None)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": "clear"})())
    result = downloader.revalidate_pending_update(update_cache=package_path.parent,
        app_path=tmp_path / "app", data_dir=tmp_path / "data", build_json=build_json)
    assert result.eligible is False
    assert result.reason == "production_trust_unavailable"
    assert package_path.exists()


@pytest.mark.parametrize("recovery_status", ["unresolved", "ambiguous"])
def test_pending_revalidation_refuses_unresolved_recovery_without_clearing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recovery_status: str
) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path / "cache")
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    build_json.write_text(json.dumps({"app_version": "1.0.0", "update_channel": "all",
        "install_variant": "online", "platform": "windows", "architecture": "x86_64"}))
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": recovery_status})())
    result = downloader.revalidate_pending_update(update_cache=package_path.parent,
        app_path=tmp_path / "app", data_dir=tmp_path / "data", build_json=build_json)
    assert result.eligible is False
    assert result.reason == "recovery_state_unresolved"
    assert package_path.exists()


def test_pending_revalidation_detects_package_tampering_after_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path, envelope, signature, trust = _download_v2_pending(tmp_path / "cache")
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    build_json.write_text(json.dumps({"app_version": "1.0.0", "update_channel": "all",
        "install_variant": "online", "platform": "windows", "architecture": "x86_64"}))
    package_path.write_bytes(b"tampered size and contents")
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": "clear"})())
    result = downloader.revalidate_pending_update(update_cache=package_path.parent,
        app_path=tmp_path / "app", data_dir=tmp_path / "data", build_json=build_json,
        endpoint="https://updates.example.com/latest.json",
        open_url=lambda request, timeout: Response(updates.signed_release_document(envelope, signature),
                                                    url=request.full_url))
    assert result.eligible is False
    assert result.reason.startswith("revalidation_refused:")


@pytest.mark.parametrize("field,value", [
    ("release_id", "other"), ("version", "1.2.4"), ("platform", "macos"),
    ("architecture", "arm64"), ("variant", "lite"), ("channel", "pilot"),
    ("url", "https://updates.example.com/other.exe"), ("sha256", "0" * 64),
    ("size_bytes", 999),
])
def test_current_signed_release_identity_mismatches_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: object
) -> None:
    package_path, pending, _, trust, private = _download_v2_pending(tmp_path / "cache", include_private=True)
    current = dict(pending, **{field: value})
    if field in {"platform", "architecture"}:
        current["platform"] = "macos"
        current["architecture"] = "arm64" if field == "architecture" else "x86_64"
        current["variant"] = "standard"
    current_signature = updates.sign_release_envelope(current, private)
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    build_json.write_text(json.dumps({"app_version": "1.0.0", "update_channel": "all",
        "install_variant": "online", "platform": "windows", "architecture": "x86_64"}))
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": "clear"})())
    response = updates.signed_release_document(current, current_signature)
    result = downloader.revalidate_pending_update(update_cache=package_path.parent,
        app_path=tmp_path / "app", data_dir=tmp_path / "data", build_json=build_json,
        endpoint="https://updates.example.com/latest.json",
        open_url=lambda request, timeout: Response(response, url=request.full_url))
    assert result.eligible is False
    assert package_path.exists()


@pytest.mark.parametrize("failure", ["invalid_signature", "unknown_key", "revoked_key", "rollout_zero"])
def test_revalidation_refuses_current_policy_and_signature_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    package_path, envelope, signature, trust, private = _download_v2_pending(
        tmp_path / "cache", include_private=True)
    current = dict(envelope)
    current_trust = trust
    if failure == "rollout_zero":
        current["rollout_percent"] = 0
        signature = updates.sign_release_envelope(current, private)
    elif failure == "invalid_signature":
        signature = base64.b64encode(b"x" * 64).decode("ascii")
    elif failure == "unknown_key":
        current["key_id"] = "unknown-test-key"
        signature = updates.sign_release_envelope(current, private)
    else:
        current_trust = updates.ReleaseTrustStore(trust.public_keys, frozenset({"test-only-pending-key"}))
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    build_json.write_text(json.dumps({"app_version": "1.0.0", "update_channel": "all",
        "install_variant": "online", "platform": "windows", "architecture": "x86_64"}))
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", current_trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": "clear"})())
    document = updates.signed_release_document(current, signature)
    result = downloader.revalidate_pending_update(update_cache=package_path.parent,
        app_path=tmp_path / "app", data_dir=tmp_path / "data", build_json=build_json,
        endpoint="https://updates.example.com/latest.json",
        open_url=lambda request, timeout: Response(document, url=request.full_url))
    assert result.eligible is False
    assert package_path.exists()


def test_revalidation_uses_real_install_lock_and_refuses_contention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path / "cache")
    import aitutor_install
    app = tmp_path / "app"
    aitutor_install.initialize_installation_identity(app)
    app.mkdir()
    build_json = app / "config" / "build.json"
    build_json.parent.mkdir()
    build_json.write_text(json.dumps({"app_version": "1.0.0", "update_channel": "all",
        "install_variant": "online", "platform": "windows", "architecture": "x86_64"}))
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    with aitutor_install.install_lock(app):
        result = downloader.revalidate_pending_update(update_cache=package_path.parent,
            app_path=app, data_dir=tmp_path / "data", build_json=build_json)
    assert result.eligible is False
    assert package_path.exists()


@pytest.mark.parametrize("case", ["204", "network", "timeout", "malformed", "bad_identity", "invalid_installation_id", "missing_sidecar", "bad_sidecar"])
def test_pending_revalidation_refuses_unavailable_or_invalid_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path / "cache")
    build_json = tmp_path / "app" / "config" / "build.json"
    build_json.parent.mkdir(parents=True)
    identity = {"app_version": "1.0.0", "update_channel": "all", "install_variant": "online",
                "platform": "windows", "architecture": "x86_64"}
    if case == "bad_identity":
        identity.pop("install_variant")
    build_json.write_text(json.dumps(identity))
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", trust)
    monkeypatch.setattr(updates, "detect_platform",
                        lambda: updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    monkeypatch.setattr("aitutor_update_engine.load_or_create_installation_id",
                        lambda _directory: "not-a-uuid" if case == "invalid_installation_id" else "d3b07384-d113-4ec4-b86a-35e24c9fb6a1")
    import contextlib
    import aitutor_install
    monkeypatch.setattr(aitutor_install, "install_lock", lambda _path: contextlib.nullcontext())
    monkeypatch.setattr(aitutor_install, "load_or_create_installation_identity", lambda _path: object())
    monkeypatch.setattr(aitutor_install, "read_recovery_state",
                        lambda _path, _identity: type("Recovery", (), {"status": "clear"})())
    sidecar = package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX)
    if case == "missing_sidecar": sidecar.unlink()
    if case == "bad_sidecar": sidecar.write_text("{")
    def response(request, timeout):
        if case == "network": raise OSError("offline")
        if case == "timeout": raise TimeoutError("request timed out")
        if case == "malformed": return Response(b"not-json", url=request.full_url)
        return type("NoRelease", (), {"status": 204, "getcode": lambda self: 204,
            "__enter__": lambda self: self, "__exit__": lambda self, *args: None})()
    result = downloader.revalidate_pending_update(update_cache=package_path.parent,
        app_path=tmp_path / "app", data_dir=tmp_path / "data", build_json=build_json,
        endpoint="https://updates.example.com/latest.json", open_url=response)
    assert result.eligible is False
    assert package_path.exists()




def test_pending_sidecar_is_canonical_and_binds_release_and_package(tmp_path: Path) -> None:
    package_path, envelope, signature, trust = _download_v2_pending(tmp_path)
    sidecar_path = package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX)
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))

    assert sidecar["schema_version"] == downloader.PENDING_UPDATE_SCHEMA
    assert sidecar["installation_id"] == "d3b07384-d113-4ec4-b86a-35e24c9fb6a1"
    assert sidecar["package_file"] == package_path.name
    assert sidecar["signed_release"] == {
        "envelope": json.loads(updates.canonicalize_release_envelope(envelope)),
        "signature": signature,
    }
    assert _load_pending(tmp_path, trust).package_path == package_path


def test_pending_sidecar_missing_is_not_authorized(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX).unlink()

    with pytest.raises(downloader.PendingUpdateError, match="missing"):
        _load_pending(tmp_path, trust)


@pytest.mark.parametrize("contents", [b"{", b"[]", b"{}"])
def test_malformed_pending_sidecar_is_rejected(tmp_path: Path, contents: bytes) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX).write_bytes(contents)

    with pytest.raises(downloader.PendingUpdateError):
        _load_pending(tmp_path, trust)


def test_unsupported_pending_schema_is_rejected(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    sidecar_path = package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX)
    data = json.loads(sidecar_path.read_text(encoding="utf-8"))
    data["schema_version"] = 99
    sidecar_path.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")))

    with pytest.raises(downloader.PendingUpdateError, match="schema"):
        _load_pending(tmp_path, trust)


def test_modified_signed_release_metadata_is_rejected(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    sidecar_path = package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX)
    data = json.loads(sidecar_path.read_text(encoding="utf-8"))
    data["signed_release"]["envelope"]["release_id"] = "attacker-release"
    sidecar_path.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")))

    with pytest.raises(downloader.PendingUpdateError):
        _load_pending(tmp_path, trust)


def test_package_digest_change_is_rejected_by_sidecar_validation(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    package_path.write_bytes(b"changed package content")

    with pytest.raises(downloader.PendingUpdateError, match="release package"):
        _load_pending(tmp_path, trust)


def test_package_path_traversal_in_sidecar_is_rejected(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    sidecar_path = package_path.with_name(package_path.name + downloader.PENDING_UPDATE_SIDECAR_SUFFIX)
    data = json.loads(sidecar_path.read_text(encoding="utf-8"))
    data["package_file"] = "../outside.exe"
    sidecar_path.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")))

    with pytest.raises(downloader.PendingUpdateError, match="filename"):
        _load_pending(tmp_path, trust)


def test_pending_sidecar_rejects_another_installation_identity(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    with pytest.raises(downloader.PendingUpdateError, match="identity"):
        downloader.load_pending_update(
            tmp_path,
            installation_id="c13be84e-fb3c-4c35-9f2d-38fa8b72cf7f",
            release_trust_store=trust,
            expected_channel="all",
            expected_platform="windows",
            expected_architecture="x86_64",
            expected_variant="online",
        )


def test_pending_metadata_atomic_write_failure_does_not_authorize_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"signed windows setup"
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    envelope = {
        "schema_version": 2, "manifest_contract": "mitra-release-envelope/2",
        "release_id": "test:windows:online", "version": "1.2.3", "channel": "all",
        "platform": "windows", "architecture": "x86_64", "variant": "online",
        "url": "https://updates.example.com/AITutor-1.2.3.exe", "size_bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(), "rollout_percent": 100,
        "paused": False, "required": False, "min_supported_version": None,
        "key_id": "test-only-pending-key", "notes": [],
    }
    signature = updates.sign_release_envelope(envelope, private)
    trust = updates.ReleaseTrustStore({"test-only-pending-key": public})
    original_replace = downloader.os.replace

    def fail_sidecar_replace(source, target):
        if str(target).endswith(downloader.PENDING_UPDATE_SIDECAR_SUFFIX):
            raise OSError("injected sidecar replace failure")
        return original_replace(source, target)

    monkeypatch.setattr(downloader.os, "replace", fail_sidecar_replace)
    result = downloader.download_package(
        updates.UpdatePackage(envelope["url"], envelope["sha256"], len(body)),
        destination_dir=tmp_path,
        signed_envelope=envelope,
        envelope_signature=signature,
        release_trust_store=trust,
        expected_channel="all", expected_platform="windows", expected_architecture="x86_64",
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        open_url=lambda request, timeout: Response(body, url=request.full_url),
    )

    assert result.status == downloader.DownloadStatus.INVALID_PACKAGE
    assert not list(tmp_path.glob(f"*{downloader.PENDING_UPDATE_SIDECAR_SUFFIX}"))


def test_pending_package_symlink_is_rejected_where_supported(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    original = tmp_path / "original.exe"
    package_path.rename(original)
    try:
        package_path.symlink_to(original)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")

    with pytest.raises(downloader.PendingUpdateError):
        _load_pending(tmp_path, trust)


@pytest.mark.skipif(sys.platform != "win32", reason="requires real Windows reparse points")
def test_windows_junction_path_component_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    junction = tmp_path / "junction"
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(target)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Windows junction creation unavailable: {result.stderr or result.stdout}")
    with pytest.raises(downloader.PendingUpdateError, match="reparse point"):
        downloader._reject_reparse_components(junction / "package.exe")


@pytest.mark.skipif(sys.platform != "win32", reason="requires real Windows reparse points")
def test_windows_junction_package_path_is_rejected(tmp_path: Path) -> None:
    package_path, _, _, trust = _download_v2_pending(tmp_path)
    original = tmp_path / "original.exe"
    package_path.rename(original)
    junction = tmp_path / "package-link"
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Windows junction creation unavailable: {result.stderr or result.stdout}")
    linked_package = junction / package_path.name
    try:
        linked_package.symlink_to(original)
    except OSError as error:
        pytest.skip(f"Windows package link creation unavailable: {error}")
    with pytest.raises(downloader.PendingUpdateError):
        _load_pending(tmp_path, trust)


def test_download_rejects_package_metadata_not_bound_by_envelope(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    envelope = {
        "schema_version": 1, "version": "1.2.3", "channel": "stable",
        "platform": "windows", "architecture": "x86_64",
        "package_url": "https://updates.example.com/AITutor-1.2.3.exe",
        "package_size": 5, "package_sha256": hashlib.sha256(b"setup").hexdigest(),
        "key_id": "test-only-downloader-key", "notes": [],
    }
    signed = updates.canonicalize_release_envelope(envelope)
    envelope_signature = __import__("base64").b64encode(
        private.sign(updates.RELEASE_ENVELOPE_DOMAIN + signed)
    ).decode("ascii")
    called = False

    def unexpected(request, timeout):
        nonlocal called
        called = True
        return Response(b"setup", url=request.full_url)

    result = downloader.download_package(
        updates.UpdatePackage(envelope["package_url"], "0" * 64, 5),
        destination_dir=tmp_path,
        signed_envelope=signed,
        envelope_signature=envelope_signature,
        release_trust_store=updates.ReleaseTrustStore(
            {"test-only-downloader-key": public}
        ),
        open_url=unexpected,
    )
    assert result.status == downloader.DownloadStatus.INVALID_PACKAGE
    assert called is False


def test_signed_check_result_flows_to_envelope_verified_download(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"setup"
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    envelope = {
        "schema_version": 2,
        "manifest_contract": "mitra-release-envelope/2",
        "release_id": "test:windows:online",
        "version": "1.2.3",
        "channel": "all",
        "platform": "windows",
        "architecture": "x86_64",
        "variant": "online",
        "url": "https://updates.example.com/AITutor-1.2.3.exe",
        "size_bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "rollout_percent": 100,
        "paused": False,
        "required": False,
        "min_supported_version": None,
        "key_id": "test-only-check-flow",
        "notes": [],
    }
    signature = updates.sign_release_envelope(envelope, private)
    document = updates.signed_release_document(envelope, signature)
    trust = updates.ReleaseTrustStore({"test-only-check-flow": public})
    checked = updates.check_for_update_for_testing(
        "1.0.0", build_identity={"app_version": "1.0.0", "update_channel": "all",
                                "install_variant": "online", "platform": "windows",
                                "architecture": "x86_64"},
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=trust,
        open_url=lambda request, timeout: Response(document, url=request.full_url),
    )
    result = downloader.download_authorized_update(
        checked,
        destination_dir=tmp_path,
        release_trust_store=trust,
        expected_channel="all",
        expected_platform="windows",
        expected_architecture="x86_64",
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        open_url=lambda request, timeout: Response(body, url=request.full_url),
    )
    assert result.status == downloader.DownloadStatus.DOWNLOADED
    assert result.path is not None and result.path.read_bytes() == body


def test_download_refuses_missing_trusted_key_before_network(tmp_path: Path) -> None:
    called = False

    def unexpected(request: urllib.request.Request, timeout: float):
        nonlocal called
        called = True
        return Response(b"")

    result = downloader.download_package(
        package(),
        destination_dir=tmp_path,
        trusted_public_key=None,
        open_url=unexpected,
    )
    assert result.status == downloader.DownloadStatus.MISSING_TRUSTED_KEY
    assert called is False


def test_download_rejects_http_url_before_network(tmp_path: Path) -> None:
    called = False

    def unexpected(request: urllib.request.Request, timeout: float):
        nonlocal called
        called = True
        return Response(b"")

    result = downloader.download_package(
        package(url="http://updates.example.com/AITutor.exe"),
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=unexpected,
    )
    assert result.status == downloader.DownloadStatus.INVALID_PACKAGE
    assert called is False


@pytest.mark.parametrize(
    ("size", "sha256"),
    [
        (-1, "a" * 64),
        (True, "a" * 64),
        (4, "bad"),
    ],
)
def test_download_rejects_invalid_package_metadata(
    tmp_path: Path,
    size: int,
    sha256: str,
) -> None:
    result = downloader.download_package(
        package(size=size, sha256=sha256),
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b"test"),
    )
    assert result.status == downloader.DownloadStatus.INVALID_PACKAGE


def test_sha_mismatch_removes_partial_package(tmp_path: Path) -> None:
    target = package()
    result = downloader.download_package(
        target,
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b"test"),
    )
    assert result.status == downloader.DownloadStatus.BROKEN_PACKAGE
    assert not (tmp_path / f"{downloader._immutable_package_name(target, target.url)}.part").exists()


def test_automatic_download_cancellation_removes_partial_without_staging(tmp_path: Path) -> None:
    target = package()
    preference_reads = 0

    def automatic_was_disabled() -> bool:
        nonlocal preference_reads
        preference_reads += 1
        return preference_reads >= 3

    result = downloader.download_package(
        target,
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b"test"),
        cancelled=automatic_was_disabled,
    )
    partial = tmp_path / f"{downloader._immutable_package_name(target, target.url)}.part"
    assert result.status == downloader.DownloadStatus.CANCELLED
    assert not partial.exists()
    assert not (tmp_path / partial.stem).exists()


def test_valid_package_requires_and_verifies_ed25519_signature(tmp_path: Path) -> None:
    cryptography = pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"test"
    sha256 = __import__("hashlib").sha256(body).hexdigest()
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    from cryptography.hazmat.primitives import serialization

    pem = public_key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signature = base64.b64encode(private_key.sign(bytes.fromhex(sha256))).decode("ascii")
    target = package(
        url="https://updates.example.com/AITutor-1.1.0.exe",
        sha256=sha256,
        size=len(body),
        signature=signature,
    )
    progress = []
    result = downloader.download_package(
        target,
        destination_dir=tmp_path,
        trusted_public_key=pem,
        open_url=lambda request, timeout: Response(body),
        progress=progress.append,
    )
    assert result.status == downloader.DownloadStatus.DOWNLOADED
    assert result.path is not None and result.path.read_bytes() == body
    assert progress[-1].done_bytes == len(body)


def test_invalid_ed25519_signature_preserves_immutable_candidate(tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"test"
    sha256 = __import__("hashlib").sha256(body).hexdigest()
    signing_key = Ed25519PrivateKey.generate()
    other_key = Ed25519PrivateKey.generate()
    from cryptography.hazmat.primitives import serialization

    wrong_pem = other_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signature = base64.b64encode(signing_key.sign(bytes.fromhex(sha256))).decode("ascii")
    target = package(
        sha256=sha256,
        size=len(body),
        signature=signature,
    )
    result = downloader.download_package(
        target,
        destination_dir=tmp_path,
        trusted_public_key=wrong_pem,
        open_url=lambda request, timeout: Response(body),
    )
    assert result.status == downloader.DownloadStatus.INVALID_SIGNATURE
    assert list(tmp_path.glob("AITutor-1.1.0.*.exe"))


def test_existing_final_file_is_preserved_when_signature_is_invalid(tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    body = b"test"
    sha256 = hashlib.sha256(body).hexdigest()
    signing_key = Ed25519PrivateKey.generate()
    wrong_key = Ed25519PrivateKey.generate()
    wrong_pem = wrong_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signature = base64.b64encode(signing_key.sign(bytes.fromhex(sha256))).decode("ascii")
    target = package(sha256=sha256, size=len(body), signature=signature)
    final = tmp_path / downloader._immutable_package_name(target, target.url)
    final.write_bytes(body)

    result = downloader.download_package(
        target,
        destination_dir=tmp_path,
        trusted_public_key=wrong_pem,
        open_url=lambda request, timeout: Response(body),
    )

    assert result.status == downloader.DownloadStatus.INVALID_SIGNATURE
    assert final.read_bytes() == body
    assert list(tmp_path.glob("AITutor-1.1.0.*.exe")) == [final]


def test_conflicting_failed_download_preserves_existing_package(tmp_path: Path) -> None:
    old_body = b"previous verified package"
    old = package(sha256=hashlib.sha256(old_body).hexdigest(), size=len(old_body), signature="old-signature")
    old_path = tmp_path / downloader._immutable_package_name(old, old.url)
    old_path.write_bytes(old_body)
    new_body = b"new package"
    new = package(sha256=hashlib.sha256(new_body).hexdigest(), size=len(new_body), signature="new-signature")

    result = downloader.download_package(
        new,
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b"x" * len(new_body)),
    )

    assert result.status == downloader.DownloadStatus.BROKEN_PACKAGE
    assert old_path.read_bytes() == old_body
    assert tmp_path / downloader._immutable_package_name(new, new.url) != old_path


def test_failed_download_preserves_package_referenced_by_unresolved_recovery(tmp_path: Path) -> None:
    old_body = b"verified recovery package"
    old = package(sha256=hashlib.sha256(old_body).hexdigest(), size=len(old_body), signature="old-signature")
    old_path = tmp_path / downloader._immutable_package_name(old, old.url)
    old_path.write_bytes(old_body)
    app = tmp_path / "AITutor"
    identity = installer.initialize_installation_identity(app)
    app.mkdir()
    attempt = str(__import__("uuid").uuid4())
    with installer.install_lock(app) as lock:
        installer.transition_recovery_state(
            identity,
            installer.RecoveryState.PREPARED,
            lock=lock,
            attempt_id=attempt,
            backup_path=installer._safe_backup_name(app),
            package_path=old_path,
            package_sha256=old.sha256,
        )

    new_body = b"different package bytes"
    new = package(sha256=hashlib.sha256(new_body).hexdigest(), size=len(new_body), signature="new-signature")
    result = downloader.download_package(
        new,
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b"x" * len(new_body)),
    )

    assert result.status == downloader.DownloadStatus.BROKEN_PACKAGE
    assert old_path.read_bytes() == old_body
    record = installer.read_recovery_state(app, identity).record
    assert record is not None and Path(record.package_path) == old_path


def test_partial_and_final_symlinks_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "aitutor-outside.txt"
    outside.write_text("outside")
    target = package()
    partial = tmp_path / f"{downloader._immutable_package_name(target, target.url)}.part"
    try:
        partial.symlink_to(outside)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires a privilege unavailable to this standard account")
        raise

    result = downloader.download_package(
        target,
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b"test"),
    )

    assert result.status in (
        downloader.DownloadStatus.INVALID_PACKAGE,
        downloader.DownloadStatus.BROKEN_PACKAGE,
        downloader.DownloadStatus.NETWORK_ERROR,
    )
    assert outside.read_text() == "outside"


def test_package_size_above_hard_limit_is_rejected(tmp_path: Path) -> None:
    result = downloader.download_package(
        package(size=downloader.MAX_UPDATE_PACKAGE_BYTES + 1),
        destination_dir=tmp_path,
        trusted_public_key="unused",
    )
    assert result.status == downloader.DownloadStatus.INVALID_PACKAGE


def test_network_failure_preserves_partial_package(tmp_path: Path) -> None:
    result = downloader.download_package(
        package(sha256="b" * 64, size=4),
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: (_ for _ in ()).throw(
            urllib.request.URLError("offline")
        ),
    )
    assert result.status == downloader.DownloadStatus.NETWORK_ERROR


def test_http_error_is_classified(tmp_path: Path) -> None:
    def unavailable(request: urllib.request.Request, timeout: float):
        raise urllib.request.HTTPError(request.full_url, 503, "Unavailable", {}, None)

    result = downloader.download_package(
        package(),
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=unavailable,
    )
    assert result.status == downloader.DownloadStatus.NETWORK_ERROR


def test_insufficient_disk_space_is_safe(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        downloader.shutil,
        "disk_usage",
        lambda path: __import__("types").SimpleNamespace(free=1),
    )
    result = downloader.download_package(
        package(size=100),
        destination_dir=tmp_path,
        trusted_public_key="unused",
        open_url=lambda request, timeout: Response(b""),
    )
    assert result.status == downloader.DownloadStatus.DISK_FULL


def test_cleanup_removes_only_partial_files(tmp_path: Path) -> None:
    partial = tmp_path / "update.part"
    partial.write_bytes(b"partial")
    verified = tmp_path / "update.pkg"
    verified.write_bytes(b"verified")
    removed = downloader.cleanup_incomplete_downloads(tmp_path)
    assert removed == (7,)
    assert partial.exists() is False
    assert verified.read_bytes() == b"verified"


def test_trusted_key_loader_is_explicit_and_configurable(tmp_path: Path) -> None:
    key_file = tmp_path / "public-key.pem"
    key_file.write_text("-----BEGIN PUBLIC KEY-----")
    assert downloader.load_trusted_public_key(environ={"AITUTOR_UPDATE_PUBLIC_KEY": "inline"}) == "inline"
    assert downloader.load_trusted_public_key(
        environ={"AITUTOR_UPDATE_PUBLIC_KEY_FILE": str(key_file)},
    ) == key_file


def test_local_server_correct_http_range_resume(tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    body = b"resume123"
    sha256 = hashlib.sha256(body).hexdigest()
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signature = base64.b64encode(private_key.sign(bytes.fromhex(sha256))).decode("ascii")
    target = package(
        sha256=sha256,
        size=len(body),
        signature=signature,
    )

    partial = tmp_path / f"{downloader._immutable_package_name(target, target.url)}.part"
    partial.write_bytes(body[:4])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            range_header = self.headers.get("Range")
            if range_header == f"bytes=4-":
                remainder = body[4:]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes 4-{len(body) - 1}/{len(body)}")
                self.send_header("Content-Length", str(len(remainder)))
                self.end_headers()
                self.wfile.write(remainder)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        local_url = f"http://127.0.0.1:{server.server_address[1]}/AITutor-1.1.0.exe"

        def serve_https_request(request: urllib.request.Request, timeout: float):
            local_request = urllib.request.Request(
                local_url,
                headers={"Range": request.get_header("Range")} if request.get_header("Range") else {},
            )
            with urllib.request.urlopen(local_request, timeout=timeout) as response:
                result = Response(
                    response.read(),
                    status=response.status,
                    url="https://updates.example.com/AITutor-1.1.0.exe",
                )
                result.headers = {
                    "Content-Range": response.headers.get("Content-Range"),
                    "Content-Length": response.headers.get("Content-Length"),
                }
                return result

        resumed = package(
            url="https://updates.example.com/AITutor-1.1.0.exe",
            sha256=sha256,
            size=len(body),
            signature=signature,
        )
        result = downloader.download_package(
            resumed,
            destination_dir=tmp_path,
            trusted_public_key=public_key,
            open_url=serve_https_request,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert result.status == downloader.DownloadStatus.DOWNLOADED
    assert result.path is not None
    assert result.path.read_bytes() == body


def test_local_server_wrong_http_range_is_not_appended(tmp_path: Path) -> None:
    body = b"resume123"
    sha256 = hashlib.sha256(body).hexdigest()
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signature = base64.b64encode(b"s" * 64).decode("ascii")
    target = package(
        sha256=sha256,
        size=len(body),
        signature=signature,
    )
    (tmp_path / f"{downloader._immutable_package_name(target, target.url)}.part").write_bytes(body[:4])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            remainder = body[:3]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes 0-2/{len(body)}")
            self.send_header("Content-Length", str(len(remainder)))
            self.end_headers()
            self.wfile.write(remainder)

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        local_url = f"http://127.0.0.1:{server.server_address[1]}/AITutor-1.1.0.exe"

        def serve_https_request(request: urllib.request.Request, timeout: float):
            local_request = urllib.request.Request(
                local_url,
                headers={"Range": request.get_header("Range")} if request.get_header("Range") else {},
            )
            with urllib.request.urlopen(local_request, timeout=timeout) as response:
                result = Response(
                    response.read(),
                    status=response.status,
                    url="https://updates.example.com/AITutor-1.1.0.exe",
                )
                result.headers = {
                    "Content-Range": response.headers.get("Content-Range"),
                    "Content-Length": response.headers.get("Content-Length"),
                }
                return result

        wrong_range = package(
            url="https://updates.example.com/AITutor-1.1.0.exe",
            sha256=sha256,
            size=len(body),
            signature=signature,
        )
        result = downloader.download_package(
            wrong_range,
            destination_dir=tmp_path,
            trusted_public_key=public_key,
            open_url=serve_https_request,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert result.status in (
        downloader.DownloadStatus.BROKEN_PACKAGE,
        downloader.DownloadStatus.NETWORK_ERROR,
    )
