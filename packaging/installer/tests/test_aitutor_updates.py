"""Tests for the AI Tutor update foundation."""

from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
import base64
import hashlib
import io
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_updates as updates


def _ed25519_pair():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return private, public


def _release_envelope(**changes):
    value = {
        "schema_version": 2,
        "manifest_contract": "mitra-release-envelope/2",
        "release_id": "mitra-2026-12.3-windows-online",
        "version": "1.2.3",
        "channel": "all",
        "platform": "windows",
        "architecture": "x86_64",
        "variant": "online",
        "url": "https://updates.example.com/aitutor-1.2.3.exe",
        "size_bytes": 5,
        "sha256": hashlib.sha256(b"setup").hexdigest(),
        "rollout_percent": 100,
        "paused": False,
        "required": False,
        "min_supported_version": "1.0.0",
        "key_id": "release-2026-a",
        "notes": ["Improve startup reliability."],
    }
    value.update(changes)
    return value


class _HttpResponse(io.BytesIO):
    status = 200

    def __init__(self, body: bytes):
        super().__init__(body)

    def getcode(self):
        return self.status

    def geturl(self):
        return "https://updates.example.com/latest.json"


def _signed_document(envelope, private):
    signature = updates.sign_release_envelope(envelope, private)
    return updates.signed_release_document(envelope, signature)


def _build_identity(platform="windows", architecture="x86_64", variant="online", channel="all", version="1.0.0"):
    return {"app_version": version, "update_channel": channel, "install_variant": variant,
            "platform": platform, "architecture": architecture}


@pytest.mark.parametrize("platform,architecture,variant", [
    ("windows", "x86_64", "online"), ("windows", "x86_64", "lite"),
    ("macos", "x86_64", "standard"), ("macos", "arm64", "standard"),
])
def test_build_identity_accepts_supported_targets(platform, architecture, variant):
    identity = updates.validate_build_identity(
        _build_identity(platform, architecture, variant),
        expected_platform=platform, expected_architecture=architecture,
    )
    assert (identity.platform, identity.architecture, identity.install_variant) == (platform, architecture, variant)


@pytest.mark.parametrize("field,value", [
    ("app_version", "bad"), ("update_channel", "stable"), ("install_variant", "unknown"),
    ("platform", "linux"), ("architecture", "x86"),
    ("architecture", "arm64"),
])
def test_build_identity_rejects_invalid_values(field, value):
    identity = _build_identity()
    identity[field] = value
    with pytest.raises(updates.ManifestError):
        updates.validate_build_identity(identity, expected_platform="windows", expected_architecture="x86_64")


@pytest.mark.parametrize("field", ["app_version", "update_channel", "install_variant", "platform", "architecture"])
def test_build_identity_rejects_missing_fields(field):
    identity = _build_identity()
    del identity[field]
    with pytest.raises(updates.ManifestError):
        updates.validate_build_identity(identity, expected_platform="windows", expected_architecture="x86_64")


def test_missing_identity_refuses_before_network_and_version_fallback_is_unchanged():
    called = False
    def unexpected(*args):
        nonlocal called
        called = True
        raise AssertionError("identity refusal must precede network authorization")
    result = updates.check_for_update("1.0.0", build_identity=None, open_url=unexpected)
    assert result.status == updates.CheckStatus.POLICY_MISMATCH
    assert called is False
    assert updates.resolve_app_version(pyproject=updates.PYPROJECT) == updates.read_app_version(updates.PYPROJECT)


@pytest.mark.parametrize("kwargs", [
    {"current_version": "2.0.0"}, {"channel": "pilot"}, {"variant": "lite"},
])
def test_duplicate_update_arguments_conflict_with_identity(kwargs):
    args = {"current_version": "1.0.0", "channel": "all", "variant": "online"}
    args.update(kwargs)
    result = updates.check_for_update(**args, build_identity=_build_identity(),
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"))
    assert result.status == updates.CheckStatus.POLICY_MISMATCH


def manifest(**changes):
    value = {
        "schema": 1,
        "version": "1.1.0",
        "published_at": "2026-12-21T11:00:00Z",
        "minimum_supported_version": "1.0.0",
        "notes": ["Improve tutor startup."],
        "packages": {
            "windows-x86_64": {
                "url": "https://updates.example.com/AITutor-1.1.0.exe",
                "sha256": "a" * 64,
                "size": 123,
                "signature": "package-signature",
            },
            "macos-arm64": {
                "url": "https://updates.example.com/AITutor-1.1.0-macos.pkg",
                "sha256": "b" * 64,
                "size": 456,
            },
        },
    }
    value.update(changes)
    return value


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("1.0.0", "1.0.0", 0),
        ("1.0.1", "1.0.0", 1),
        ("1.10.0", "1.9.9", 1),
        ("2.0.0", "10.0.0", -1),
        ("1.0.0-alpha", "1.0.0", -1),
        ("1.0.0-alpha.1", "1.0.0-alpha", 1),
        ("1.0.0-alpha.10", "1.0.0-alpha.2", 1),
        ("1.0.0-beta", "1.0.0-alpha", 1),
        ("1.0.0+build.2", "1.0.0+build.1", 0),
    ],
)
def test_semver_precedence(left: str, right: str, expected: int) -> None:
    assert updates.compare_semver(left, right) == expected


@pytest.mark.parametrize("value", ["", "1", "1.0", "01.0.0", "1.0.0-", "1.0.0-alpha.01"])
def test_semver_rejects_invalid_versions(value: str) -> None:
    with pytest.raises(updates.ManifestError):
        updates.parse_semver(value)


def test_app_version_comes_from_backend_pyproject(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "example"\nversion = "1.2.3"\n')
    assert updates.read_app_version(pyproject) == "1.2.3"


def test_default_app_version_path_resolves_to_repository() -> None:
    assert updates.PYPROJECT.exists()
    assert updates.PYPROJECT.parent.name == "backend"
    assert updates.read_app_version() == "1.0.0"


def test_app_version_rejects_missing_or_invalid_project_version(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "example"\n')
    with pytest.raises(updates.ManifestError):
        updates.read_app_version(pyproject)

    pyproject.write_text('[project]\nversion = "not-a-version"\n')
    with pytest.raises(updates.ManifestError):
        updates.read_app_version(pyproject)


def test_build_app_version_comes_from_generated_build_metadata(tmp_path: Path) -> None:
    build_json = tmp_path / "build.json"
    build_json.write_text(json.dumps({"app_version": "1.2.3", "commit": "abc123"}))
    assert updates.read_build_app_version(build_json) == "1.2.3"


def test_build_app_version_rejects_invalid_metadata(tmp_path: Path) -> None:
    build_json = tmp_path / "build.json"
    build_json.write_text(json.dumps({"app_version": "invalid"}))
    with pytest.raises(updates.ManifestError):
        updates.read_build_app_version(build_json)


def test_app_version_resolver_prefers_build_metadata(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nversion = "1.2.3"\n')
    build_json = tmp_path / "build.json"
    build_json.write_text(json.dumps({"app_version": "1.4.0"}))
    assert updates.resolve_app_version(pyproject, build_json) == "1.4.0"


def test_app_version_resolver_falls_back_to_pyproject(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nversion = "1.2.3"\n')
    assert updates.resolve_app_version(pyproject, tmp_path / "missing.json") == "1.2.3"


def test_manifest_parsing_returns_typed_platform_packages() -> None:
    parsed = updates.parse_manifest(manifest())
    assert (parsed.schema, parsed.version) == (1, "1.1.0")
    assert parsed.notes == ("Improve tutor startup.",)
    assert parsed.packages["windows-x86_64"].sha256 == "a" * 64


@pytest.mark.parametrize(
    "changes",
    [
        {"schema": 2},
        {"version": "new"},
        {"published_at": "not-a-date"},
        {"minimum_supported_version": "bad"},
        {"notes": "not-an-array"},
        {"packages": {}},
        {"packages": {"windows-x86_64": {"url": "http://bad.example/package", "sha256": "a" * 64, "size": 1}}},
        {"packages": {"windows-x86_64": {"url": "https://good.example/package", "sha256": "bad", "size": 1}}},
        {"packages": {"windows-x86_64": {"url": "https://good.example/package", "sha256": "a" * 64, "size": -1}}},
    ],
)
def test_manifest_validation_rejects_invalid_contract(changes) -> None:
    with pytest.raises(updates.ManifestError):
        updates.parse_manifest(manifest(**changes))


@pytest.mark.parametrize(
    "payload",
    [
        b"\xff",
        b"[]",
        b'{"schema":1,"schema":1}',
        b'{"schema":NaN}',
        b'{"schema":1,"published_at":"2026-12-21 11:00:00Z"}',
    ],
)
def test_manifest_rejects_malformed_encoded_or_duplicate_json(payload: bytes) -> None:
    with pytest.raises(updates.ManifestError):
        updates.parse_manifest(payload)


@pytest.mark.parametrize(
    "url",
    [
        "https://user:password@example.com/package",
        "https://example.com/package#fragment",
        "https://bad host.example/package",
        "https://example.com/\npackage",
    ],
)
def test_manifest_rejects_malformed_https_package_urls(url: str) -> None:
    value = manifest()
    value["packages"]["windows-x86_64"]["url"] = url
    with pytest.raises(updates.ManifestError):
        updates.parse_manifest(value)


@pytest.mark.parametrize(
    ("system", "machine", "key"),
    [
        ("Windows", "AMD64", "windows-x86_64"),
        ("Windows", "x86_64", "windows-x86_64"),
        ("Darwin", "arm64", "macos-arm64"),
        ("Darwin", "aarch64", "macos-arm64"),
        ("Darwin", "x86_64", "macos-x86_64"),
        ("Linux", "x86_64", "unsupported"),
        ("Windows", "arm64", "unsupported"),
    ],
)
def test_platform_selection(system: str, machine: str, key: str) -> None:
    assert updates.detect_platform(system, machine).key == key


class Response(io.BytesIO):
    status = 200

    def getcode(self) -> int:
        return self.status


def fake_response(payload: dict | bytes, expected_timeout: float | None = None) -> callable:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

    def open_url(request: urllib.request.Request, timeout: float):
        assert request.headers["User-agent"] == updates.USER_AGENT
        assert request.headers["Accept"] == "application/json"
        if expected_timeout is not None:
            assert timeout == expected_timeout
        return Response(body)

    return open_url


def test_update_check_reports_available_package() -> None:
    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        timeout=3,
        open_url=fake_response(manifest(), expected_timeout=3),
    )
    assert result.status == updates.CheckStatus.UPDATE_AVAILABLE
    assert result.package is not None
    assert result.package.url.startswith("https://")


def test_update_check_reports_up_to_date() -> None:
    result = updates.check_legacy_manifest_for_update(
        "1.1.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("macos-arm64", "darwin", "arm64"),
        open_url=fake_response(manifest()),
    )
    assert result.status == updates.CheckStatus.UP_TO_DATE


def test_update_check_missing_endpoint_is_safe(monkeypatch) -> None:
    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        environ={},
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
    )
    assert result.status == updates.CheckStatus.ENDPOINT_MISSING


def test_update_check_rejects_http_endpoint() -> None:
    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="http://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
    )
    assert result.status == updates.CheckStatus.ENDPOINT_UNAVAILABLE


def test_update_check_rejects_https_to_http_manifest_redirect() -> None:
    class RedirectResponse(Response):
        def geturl(self) -> str:
            return "http://updates.example.com/latest.json"

    def redirected(request: urllib.request.Request, timeout: float):
        return RedirectResponse(json.dumps(manifest()).encode("utf-8"))

    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        open_url=redirected,
    )
    assert result.status == updates.CheckStatus.ENDPOINT_UNAVAILABLE


@pytest.mark.parametrize("timeout", [0, -1, True, float("inf"), float("nan")])
def test_update_check_rejects_invalid_timeout(timeout: float) -> None:
    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        timeout=timeout,
    )
    assert result.status == updates.CheckStatus.NETWORK_ERROR


def test_update_check_handles_invalid_json() -> None:
    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        open_url=fake_response(b"{broken"),
    )
    assert result.status == updates.CheckStatus.INVALID_MANIFEST


def test_update_check_handles_missing_platform_package() -> None:
    value = manifest()
    value["packages"].pop("windows-x86_64")
    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        open_url=fake_response(value),
    )
    assert result.status == updates.CheckStatus.UNSUPPORTED_PLATFORM


def test_update_check_handles_current_version_below_minimum() -> None:
    result = updates.check_legacy_manifest_for_update(
        "0.9.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        open_url=fake_response(manifest()),
    )
    assert result.status == updates.CheckStatus.UNSUPPORTED_VERSION


def test_update_check_handles_invalid_current_version() -> None:
    result = updates.check_legacy_manifest_for_update(
        "not-a-version",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
    )
    assert result.status == updates.CheckStatus.UNSUPPORTED_VERSION


def test_update_check_handles_unavailable_endpoint() -> None:
    def unavailable(request: urllib.request.Request, timeout: float):
        raise urllib.error.URLError("offline")

    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        open_url=unavailable,
    )
    assert result.status == updates.CheckStatus.NETWORK_ERROR


def test_update_check_handles_http_error() -> None:
    def unavailable(request: urllib.request.Request, timeout: float):
        raise urllib.error.HTTPError(request.full_url, 503, "Unavailable", {}, None)

    result = updates.check_legacy_manifest_for_update(
        "1.0.0",
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        open_url=unavailable,
    )
    assert result.status == updates.CheckStatus.ENDPOINT_UNAVAILABLE


def test_release_envelope_signature_authenticates_every_metadata_field() -> None:
    private, public = _ed25519_pair()
    envelope = _release_envelope()
    signature = updates.sign_release_envelope(envelope, private)
    trusted = updates.ReleaseTrustStore({"release-2026-a": public})
    verified = updates.verify_release_envelope(
        updates.canonicalize_release_envelope(envelope), signature, trusted,
        expected_channel="all", expected_platform="windows", expected_architecture="x86_64",
    )
    assert verified.version == "1.2.3"
    for field, value in (
        ("version", "1.2.4"),
        ("platform", "macos"),
        ("architecture", "arm64"),
        ("url", "https://updates.example.com/other.exe"),
        ("sha256", "0" * 64),
        ("size_bytes", 6),
        ("rollout_percent", 20),
        ("paused", True),
        ("required", True),
        ("min_supported_version", "1.1.0"),
        ("variant", "lite"),
        ("channel", "pilot"),
        ("notes", ["Changed release notes."]),
    ):
        changed = dict(envelope, **{field: value})
        if field == "platform":
            changed["architecture"] = "x86_64"
            changed["variant"] = "standard"
        elif field == "architecture":
            changed["platform"] = "macos"
            changed["variant"] = "standard"
        with pytest.raises(updates.ManifestError, match="signature is invalid"):
            updates.verify_release_envelope(
                updates.canonicalize_release_envelope(changed), signature, trusted
            )


def test_release_envelope_rejects_bad_signature_unknown_and_revoked_keys() -> None:
    private, public = _ed25519_pair()
    envelope = _release_envelope()
    signature = updates.sign_release_envelope(envelope, private)
    with pytest.raises(updates.ManifestError, match="signature is invalid"):
        updates.verify_release_envelope(
            updates.canonicalize_release_envelope(envelope), base64.b64encode(b"x" * 64).decode(),
            updates.ReleaseTrustStore({"release-2026-a": public}),
        )
    with pytest.raises(updates.ManifestError, match="unknown release signing key"):
        updates.verify_release_envelope(
            updates.canonicalize_release_envelope(envelope), signature,
            updates.ReleaseTrustStore({}),
        )
    with pytest.raises(updates.ManifestError, match="revoked"):
        updates.verify_release_envelope(
            updates.canonicalize_release_envelope(envelope), signature,
            updates.ReleaseTrustStore({"release-2026-a": public}, frozenset({"release-2026-a"})),
        )


def test_release_envelope_rejects_unsupported_schema_and_noncanonical_json() -> None:
    value = _release_envelope(schema_version=3)
    with pytest.raises(updates.ManifestError, match="unsupported"):
        updates.parse_release_envelope(value)
    canonical = updates.canonicalize_release_envelope(_release_envelope())
    with pytest.raises(updates.ManifestError, match="canonical"):
        updates.parse_release_envelope(b" " + canonical)
    duplicate = canonical[:-1] + b',"version":"9.9.9"}'
    with pytest.raises(updates.ManifestError, match="unambiguous"):
        updates.parse_release_envelope(duplicate)


def test_release_package_digest_and_size_match_signed_envelope(tmp_path: Path) -> None:
    payload = tmp_path / "release.exe"
    payload.write_bytes(b"setup")
    envelope = updates.parse_release_envelope(_release_envelope())
    updates.verify_release_package(payload, envelope)
    payload.write_bytes(b"setup is longer")
    with pytest.raises(updates.ManifestError, match="size"):
        updates.verify_release_package(payload, envelope)
    payload.write_bytes(b"wrong")
    wrong_digest = updates.parse_release_envelope(
        dict(_release_envelope(), sha256=hashlib.sha256(b"other").hexdigest())
    )
    with pytest.raises(updates.ManifestError, match="SHA-256"):
        updates.verify_release_package(payload, wrong_digest)


def test_offline_root_authenticates_rotation_and_revocation() -> None:
    root_private, root_public = _ed25519_pair()
    old_private, old_public = _ed25519_pair()
    new_private, new_public = _ed25519_pair()
    old_store = updates.ReleaseTrustStore({"release-old": old_public}, sequence=4)
    update = {
        "schema_version": 1,
        "sequence": 5,
        "keys": {
            "release-old": base64.b64encode(old_public).decode("ascii"),
            "release-new": base64.b64encode(new_public).decode("ascii"),
        },
        "revoked_key_ids": [],
    }
    raw = updates._canonical_json_bytes(update)
    root_sig = base64.b64encode(
        root_private.sign(updates.TRUST_STORE_DOMAIN + raw)
    ).decode("ascii")
    rotated = updates.verify_trust_store_update(
        raw, root_sig, root_public_key=root_public, current=old_store
    )
    old_envelope = _release_envelope(key_id="release-old")
    old_signature = updates.sign_release_envelope(old_envelope, old_private)
    new_envelope = _release_envelope(key_id="release-new")
    new_signature = updates.sign_release_envelope(new_envelope, new_private)
    assert updates.verify_release_envelope(
        updates.canonicalize_release_envelope(old_envelope), old_signature, rotated
    ).key_id == "release-old"
    assert updates.verify_release_envelope(
        updates.canonicalize_release_envelope(new_envelope), new_signature, rotated
    ).key_id == "release-new"

    revoke_update = dict(
        update,
        sequence=6,
        keys={"release-new": base64.b64encode(new_public).decode("ascii")},
        revoked_key_ids=["release-old"],
    )
    revoke_raw = updates._canonical_json_bytes(revoke_update)
    revoke_sig = base64.b64encode(
        root_private.sign(updates.TRUST_STORE_DOMAIN + revoke_raw)
    ).decode("ascii")
    revoked = updates.verify_trust_store_update(
        revoke_raw, revoke_sig, root_public_key=root_public, current=rotated
    )
    with pytest.raises(updates.ManifestError, match="revoked"):
        updates.verify_release_envelope(
            updates.canonicalize_release_envelope(old_envelope), old_signature, revoked
        )
    with pytest.raises(updates.ManifestError, match="stale or has a gap"):
        updates.verify_trust_store_update(
            revoke_raw, revoke_sig, root_public_key=root_public, current=revoked
        )


def test_automatic_checker_authorizes_only_a_valid_signed_release() -> None:
    private, public = _ed25519_pair()
    body = _signed_document(_release_envelope(), private)
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(),
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        open_url=lambda request, timeout: _HttpResponse(body),
    )
    assert result.status == updates.CheckStatus.UPDATE_AVAILABLE
    assert result.envelope is not None and result.envelope.version == "1.2.3"
    assert result.envelope_signature is not None
    assert result.package is not None
    assert result.package.sha256 == _release_envelope()["sha256"]


def test_release_request_uses_canonical_update_id_and_preserved_enrollment_id() -> None:
    private, public = _ed25519_pair()
    body = _signed_document(_release_envelope(), private)
    requested: list[str] = []

    def capture(request, timeout):
        requested.append(request.full_url)
        return _HttpResponse(body)

    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(),
        endpoint=("https://updates.example.com/tutor-release?platform=macos&channel=pilot"
                  "&installation_id=caller-value&keep=1"),
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        device_installation_id="legacy-enrollment-0001",
        trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        open_url=capture,
    )
    assert result.status == updates.CheckStatus.UPDATE_AVAILABLE
    query = parse_qs(urlsplit(requested[0]).query)
    assert query == {
        "platform": ["windows"],
        "architecture": ["x86_64"],
        "variant": ["online"],
        "channel": ["all"],
        "installation_id": ["d3b07384-d113-4ec4-b86a-35e24c9fb6a1"],
        "device_install_id": ["legacy-enrollment-0001"],
        "keep": ["1"],
    }


def test_automatic_checker_rejects_unsigned_legacy_manifest() -> None:
    private, public = _ed25519_pair()
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(),
        endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        open_url=lambda request, timeout: _HttpResponse(json.dumps(manifest()).encode()),
    )
    assert result.status == updates.CheckStatus.INVALID_MANIFEST
    assert result.package is None


def test_automatic_checker_without_pinned_production_trust_fails_before_network(monkeypatch) -> None:
    monkeypatch.setattr(updates, "PRODUCTION_RELEASE_TRUST_STORE", None)
    called = False

    def unexpected(request, timeout):
        nonlocal called
        called = True
        raise AssertionError("untrusted feed must not be contacted")

    result = updates.check_for_update(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"), open_url=unexpected
    )
    assert result.status == updates.CheckStatus.TRUST_NOT_CONFIGURED
    assert called is False


def test_production_checker_rejects_caller_supplied_test_trust() -> None:
    _, public = _ed25519_pair()
    result = updates.check_for_update(
        "1.0.0", build_identity=_build_identity(),
        trust_store=updates.ReleaseTrustStore({"test-only": public}),
    )
    assert result.status == updates.CheckStatus.TRUST_NOT_CONFIGURED


def test_automatic_checker_honors_signed_pause_and_rollout_policy() -> None:
    private, public = _ed25519_pair()
    trusted = updates.ReleaseTrustStore({"release-2026-a": public})
    target = updates.PlatformTarget("windows-x86_64", "windows", "x86_64")
    paused = _signed_document(_release_envelope(paused=True), private)
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json", platform_target=target,
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1", trust_store=trusted,
        open_url=lambda request, timeout: _HttpResponse(paused),
    )
    assert result.status == updates.CheckStatus.PAUSED
    no_rollout = _signed_document(_release_envelope(rollout_percent=0), private)
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json", platform_target=target,
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1", trust_store=trusted,
        open_url=lambda request, timeout: _HttpResponse(no_rollout),
    )
    assert result.status == updates.CheckStatus.OUTSIDE_ROLLOUT


def test_automatic_checker_accepts_no_update_204_response() -> None:
    private, public = _ed25519_pair()

    class NoRelease:
        status = 204

        def getcode(self):
            return 204

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        open_url=lambda request, timeout: NoRelease(),
    )
    assert result.status == updates.CheckStatus.UP_TO_DATE


@pytest.mark.parametrize("failure", ["invalid_signature", "unknown_key", "revoked_key", "altered_metadata"])
def test_automatic_checker_rejects_untrusted_envelopes(failure: str) -> None:
    private, public = _ed25519_pair()
    envelope = _release_envelope()
    signature = updates.sign_release_envelope(envelope, private)
    keys = {"release-2026-a": public}
    revoked = frozenset()
    if failure == "invalid_signature":
        signature = base64.b64encode(b"x" * 64).decode("ascii")
    elif failure == "unknown_key":
        envelope["key_id"] = "unknown-key"
        signature = updates.sign_release_envelope(envelope, private)
    elif failure == "revoked_key":
        revoked = frozenset({"release-2026-a"})
    elif failure == "altered_metadata":
        signed = updates.signed_release_document(envelope, signature)
        wrapper = json.loads(signed)
        wrapper["envelope"]["version"] = "1.2.4"
        body = json.dumps(wrapper, sort_keys=True, separators=(",", ":")).encode()
        result = updates.check_for_update_for_testing(
            "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json",
            platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
            installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
            trust_store=updates.ReleaseTrustStore(keys),
            open_url=lambda request, timeout: _HttpResponse(body),
        )
        assert result.status == updates.CheckStatus.INVALID_SIGNATURE
        return
    body = updates.signed_release_document(envelope, signature)
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=updates.ReleaseTrustStore(keys, revoked),
        open_url=lambda request, timeout: _HttpResponse(body),
    )
    expected = {
        "invalid_signature": updates.CheckStatus.INVALID_SIGNATURE,
        "unknown_key": updates.CheckStatus.UNKNOWN_SIGNING_KEY,
        "revoked_key": updates.CheckStatus.REVOKED_SIGNING_KEY,
    }[failure]
    assert result.status == expected
    assert result.package is None


@pytest.mark.parametrize(
    ("channel", "target", "expected"),
    [
        ("pilot", updates.PlatformTarget("windows-x86_64", "windows", "x86_64"), "channel"),
        ("all", updates.PlatformTarget("macos-arm64", "darwin", "arm64"), "platform"),
        ("all", updates.PlatformTarget("windows-x86_64", "windows", "arm64"), "architecture"),
    ],
)
def test_automatic_checker_rejects_channel_platform_and_architecture_mismatch(
    channel, target, expected
) -> None:
    private, public = _ed25519_pair()
    body = _signed_document(_release_envelope(), private)
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(channel=channel, platform="macos" if target.system == "darwin" else "windows", architecture=target.architecture, variant="standard" if target.system == "darwin" else "online"), endpoint="https://updates.example.com/latest.json", channel=channel,
        platform_target=target, trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        open_url=lambda request, timeout: _HttpResponse(body),
    )
    assert result.status == updates.CheckStatus.POLICY_MISMATCH
    assert expected in (result.message or "")


def test_automatic_checker_uses_semver_and_rejects_bad_schema() -> None:
    private, public = _ed25519_pair()
    old = _release_envelope(version="0.9.0")
    result = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        open_url=lambda request, timeout: _HttpResponse(_signed_document(old, private)),
    )
    assert result.status == updates.CheckStatus.UP_TO_DATE
    unsupported = _release_envelope(schema_version=3)
    unsupported_document = json.dumps({
        "envelope": unsupported,
        "signature": updates.sign_release_envelope(_release_envelope(), private),
    }, sort_keys=True, separators=(",", ":")).encode()
    rejected = updates.check_for_update_for_testing(
        "1.0.0", build_identity=_build_identity(), endpoint="https://updates.example.com/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id="d3b07384-d113-4ec4-b86a-35e24c9fb6a1",
        trust_store=updates.ReleaseTrustStore({"release-2026-a": public}),
        open_url=lambda request, timeout: _HttpResponse(unsupported_document),
    )
    assert rejected.status == updates.CheckStatus.INVALID_MANIFEST
