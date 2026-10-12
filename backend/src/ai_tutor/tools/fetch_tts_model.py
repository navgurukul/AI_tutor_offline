"""Explicit provisioning command for the pinned Piper TTS voice model."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from ai_tutor.speech.providers.piper import PiperConfig

CHUNK_SIZE = 1024 * 1024


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _verify(path: Path, expected_size: int, expected_sha256: str) -> None:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(CHUNK_SIZE):
            size += len(chunk)
            digest.update(chunk)
    if size != expected_size or digest.hexdigest() != expected_sha256:
        raise ValueError(
            f"Existing TTS asset failed integrity verification: {path} "
            f"(size={size}, sha256={digest.hexdigest()}). Move it aside and rerun setup."
        )


def _download(
    url: str,
    destination: Path,
    expected_size: int,
    expected_sha256: str,
    *,
    open_url: Callable[..., BinaryIO] | None = None,
) -> bool:
    """Install one verified asset without replacing an existing file.

    Returns True when downloaded, False when an already valid asset was reused.
    A temporary sibling is verified before a hard-link installs it atomically.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        _verify(destination, expected_size, expected_sha256)
        return False

    request = urllib.request.Request(url, headers={"User-Agent": "offline-ai-tutor-setup/0.1"})
    opener = open_url or urllib.request.urlopen
    digest = hashlib.sha256()
    size = 0
    temporary_name: str | None = None
    try:
        with opener(request, timeout=120) as response, tempfile.NamedTemporaryFile(
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".part",
            delete=False,
        ) as temporary:
            temporary_name = temporary.name
            while chunk := response.read(CHUNK_SIZE):
                size += len(chunk)
                digest.update(chunk)
                temporary.write(chunk)
            temporary.flush()
            os.fsync(temporary.fileno())

        if size != expected_size or digest.hexdigest() != expected_sha256:
            raise ValueError(
                f"Downloaded {destination.name} failed integrity verification "
                f"(size={size}, sha256={digest.hexdigest()})."
            )

        try:
            # The temporary file is in the destination directory, so this is atomic and
            # fails instead of replacing a file created by another process meanwhile.
            os.link(temporary_name, destination)
        except FileExistsError:
            _verify(destination, expected_size, expected_sha256)
            return False
        return True
    finally:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)


def provision(
    config: PiperConfig | None = None,
    *,
    pin_path: Path | None = None,
    open_url: Callable[..., BinaryIO] | None = None,
) -> tuple[Path, Path]:
    """Download missing pinned assets and return the configured model and config paths."""
    config = config or PiperConfig.from_environment()
    pin_path = pin_path or _repo_root() / "packaging" / "pins" / "tts-model.json"
    pin = json.loads(pin_path.read_text(encoding="utf-8"))
    upstream = pin["upstream"].rstrip("/")
    revision = pin["revision"]

    destinations = {
        "model.onnx": config.model_path,
        "model.json": config.config_path,
    }
    for asset_name, destination in destinations.items():
        asset = pin["files"][asset_name]
        source_name = asset["path"]
        url = f"{upstream}/resolve/{revision}/{source_name}"
        print(f"Verifying/provisioning {destination}")
        downloaded = _download(
            url,
            destination,
            int(asset["size"]),
            str(asset["sha256"]),
            open_url=open_url,
        )
        print("Downloaded." if downloaded else "Already present and valid.")

    for asset_name, destination in destinations.items():
        asset = pin["files"][asset_name]
        _verify(destination, int(asset["size"]), str(asset["sha256"]))
    print(f"Piper TTS model is ready: {config.model_path} and {config.config_path}")
    return config.model_path, config.config_path


def main() -> int:
    try:
        provision()
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as exc:
        print(f"Piper TTS model setup failed: {exc}", file=sys.stderr)
        print(
            "Check your network connection and the configured model paths, then rerun "
            "`uv run python -m ai_tutor.tools.fetch_tts_model`.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
