"""Tests for signed release preparation and final Supabase activation."""

from __future__ import annotations

import base64
import json
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
LAUNCHER = Path(__file__).resolve().parents[1] / "launcher"
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(LAUNCHER))
import aitutor_updates as updates
import publish_signed_releases as publisher

APPROVED_HOST = "abc123.supabase.co"
SUPABASE_URL = f"https://{APPROVED_HOST}"


def _keys():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return private, base64.b64encode(public).decode("ascii")


def _make_release(tmp_path: Path, *, private=None, public_b64=None):
    if private is None:
        private, generated_public = _keys()
        public_b64 = public_b64 or generated_public
    packages = tmp_path / "packages"
    for name in ("windows-online", "windows-lite", "macos-arm64", "macos-x86_64"):
        directory = packages / name
        directory.mkdir(parents=True)
        suffix = ".exe" if name.startswith("windows") else ".pkg"
        (directory / f"AITutor-{name}{suffix}").write_bytes(b"synthetic package:" + name.encode())
    output = tmp_path / "signed"
    paths = publisher.sign_package_tree(
        packages, output, version="1.2.3", channel="all", repository="example/aitutor",
        tag="installer-1.2.3", private_key=private, key_id="approved-test",
    )
    remote = tmp_path / "downloaded-release-assets"
    shutil.copytree(output, remote)
    public_raw = base64.b64decode(public_b64)
    trust = updates.ReleaseTrustStore({"approved-test": public_raw})
    publisher.validate_release_documents(output, key_id="approved-test", trust_store=trust)
    return private, public_b64, output, remote, paths


def _publish(output, remote, *, opener, public_b64=None, host=APPROVED_HOST, url=SUPABASE_URL):
    if public_b64 is None:
        docs = sorted(output.glob("*.release.json"))
        envelope, _ = updates.parse_signed_release_document(docs[0].read_bytes())
        # The test helper uses a generated key; callers should pass its public pin.
        raise AssertionError(f"public pin required for {envelope.key_id}")
    return publisher.publish_release_rows(
        output, supabase_url=url, approved_host=host, service_role_key="test-service-role",
        key_id="approved-test", encoded_public_key=public_b64,
        downloaded_assets_dir=remote, opener=opener,
    )


def test_release_signing_fails_when_credentials_are_missing() -> None:
    with pytest.raises(publisher.SigningConfigurationError, match="PRIVATE_KEY_B64 is required"):
        publisher.load_signing_credentials({})
    with pytest.raises(publisher.SigningConfigurationError, match="KEY_ID is required"):
        publisher.load_signing_credentials({
            "AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64": base64.b64encode(b"k" * 32).decode()
        })


def test_release_public_key_pin_must_match_signing_private_key() -> None:
    key, public_b64 = _keys()
    assert publisher.verify_public_key_pin(key, public_b64) == base64.b64decode(public_b64)
    with pytest.raises(publisher.SigningConfigurationError, match="does not match"):
        publisher.verify_public_key_pin(key, base64.b64encode(b"x" * 32).decode("ascii"))
    with pytest.raises(publisher.SigningConfigurationError, match="required"):
        publisher.verify_public_key_pin(key, "")


@pytest.mark.parametrize("url", [
    "https://wrong-project.supabase.co",
    f"https://user:password@{APPROVED_HOST}",
    f"https://{APPROVED_HOST}:443",
    f"https://{APPROVED_HOST}/rest/v1",
    f"https://{APPROVED_HOST}/?query=1",
    f"https://{APPROVED_HOST}/#fragment",
    f"http://{APPROVED_HOST}",
])
def test_supabase_destination_rejects_noncanonical_or_unapproved_urls(url: str) -> None:
    with pytest.raises(publisher.SigningConfigurationError):
        publisher.validate_supabase_destination(url, APPROVED_HOST)


def test_supabase_destination_requires_an_explicit_approved_host() -> None:
    for host in (
        "", " ", "https://abc123.supabase.co", "abc123.supabase.co:443",
        "other.example.org", "nested.abc123.supabase.co", "abc123.supabase.co/extra",
    ):
        with pytest.raises(publisher.SigningConfigurationError):
            publisher.validate_supabase_destination(SUPABASE_URL, host)
    assert publisher.validate_supabase_destination(SUPABASE_URL + "/", APPROVED_HOST) == SUPABASE_URL


def test_service_role_redirects_are_rejected() -> None:
    handler = publisher._NoRedirectHandler()
    request = urllib.request.Request(SUPABASE_URL + "/rest/v1", headers={"Authorization": "Bearer test"})
    assert handler.redirect_request(request, None, 302, "Found", {}, "https://attacker.invalid/collect") is None


def test_release_tool_writes_and_validates_signed_documents_without_key_artifact(tmp_path: Path) -> None:
    private, public_b64, output, _remote, paths = _make_release(tmp_path)
    documents = sorted(output.glob("*.release.json"))
    signatures = sorted(output.glob("*.sig"))
    packages = [path for path in paths if path.suffix in {".exe", ".pkg"}]
    assert len(documents) == len(signatures) == len(packages) == 4
    trust = updates.ReleaseTrustStore({"approved-test": base64.b64decode(public_b64)})
    validated = publisher.validate_release_documents(output, key_id="approved-test", trust_store=trust)
    assert len(validated) == 4
    assert not any(path.name.endswith((".key", ".private")) for path in output.iterdir())
    assert private is not None


def test_prepare_cli_rejects_mismatched_pin_before_writing_or_network(tmp_path: Path, monkeypatch) -> None:
    private, _public, _output, _remote, _paths = _make_release(tmp_path / "seed")
    from cryptography.hazmat.primitives import serialization
    actual = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setenv("AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64", base64.b64encode(b"a" * 32).decode("ascii"))
    monkeypatch.setenv("AITUTOR_UPDATE_SIGNING_KEY_ID", "approved-test")
    monkeypatch.setenv("AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64", base64.b64encode(actual).decode("ascii"))
    monkeypatch.setattr(publisher, "sign_package_tree", lambda *args, **kwargs: pytest.fail("signing began before key validation"))
    result = publisher.main([
        "prepare", "--packages-root", str(tmp_path / "seed/packages"),
        "--output-dir", str(tmp_path / "must-not-exist"), "--version", "1.2.3",
        "--channel", "all", "--repository", "example/aitutor", "--tag", "installer-1.2.3",
    ])
    assert result == 1
    assert not (tmp_path / "must-not-exist").exists()


class _Response:
    def __init__(self, status: int):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_supabase_upsert_maps_all_migration_fields_and_is_idempotent(tmp_path: Path) -> None:
    _private, public_b64, output, remote, _paths = _make_release(tmp_path)
    requests = []

    def opener(request, timeout):
        requests.append((request, timeout))
        return _Response(204)

    for _ in range(2):
        assert _publish(output, remote, opener=opener, public_b64=public_b64) == 4
    request, timeout = requests[0]
    request2, _ = requests[1]
    assert request.method == "POST"
    assert request.full_url == (
        SUPABASE_URL + "/rest/v1/tutor_app_releases?on_conflict=version,platform,architecture,variant,channel"
    )
    assert request.get_header("Authorization") == "Bearer test-service-role"
    assert request.get_header("Prefer") == "resolution=merge-duplicates,return=minimal"
    assert timeout == 30
    rows = json.loads(request.data)
    rows2 = json.loads(request2.data)
    assert rows == rows2
    expected = {
        "release_id", "manifest_contract", "version", "platform", "architecture", "variant", "channel",
        "url", "sha256", "size_bytes", "rollout_percent", "paused", "required", "min_supported_version",
        "notes", "signing_key_id", "envelope_signature",
    }
    assert all(set(row) == expected for row in rows)
    assert {row["signing_key_id"] for row in rows} == {"approved-test"}
    assert all(row["envelope_signature"] and row["sha256"] for row in rows)


def test_malformed_document_and_wrong_pin_stop_before_network(tmp_path: Path) -> None:
    _private, public_b64, output, remote, _paths = _make_release(tmp_path)
    calls = []
    with pytest.raises(publisher.SigningConfigurationError, match="invalid"):
        publisher.publish_release_rows(
            output, supabase_url=SUPABASE_URL, approved_host=APPROVED_HOST,
            service_role_key="test-service-role", key_id="approved-test",
            encoded_public_key=base64.b64encode(b"x" * 32).decode("ascii"),
            downloaded_assets_dir=remote, opener=lambda *a, **k: calls.append((a, k)),
        )
    assert calls == []
    document = next(output.glob("*.release.json"))
    original = document.read_bytes()
    document.write_bytes(b'{"envelope":null,"signature":"bad"}')
    with pytest.raises(publisher.SigningConfigurationError, match="invalid"):
        _publish(output, remote, opener=lambda *a, **k: calls.append((a, k)), public_b64=public_b64)
    assert calls == []
    document.write_bytes(original)


@pytest.mark.parametrize("error", [
    urllib.error.URLError("offline"), TimeoutError("timeout"), OSError("connection reset"),
])
def test_supabase_network_failures_are_reported_without_success(tmp_path: Path, error: Exception) -> None:
    _private, public_b64, output, remote, _paths = _make_release(tmp_path)

    def opener(_request, *, timeout):
        raise error

    with pytest.raises(publisher.SigningConfigurationError, match="publish failed"):
        _publish(output, remote, opener=opener, public_b64=public_b64)


def test_supabase_http_errors_fail_closed(tmp_path: Path) -> None:
    _private, public_b64, output, remote, _paths = _make_release(tmp_path)

    def opener(_request, *, timeout):
        raise urllib.error.HTTPError("https://example.invalid", 409, "conflict", {}, None)

    with pytest.raises(publisher.SigningConfigurationError, match="HTTP 409"):
        _publish(output, remote, opener=opener, public_b64=public_b64)


@pytest.mark.parametrize("status", [None, 202, 301, 302, 400, 500])
def test_unexpected_supabase_response_status_fails(tmp_path: Path, status: int | None) -> None:
    _private, public_b64, output, remote, _paths = _make_release(tmp_path)
    with pytest.raises(publisher.SigningConfigurationError, match="unexpected HTTP status"):
        _publish(output, remote, opener=lambda *_args, **_kwargs: _Response(status), public_b64=public_b64)


def test_changed_downloaded_package_is_rejected_before_activation(tmp_path: Path) -> None:
    _private, public_b64, output, remote, _paths = _make_release(tmp_path)
    package = next(path for path in remote.iterdir() if path.suffix == ".exe")
    package.write_bytes(b"replacement bytes")
    called = []
    with pytest.raises(publisher.SigningConfigurationError, match="size|digest"):
        _publish(output, remote, opener=lambda *args, **kwargs: called.append((args, kwargs)), public_b64=public_b64)
    assert called == []


def test_workflow_activates_only_after_metadata_upload_and_remote_verification() -> None:
    workflow = (ROOT / ".github/workflows/installers.yml").read_text(encoding="utf-8")
    package_upload = workflow.index("Upload immutable package assets")
    prepare = workflow.index("Prepare and validate signed release metadata")
    metadata_upload = workflow.index("Upload immutable signed metadata assets")
    download_verify = workflow.index("Download and verify published release assets")
    activate = workflow.index("Activate Supabase release rows")
    assert package_upload < prepare < metadata_upload < download_verify < activate
    assert "--clobber" not in workflow[package_upload:activate]
    assert "--downloaded-assets-dir" in workflow[activate:]
    assert "AITUTOR_UPDATE_SUPABASE_HOST" in workflow[activate:]
    assert "$updateUri.Host -cne $env:AITUTOR_UPDATE_SUPABASE_HOST" in workflow
