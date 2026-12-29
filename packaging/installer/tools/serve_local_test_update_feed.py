"""Serve one locally signed Windows installer to an isolated updater test.

The signing seed is read only from MITRA_LOCAL_TEST_ED25519_SEED_B64. The server
binds to loopback, serves one package and one signed latest.json document, and
requires caller-supplied TLS material. It never changes application trust.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import ipaddress
import os
import ssl
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

LAUNCHER = Path(__file__).resolve().parents[1] / "launcher"
sys.path.insert(0, str(LAUNCHER))

import aitutor_updates as updates

KEY_ENV = "MITRA_LOCAL_TEST_ED25519_SEED_B64"


def _package_identity(path: Path) -> tuple[int, str]:
    info = path.lstat()
    if path.is_symlink() or not path.is_file():
        raise ValueError("update package must be a regular, non-symlink file")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if path.stat().st_size != info.st_size:
        raise ValueError("update package changed while it was being hashed")
    return info.st_size, digest.hexdigest()


def _test_signing_key():
    encoded = os.environ.get(KEY_ENV, "")
    if not encoded:
        raise ValueError(f"{KEY_ENV} must contain a disposable test-only Ed25519 seed")
    try:
        seed = base64.b64decode(encoded, validate=True)
        if len(seed) != 32:
            raise ValueError("seed must decode to exactly 32 bytes")
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        return Ed25519PrivateKey.from_private_bytes(seed)
    except (ValueError, base64.binascii.Error) as error:
        raise ValueError(f"{KEY_ENV} is not a valid 32-byte Ed25519 seed") from error


def serve(
    *,
    package: Path,
    version: str,
    key_id: str,
    certificate: Path,
    private_key: Path,
    host: str = "127.0.0.1",
    port: int = 0,
) -> None:
    address = ipaddress.ip_address(host)
    if address.version != 4:
        raise ValueError("the local test update feed supports IPv4 loopback only (127.0.0.1)")
    if not address.is_loopback:
        raise ValueError("the local test update feed must bind to 127.0.0.1")
    if package.is_symlink():
        raise ValueError("update package must not be a symlink")
    package = package.resolve(strict=True)
    package_size, package_sha256 = _package_identity(package)
    signing_key = _test_signing_key()

    server = http.server.ThreadingHTTPServer((host, port), _handler_for(package))
    server.daemon_threads = True
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile=certificate, keyfile=private_key)
    server.socket = context.wrap_socket(server.socket, server_side=True)

    filename = quote(package.name, safe="-._")
    endpoint = f"https://{host}:{server.server_port}/latest.json"
    envelope = updates.ReleaseEnvelope(
        schema_version=updates.RELEASE_ENVELOPE_SCHEMA,
        version=version,
        channel="all",
        platform="windows",
        architecture="x86_64",
        package_url=f"https://{host}:{server.server_port}/{filename}",
        package_size=package_size,
        package_sha256=package_sha256,
        key_id=key_id,
        notes=("Isolated local Windows update validation.",),
        manifest_contract="mitra-release-envelope/2",
        release_id=f"local-test:{version}:{package.name}",
        variant="online",
        rollout_percent=100,
        paused=False,
        required=False,
        minimum_supported_version=None,
    )
    signature = updates.sign_release_envelope(envelope, signing_key)
    document = updates.signed_release_document(envelope, signature)
    handler = server.RequestHandlerClass
    handler.feed_document = document  # type: ignore[attr-defined]
    handler.package_name = package.name  # type: ignore[attr-defined]

    print(
        f"Local test feed: {endpoint}\n"
        f"Version: {version}; key ID: {key_id}; package: {package.name}\n"
        f"Package bytes: {package_size}; SHA-256: {package_sha256}\n"
        "Press Ctrl+C to stop the loopback feed.",
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


def _handler_for(package: Path):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        feed_document = b""
        package_name = package.name

        def do_GET(self) -> None:
            route = urlsplit(self.path).path
            if route == "/latest.json":
                body = self.feed_document
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if route != f"/{quote(self.package_name, safe='-._')}":
                self.send_error(404)
                return
            try:
                info = package.lstat()
                if package.is_symlink() or not package.is_file():
                    self.send_error(404)
                    return
                start, end, status = 0, info.st_size - 1, 200
                range_header = self.headers.get("Range")
                if range_header:
                    unit, separator, bounds = range_header.partition("=")
                    first, dash, last = bounds.partition("-")
                    if not separator or unit != "bytes" or not dash or not first.isdecimal():
                        self.send_error(416)
                        return
                    if last and not last.isdecimal():
                        self.send_error(416)
                        return
                    start = int(first)
                    end = min(int(last), info.st_size - 1) if last else info.st_size - 1
                    if start > end or start >= info.st_size:
                        self.send_error(416)
                        return
                    status = 206
                remaining = end - start + 1
                self.send_response(status)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(remaining))
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{info.st_size}")
                self.end_headers()
                with package.open("rb") as stream:
                    stream.seek(start)
                    while remaining:
                        chunk = stream.read(min(1024 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return
            except OSError:
                self.send_error(500)

        def log_message(self, _format: str, *_args: object) -> None:
            return

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path, help="built Windows Inno Setup installer EXE")
    parser.add_argument("--version", required=True, help="higher semantic version advertised by the feed")
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--certificate", required=True, type=Path, help="TLS certificate for the loopback host")
    parser.add_argument("--private-key", required=True, type=Path, help="TLS private key matching the certificate")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=0, type=int)
    args = parser.parse_args()
    try:
        updates.parse_semver(args.version)
        updates.validate_key_id(args.key_id)
        if args.port < 0 or args.port > 65535:
            raise ValueError("port must be from 0 through 65535")
        if not args.package.is_file():
            raise ValueError("update package does not exist")
        if not args.certificate.is_file() or not args.private_key.is_file():
            raise ValueError("TLS certificate and private key files must exist")
        serve(
            package=args.package,
            version=args.version,
            key_id=args.key_id,
            certificate=args.certificate,
            private_key=args.private_key,
            host=args.host,
            port=args.port,
        )
    except (OSError, ValueError, updates.ManifestError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
