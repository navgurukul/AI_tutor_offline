"""Provision pinned local assets for natural casing of Sherpa transcripts."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _verify(path: Path, expected_size: int, expected_sha256: str) -> None:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as asset_file:
        while chunk := asset_file.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    if size != expected_size or digest.hexdigest() != expected_sha256:
        raise ValueError(f"Existing case-restoration asset failed integrity check: {path}")


def _download(url: str, destination: Path, expected_size: int, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        _verify(destination, expected_size, expected_sha256)
        return

    request = urllib.request.Request(url, headers={"User-Agent": "offline-ai-tutor-setup/0.1"})
    digest = hashlib.sha256()
    size = 0
    temporary_name: str | None = None
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            with tempfile.NamedTemporaryFile(
                dir=destination.parent, prefix=destination.name + ".", delete=False
            ) as temporary:
                temporary_name = temporary.name
                while chunk := response.read(1024 * 1024):
                    temporary.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        if size != expected_size or digest.hexdigest() != expected_sha256:
            raise ValueError(
                f"Downloaded {destination.name} failed integrity verification "
                f"(size={size}, sha256={digest.hexdigest()})."
            )
        os.replace(temporary_name, destination)
    except Exception:
        if temporary_name is not None:
            Path(temporary_name).unlink(missing_ok=True)
        raise


def _asset_url(lock: dict[str, Any], name: str, asset: dict[str, Any]) -> str:
    upstream = str(asset.get("upstream", lock["upstream"])).rstrip("/")
    revision = str(asset.get("revision", lock["revision"]))
    return f"{upstream}/resolve/{revision}/{name}"


def main() -> int:
    root = _repo_root()
    lock_path = root / "packaging" / "pins" / "stt-case-restorer.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    models_root = Path(
        os.environ.get("AITUTOR_MODELS_DIR", str(root / "backend" / "models"))
    ).expanduser().resolve()
    model_dir = models_root / "stt" / "case-restorer"

    for filename, asset in lock["files"].items():
        destination = model_dir / filename
        print(f"Verifying/provisioning {destination}")
        _download(
            _asset_url(lock, filename, asset),
            destination,
            int(asset["size"]),
            str(asset["sha256"]),
        )

    manifest = {
        "model_id": lock["model_id"],
        "upstream": lock["upstream"],
        "revision": lock["revision"],
        "base_model": lock["base_model"],
        "sha256": {name: value["sha256"] for name, value in lock["files"].items()},
    }
    manifest_path = model_dir / "model-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Case-restoration assets verified at {model_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print(f"STT case-restoration model setup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
