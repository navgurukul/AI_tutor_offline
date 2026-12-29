"""Local HTTPS feed integration tests for signed Windows update discovery and staging.

The feed and both signing keys are created inside pytest's temporary directory. These
tests exercise the production checker and downloader with an explicit test trust store;
the application trust configuration is never changed.
"""

from __future__ import annotations

import hashlib
import base64
import http.server
import ipaddress
import json
import os
import ssl
import subprocess
import sys
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import aitutor_downloader as downloader
import aitutor_updates as updates
import serve_local_test_update_feed as local_feed_runner

INSTALLATION_ID = "d3b07384-d113-4ec4-b86a-35e24c9fb6a1"
IDENTITY = {
    "app_version": "1.0.0",
    "update_channel": "all",
    "install_variant": "online",
    "platform": "windows",
    "architecture": "x86_64",
}


class LocalUpdateFeed:
    def __init__(self, package: bytes) -> None:
        self.package = package
        self.metadata = b""
        self.interrupt_next_package_response = False
        feed = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:
                if self.path.split("?", 1)[0] == "/latest.json":
                    body = feed.metadata
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path.split("?", 1)[0] != "/MITRA-2.0.0.exe":
                    self.send_error(404)
                    return
                start = 0
                range_header = self.headers.get("Range")
                if range_header:
                    try:
                        start = int(range_header.removeprefix("bytes=").split("-", 1)[0])
                    except ValueError:
                        self.send_error(416)
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(feed.package) - 1}/{len(feed.package)}")
                else:
                    self.send_response(200)
                remaining = feed.package[start:]
                interrupt = feed.interrupt_next_package_response
                if not interrupt:
                    self.send_header("Content-Length", str(len(remaining)))
                else:
                    self.send_header("Connection", "close")
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                if interrupt:
                    feed.interrupt_next_package_response = False
                    self.wfile.write(remaining[: max(1, len(remaining) // 3)])
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.wfile.write(remaining)

            def log_message(self, _format: str, *_args: object) -> None:
                return

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread: threading.Thread | None = None
        self.base_url = f"https://127.0.0.1:{self.server.server_port}"

    def start(self, cert_path: Path, key_path: Path) -> None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=cert_path, keyfile=key_path)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2)


def _local_tls_certificate(tmp_path: Path) -> tuple[Path, Path, ssl.SSLContext]:
    private = Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MITRA local update test feed")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(private, algorithm=None)
    )
    cert_path, key_path = tmp_path / "local-feed-cert.pem", tmp_path / "local-feed-key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    client_context = ssl.create_default_context(cafile=str(cert_path))
    return cert_path, key_path, client_context


def _signed_release(feed: LocalUpdateFeed, version: str = "2.0.0") -> tuple[bytes, updates.ReleaseTrustStore]:
    release_key = Ed25519PrivateKey.generate()
    public_key = release_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    )
    envelope = {
        "schema_version": 2,
        "manifest_contract": "mitra-release-envelope/2",
        "release_id": f"local-test-windows-online-{version}",
        "version": version,
        "channel": "all",
        "platform": "windows",
        "architecture": "x86_64",
        "variant": "online",
        "url": f"{feed.base_url}/MITRA-{version}.exe",
        "size_bytes": len(feed.package),
        "sha256": hashlib.sha256(feed.package).hexdigest(),
        "rollout_percent": 100,
        "paused": False,
        "required": False,
        "min_supported_version": "1.0.0",
        "key_id": "pytest-ephemeral-local-feed",
        "notes": ["Temporary local test release."],
    }
    signature = updates.sign_release_envelope(envelope, release_key)
    return updates.signed_release_document(envelope, signature), updates.ReleaseTrustStore(
        {envelope["key_id"]: public_key}
    )


def _feed_opener(context: ssl.SSLContext):
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))
    return lambda request, timeout: opener.open(request, timeout=timeout)


def _check(feed: LocalUpdateFeed, trust: updates.ReleaseTrustStore, opener) -> updates.UpdateCheck:
    return updates.check_for_update_for_testing(
        "1.0.0",
        build_identity=IDENTITY,
        endpoint=f"{feed.base_url}/latest.json",
        platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
        installation_id=INSTALLATION_ID,
        trust_store=trust,
        open_url=opener,
    )


def test_local_feed_detects_verifies_and_stages_version_b_preserving_user_data(tmp_path: Path) -> None:
    body = b"synthetic signed update package for MITRA version 2.0.0"
    feed = LocalUpdateFeed(body)
    cert_path, key_path, tls_context = _local_tls_certificate(tmp_path)
    document, trust = _signed_release(feed)
    feed.metadata = document
    feed.start(cert_path, key_path)
    try:
        installed = tmp_path / "installed-mitra"
        data_dir = tmp_path / "student-data"
        (installed / "config").mkdir(parents=True)
        (installed / "config" / "build.json").write_text(
            json.dumps({"app_version": "1.0.0"}), encoding="utf-8",
        )
        data_dir.mkdir()
        profile = data_dir / "profile.json"
        profile.write_text('{"student":"keep","setting":"dark"}', encoding="utf-8")
        original_app = (installed / "config" / "build.json").read_bytes()

        checked = _check(feed, trust, _feed_opener(tls_context))
        assert checked.status == updates.CheckStatus.UPDATE_AVAILABLE
        assert checked.envelope is not None and checked.envelope.version == "2.0.0"
        assert checked.package is not None

        downloaded = downloader.download_authorized_update(
            checked,
            destination_dir=downloader.default_update_cache(data_dir),
            release_trust_store=trust,
            expected_channel="all",
            expected_platform="windows",
            expected_architecture="x86_64",
            installation_id=INSTALLATION_ID,
            open_url=_feed_opener(tls_context),
        )
        assert downloaded.status == downloader.DownloadStatus.DOWNLOADED, downloaded.message
        assert downloaded.path is not None
        assert downloaded.path.read_bytes() == body

        pending = downloader.load_pending_update(
            downloader.default_update_cache(data_dir),
            installation_id=INSTALLATION_ID,
            release_trust_store=trust,
            expected_channel="all",
            expected_platform="windows",
            expected_architecture="x86_64",
            expected_variant="online",
        )
        assert pending.envelope.version == "2.0.0"
        assert hashlib.sha256(pending.package_path.read_bytes()).hexdigest() == checked.envelope.package_sha256
        assert (installed / "config" / "build.json").read_bytes() == original_app
        assert profile.read_text(encoding="utf-8") == '{"student":"keep","setting":"dark"}'
    finally:
        feed.close()


def test_local_feed_runner_signs_and_serves_package_bytes(tmp_path: Path) -> None:
    package = tmp_path / "AITutor-Setup-2.0.0-test.exe"
    package_bytes = b"test installer bytes; served as a file, not executed"
    package.write_bytes(package_bytes)
    cert_path, key_path, tls_context = _local_tls_certificate(tmp_path)
    test_key = Ed25519PrivateKey.generate()
    seed = test_key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    public_key = test_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    key_id = "pytest-real-package-feed"
    environment = os.environ.copy()
    for name in (
        "AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64",
        "AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64",
        "AITUTOR_UPDATE_SIGNING_KEY_ID",
    ):
        environment.pop(name, None)
    environment[local_feed_runner.KEY_ENV] = base64.b64encode(seed).decode("ascii")
    script = Path(local_feed_runner.__file__).resolve()
    process = subprocess.Popen(
        [
            sys.executable,
            str(script),
            "--package", str(package),
            "--version", "2.0.0",
            "--key-id", key_id,
            "--certificate", str(cert_path),
            "--private-key", str(key_path),
            "--host", "127.0.0.1",
            "--port", "0",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=environment,
    )
    try:
        assert process.stdout is not None
        first_line = process.stdout.readline().strip()
        assert first_line.startswith("Local test feed: https://127.0.0.1:")
        endpoint = first_line.removeprefix("Local test feed: ")
        trust = updates.ReleaseTrustStore({key_id: public_key})
        opener = _feed_opener(tls_context)
        checked = updates.check_for_update_for_testing(
            "1.0.0",
            build_identity=IDENTITY,
            endpoint=endpoint,
            platform_target=updates.PlatformTarget("windows-x86_64", "windows", "x86_64"),
            installation_id=INSTALLATION_ID,
            trust_store=trust,
            open_url=opener,
        )
        assert checked.status == updates.CheckStatus.UPDATE_AVAILABLE
        assert checked.envelope is not None
        assert checked.envelope.package_size == len(package_bytes)
        assert checked.envelope.package_sha256 == hashlib.sha256(package_bytes).hexdigest()

        downloaded = downloader.download_authorized_update(
            checked,
            destination_dir=downloader.default_update_cache(tmp_path),
            release_trust_store=trust,
            expected_channel="all",
            expected_platform="windows",
            expected_architecture="x86_64",
            installation_id=INSTALLATION_ID,
            open_url=opener,
        )
        assert downloaded.status == downloader.DownloadStatus.DOWNLOADED, downloaded.message
        assert downloaded.path is not None
        assert downloaded.path.read_bytes() == package_bytes
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def test_local_feed_runner_rejects_ipv6_loopback(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="IPv4 loopback only"):
        local_feed_runner.serve(
            package=tmp_path / "package.exe",
            version="2.0.0",
            key_id="pytest-local-feed",
            certificate=tmp_path / "cert.pem",
            private_key=tmp_path / "key.pem",
            host="::1",
        )


def test_local_feed_runner_rejects_non_loopback_address(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must bind to 127.0.0.1"):
        local_feed_runner.serve(
            package=tmp_path / "package.exe",
            version="2.0.0",
            key_id="pytest-local-feed",
            certificate=tmp_path / "cert.pem",
            private_key=tmp_path / "key.pem",
            host="192.0.2.1",
        )


def test_local_feed_rejects_invalid_signature_and_corrupt_package_without_staging(tmp_path: Path) -> None:
    body = b"synthetic signed update package for MITRA version 2.0.0"
    feed = LocalUpdateFeed(body)
    cert_path, key_path, tls_context = _local_tls_certificate(tmp_path)
    document, trust = _signed_release(feed)
    feed.metadata = document
    feed.start(cert_path, key_path)
    try:
        signed = json.loads(document)
        signed["signature"] = base64.b64encode(bytes(64)).decode("ascii")
        feed.metadata = json.dumps(signed, separators=(",", ":")).encode()
        invalid = _check(feed, trust, _feed_opener(tls_context))
        assert invalid.status == updates.CheckStatus.INVALID_SIGNATURE
        assert not downloader.default_update_cache(tmp_path).exists()

        feed.metadata = document
        feed.package = bytes([body[0] ^ 1]) + body[1:]
        checked = _check(feed, trust, _feed_opener(tls_context))
        assert checked.status == updates.CheckStatus.UPDATE_AVAILABLE
        assert checked.package is not None
        result = downloader.download_authorized_update(
            checked,
            destination_dir=downloader.default_update_cache(tmp_path),
            release_trust_store=trust,
            expected_channel="all",
            expected_platform="windows",
            expected_architecture="x86_64",
            installation_id=INSTALLATION_ID,
            open_url=_feed_opener(tls_context),
        )
        assert result.status == downloader.DownloadStatus.BROKEN_PACKAGE
        assert not list(downloader.default_update_cache(tmp_path).glob("*.release.json"))
    finally:
        feed.close()


def test_local_feed_resumes_interrupted_download_and_rejects_downgrade(tmp_path: Path) -> None:
    body = b"synthetic signed update package for MITRA version 2.0.0"
    feed = LocalUpdateFeed(body)
    cert_path, key_path, tls_context = _local_tls_certificate(tmp_path)
    document, trust = _signed_release(feed)
    feed.metadata = document
    feed.start(cert_path, key_path)
    try:
        checked = _check(feed, trust, _feed_opener(tls_context))
        assert checked.status == updates.CheckStatus.UPDATE_AVAILABLE
        feed.interrupt_next_package_response = True
        kwargs = {
            "destination_dir": downloader.default_update_cache(tmp_path),
            "release_trust_store": trust,
            "expected_channel": "all",
            "expected_platform": "windows",
            "expected_architecture": "x86_64",
            "installation_id": INSTALLATION_ID,
            "open_url": _feed_opener(tls_context),
        }
        interrupted = downloader.download_authorized_update(checked, **kwargs)
        assert interrupted.status == downloader.DownloadStatus.NETWORK_ERROR
        assert list(downloader.default_update_cache(tmp_path).glob("*.part"))

        resumed = downloader.download_authorized_update(checked, **kwargs)
        assert resumed.status == downloader.DownloadStatus.DOWNLOADED, resumed.message
        assert resumed.path is not None and resumed.path.read_bytes() == body

        old_document, old_trust = _signed_release(feed, version="0.9.0")
        feed.metadata = old_document
        downgrade = _check(feed, old_trust, _feed_opener(tls_context))
        assert downgrade.status == updates.CheckStatus.UP_TO_DATE
    finally:
        feed.close()


def test_unavailable_local_feed_fails_closed_without_staging(tmp_path: Path) -> None:
    feed = LocalUpdateFeed(b"synthetic package")
    cert_path, key_path, tls_context = _local_tls_certificate(tmp_path)
    document, trust = _signed_release(feed)
    feed.metadata = document
    feed.start(cert_path, key_path)
    feed.close()

    result = _check(feed, trust, _feed_opener(tls_context))
    assert result.status == updates.CheckStatus.NETWORK_ERROR
    assert result.package is None
    assert not downloader.default_update_cache(tmp_path).exists()
