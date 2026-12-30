"""Serves the built UI, so the window and the API share one origin in a packaged build (03 §1).

In development Vite serves the UI and proxies /api, and WEB_DIR is unset.
"""

import os
from collections.abc import Mapping
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope


class UiFiles(StaticFiles):
    """The built UI, with index.html checked again on every load.

    After an update (#149) the window would otherwise reuse the old index.html from its cache,
    which names the old version's scripts, and show the old screens on the new version. With
    no-cache the window asks each time and gets 304 when nothing changed. Files under assets/
    carry a hash of their content in their names, so they keep the usual caching.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if not path.replace("\\", "/").startswith("assets/"):
            response.headers["Cache-Control"] = "no-cache"
        return response


def mount_ui(app: FastAPI, environ: Mapping[str, str] = os.environ) -> None:
    """Mounts WEB_DIR at the root. Call it after every API route, so those still win."""
    value = environ.get("WEB_DIR")
    if not value:
        return
    web_dir = Path(value)
    if not (web_dir / "index.html").is_file():
        # A broken install: fail at start, where the launcher's log shows why.
        raise RuntimeError(f"WEB_DIR={web_dir} has no index.html; reinstall MITRA.")
    app.mount("/", UiFiles(directory=web_dir, html=True), name="ui")
