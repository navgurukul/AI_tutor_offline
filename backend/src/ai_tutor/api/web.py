"""Serves the built UI, so the window and the API share one origin in a packaged build (03 §1).

In development Vite serves the UI and proxies /api, and WEB_DIR is unset.
"""

import os
from collections.abc import Mapping
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles


def mount_ui(app: FastAPI, environ: Mapping[str, str] = os.environ) -> None:
    """Mounts WEB_DIR at the root. Call it after every API route, so those still win."""
    value = environ.get("WEB_DIR")
    if not value:
        return
    web_dir = Path(value)
    if not (web_dir / "index.html").is_file():
        # A broken install: fail at start, where the launcher's log shows why.
        raise RuntimeError(f"WEB_DIR={web_dir} has no index.html; reinstall the AI Tutor.")
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="ui")
