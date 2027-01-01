"""The Ed25519 key MITRA's updates are signed with (#149; packaging/installer/README.md,
"Publishing an update"). Needs the cryptography package:

    uv run --project backend --with cryptography python backend/tools/payload/release_key.py new
    uv run --project backend --with cryptography python backend/tools/payload/release_key.py sign build/release/release-*.json

new   makes the key pair, once. It prints both halves, base64 of the raw 32 bytes, and writes
      nothing: the private half goes into the repository secret AITUTOR_RELEASE_SIGNING_KEY, the
      public half into the repository variable AITUTOR_RELEASE_PUBLIC_KEY.
sign  writes <file>.sig, the base64 signature of each file's bytes, with the private key in
      AITUTOR_RELEASE_SIGNING_KEY. Without it (a fork, a local build) it warns and signs
      nothing. With AITUTOR_RELEASE_PUBLIC_KEY set, a private key that is not its pair fails,
      since laptops would refuse what it signs.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def public_half(private: Ed25519PrivateKey) -> str:
    return b64(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def new() -> int:
    private = Ed25519PrivateKey.generate()
    raw = private.private_bytes_raw()
    print("Private key, for the repository secret AITUTOR_RELEASE_SIGNING_KEY (never in Git):")
    print(f"  {b64(raw)}")
    print("Public key, for the repository variable AITUTOR_RELEASE_PUBLIC_KEY:")
    print(f"  {public_half(private)}")
    return 0


def sign(files: list[Path], environ: dict[str, str]) -> int:
    secret = environ.get("AITUTOR_RELEASE_SIGNING_KEY", "").strip()
    if not secret:
        print("::warning::AITUTOR_RELEASE_SIGNING_KEY is not set: the app package is not signed, "
              "and no laptop will install it.")
        return 0
    try:
        raw = base64.b64decode(secret, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != 32:
        print("AITUTOR_RELEASE_SIGNING_KEY: expected the base64 of a 32-byte Ed25519 private key.",
              file=sys.stderr)
        return 1
    private = Ed25519PrivateKey.from_private_bytes(raw)
    expected = environ.get("AITUTOR_RELEASE_PUBLIC_KEY", "").strip()
    if expected and expected != public_half(private):
        print("AITUTOR_RELEASE_SIGNING_KEY is not the pair of AITUTOR_RELEASE_PUBLIC_KEY: laptops "
              "would refuse what it signs.", file=sys.stderr)
        return 1
    for path in files:
        signature = path.with_name(path.name + ".sig")
        signature.write_text(b64(private.sign(path.read_bytes())), encoding="ascii")
        print(f"signed {path.name} -> {signature.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new", help="make the key pair, once")
    signing = commands.add_parser("sign", help="sign release.json files")
    signing.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    if args.command == "new":
        return new()
    return sign(args.files, dict(os.environ))


if __name__ == "__main__":
    sys.exit(main())
