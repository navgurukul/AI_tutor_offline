"""Report backend runtime, dependency and offline STT model readiness."""

from __future__ import annotations

import importlib
import importlib.metadata
import sys

from ai_tutor.composition.build import build_speech_service


def main() -> int:
    failed = False
    print(f"Python: {sys.version.split()[0]} (required: 3.12.x)")
    if sys.version_info[:2] != (3, 12):
        failed = True
    for module, distribution in (
        ("fastapi", "fastapi"),
        ("uvicorn", "uvicorn"),
        ("numpy", "numpy"),
        ("sherpa_onnx", "sherpa-onnx"),
    ):
        try:
            importlib.import_module(module)
            version = importlib.metadata.version(distribution)
            print(f"{distribution}: {version}")
        except (ImportError, importlib.metadata.PackageNotFoundError) as exc:
            failed = True
            print(f"{distribution}: MISSING ({exc})")
    try:
        print(f"sherpa-onnx-core: {importlib.metadata.version('sherpa-onnx-core')}")
    except importlib.metadata.PackageNotFoundError as exc:
        failed = True
        print(f"sherpa-onnx-core: MISSING ({exc})")
    try:
        service = build_speech_service()
        if service is None:
            raise RuntimeError("No speech_to_text configuration in the selected profile")
        ready, hint = service.health()
        service.close()
        print(f"STT model: {service.model_id} {'ready' if ready else 'unavailable'}")
        if hint:
            print(f"STT detail: {hint}")
            failed = True
    except Exception as exc:
        print(f"STT configuration: ERROR ({exc})")
        failed = True
    if failed:
        print("Setup: use Python 3.12 and `uv sync --group dev`.")
        return 1
    print("Backend environment is ready for speech service startup.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
