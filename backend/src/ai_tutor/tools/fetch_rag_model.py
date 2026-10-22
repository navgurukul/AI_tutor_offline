"""Explicit provisioning of the pinned E5 ONNX model; runtime remains offline-only."""

import json
import sys
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from ai_tutor.common.errors import EmbeddingModelUnavailable
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.e5 import E5Embedding
from ai_tutor.tools.model_assets import download_asset, verify_asset


def provision(
    model_path: Path | None = None,
    *,
    pin_path: Path | None = None,
    open_url: Callable[..., BinaryIO] | None = None,
) -> Path:
    """Install and verify all three runtime assets, reusing already verified files."""
    model_path = model_path if model_path is not None else RagSettings.from_env().model_path
    pin_path = pin_path or (
        Path(__file__).resolve().parents[4] / "packaging" / "pins" / "rag-e5-model.json"
    )
    pin = json.loads(pin_path.read_text(encoding="utf-8"))
    upstream = pin["upstream"].rstrip("/")
    revision = pin["revision"]
    filenames = ("config.json", "tokenizer.json", "model.onnx")
    for filename in filenames:
        asset = pin["files"][filename]
        destination = model_path / filename
        print(f"Verifying/provisioning {destination}", flush=True)
        downloaded = download_asset(
            f"{upstream}/resolve/{revision}/{asset['path']}",
            destination,
            int(asset["size"]),
            str(asset["sha256"]),
            open_url=open_url,
        )
        print("Downloaded." if downloaded else "Already present and valid.")

    for filename in filenames:
        asset = pin["files"][filename]
        verify_asset(model_path / filename, int(asset["size"]), str(asset["sha256"]))
    return model_path


def main() -> int:
    try:
        model_path = provision()
        print("Checking local ONNX inference on CPU...", flush=True)
        E5Embedding(model_path).warm()
    except (
        OSError, ValueError, KeyError, TypeError, urllib.error.URLError,
        EmbeddingModelUnavailable,
    ) as exc:
        print(f"E5 RAG model setup failed: {exc}", file=sys.stderr)
        print(
            "Check your network connection and AITUTOR_EMBEDDING_MODEL_PATH, then rerun "
            "`uv run python -m ai_tutor.tools.fetch_rag_model`.",
            file=sys.stderr,
        )
        return 1
    print(f"E5 ONNX model is ready for offline use: {model_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
