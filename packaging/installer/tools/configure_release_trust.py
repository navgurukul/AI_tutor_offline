"""Pin the approved Ed25519 release public key into a Windows payload at build time."""

from __future__ import annotations

import base64
import os
import re
import tempfile
from pathlib import Path


def configure(launcher_dir: Path, *, key_id: str, public_key_b64: str) -> Path:
    if bool(key_id) != bool(public_key_b64):
        raise ValueError("release key ID and public key must be configured together")
    if key_id and re.fullmatch(r"[a-z0-9._-]{1,64}", key_id) is None:
        raise ValueError("release key ID is malformed")
    if public_key_b64:
        try:
            public_key = base64.b64decode(public_key_b64, validate=True)
        except (ValueError, base64.binascii.Error) as error:
            raise ValueError("release public key must be valid Base64") from error
        if len(public_key) != 32:
            raise ValueError("Ed25519 public key must decode to 32 bytes")
        source = (
            '"""Build-pinned Ed25519 release trust configuration."""\n'
            f"RELEASE_KEY_ID: str | None = {key_id!r}\n"
            f"RELEASE_PUBLIC_KEY_B64: str | None = {public_key_b64!r}\n"
        )
    else:
        source = (
            '"""Build-pinned Ed25519 release trust configuration."""\n'
            "RELEASE_KEY_ID: str | None = None\n"
            "RELEASE_PUBLIC_KEY_B64: str | None = None\n"
        )
    launcher_dir.mkdir(parents=True, exist_ok=True)
    destination = launcher_dir / "aitutor_release_trust.py"
    fd, temporary_name = tempfile.mkstemp(prefix=".release-trust-", dir=launcher_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(source)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, destination)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
    return destination


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        configure(
            args.launcher_dir,
            key_id=os.environ.get("AITUTOR_UPDATE_SIGNING_KEY_ID", ""),
            public_key_b64=os.environ.get("AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64", ""),
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
