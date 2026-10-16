"""Explicit model provisioning command; the application never downloads assets."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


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
                    size += len(chunk)
                    digest.update(chunk)
                    temporary.write(chunk)
        if size != expected_size or digest.hexdigest() != expected_sha256:
            raise ValueError(
                f"Downloaded {destination.name} failed integrity verification "
                f"(size={size}, sha256={digest.hexdigest()})."
            )
        os.replace(temporary_name, destination)
    except Exception:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)
        raise


def _verify(path: Path, expected_size: int, expected_sha256: str) -> None:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    if size != expected_size or digest.hexdigest() != expected_sha256:
        raise ValueError(f"Existing asset failed integrity check: {path}")


def _pin_path(pins: Path, model_id: str | None) -> Path:
    """The pin of `model_id` among pins/stt-*.json; without one, stt-model.json, the shipped model."""
    if model_id is None:
        return pins / "stt-model.json"
    for path in sorted(pins.glob("stt-*.json")):
        lock = json.loads(path.read_text(encoding="utf-8"))
        if lock.get("model_id") == model_id and lock.get("layout") == (
            f"backend/models/stt/{model_id}/"
        ):
            return path
    raise ValueError(f"No speech-to-text model pin in {pins} has model_id {model_id!r}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download and verify a pinned STT model.")
    parser.add_argument(
        "model_id",
        nargs="?",
        help="model_id of a pin in packaging/pins/stt-*.json (default: stt-model.json's)",
    )
    args = parser.parse_args(argv)
    root = _repo_root()
    lock_path = _pin_path(root / "packaging" / "pins", args.model_id)
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    model_dir = Path(
        os.environ.get(
            "AITUTOR_MODELS_DIR",
            str(root / "backend" / "models"),
        )
    ).expanduser().resolve() / "stt" / lock["model_id"]
    repo = lock["upstream"].rstrip("/")
    revision = lock["revision"]
    for filename, asset in lock["files"].items():
        # An asset with its own upstream, such as the Silero VAD, is fetched from there.
        url = asset.get("upstream") or f"{repo}/resolve/{revision}/{filename}"
        destination = model_dir / filename
        print(f"Verifying/provisioning {destination}")
        _download(url, destination, asset["size"], asset["sha256"])

    manifest = {
        "model_id": lock["model_id"],
        "candidate": lock["candidate"],
        "upstream": lock["upstream"],
        "revision": revision,
        "sha256": {name: value["sha256"] for name, value in lock["files"].items()},
    }
    manifest_path = model_dir / "model-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Model assets verified. Manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print(f"STT model setup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
