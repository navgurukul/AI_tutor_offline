"""Explicit provisioning command for the pinned Piper TTS voice model."""

from __future__ import annotations

import json
import sys
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from ai_tutor.speech.providers.piper import PiperConfig
from ai_tutor.tools.model_assets import download_asset, verify_asset


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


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
        "model.onnx.json": config.config_path,
    }
    for asset_name, destination in destinations.items():
        asset = pin["files"][asset_name]
        source_name = asset["path"]
        url = f"{upstream}/resolve/{revision}/{source_name}"
        print(f"Verifying/provisioning {destination}")
        downloaded = download_asset(
            url,
            destination,
            int(asset["size"]),
            str(asset["sha256"]),
            open_url=open_url,
        )
        print("Downloaded." if downloaded else "Already present and valid.")

    for asset_name, destination in destinations.items():
        asset = pin["files"][asset_name]
        verify_asset(destination, int(asset["size"]), str(asset["sha256"]))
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
