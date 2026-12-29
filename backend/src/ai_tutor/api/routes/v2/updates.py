"""Device-wide update controls exposed only by the loopback tutor API."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/updates", tags=["updates"])


def _require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin or origin.rstrip("/").casefold() != str(request.base_url).rstrip("/").casefold():
        raise HTTPException(status_code=403, detail="Update controls accept requests only from the local MITRA app.")


class UpdatePreference(BaseModel):
    automatic_enabled: bool


def _preference_path() -> Path:
    configured = os.environ.get("AITUTOR_UPDATE_PREFERENCES_PATH")
    if configured:
        return Path(configured)
    return Path(os.environ.get("AITUTOR_DATA_DIR", Path.home())) / "config" / "update-preferences.json"


def _read_preference() -> bool:
    path = _preference_path()
    try:
        info = path.lstat()
        if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400 or not path.is_file():
            raise ValueError("update preference is not a regular file")
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return True
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"update preference cannot be read: {error}") from error
    if not isinstance(value, dict) or set(value) != {"schema", "automatic_enabled"} or value["schema"] != 1 or type(value["automatic_enabled"]) is not bool:
        raise ValueError("update preference is malformed")
    return value["automatic_enabled"]


def _write_preference(enabled: bool) -> None:
    path = _preference_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("update preference must not be a symlink")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump({"schema": 1, "automatic_enabled": enabled}, stream, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise ValueError("update preference became a symlink")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@router.get("")
async def get_update_preference() -> dict[str, object]:
    try:
        enabled = _read_preference()
    except ValueError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    return {"automatic_enabled": enabled}


@router.put("")
async def put_update_preference(body: UpdatePreference, request: Request) -> dict[str, bool]:
    _require_same_origin(request)
    try:
        _write_preference(body.automatic_enabled)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    return {"automatic_enabled": body.automatic_enabled}


async def _run_launcher_update_command(action: str) -> dict[str, object]:
    script = os.environ.get("AITUTOR_LAUNCHER_PATH")
    if not script:
        return {"status": "unavailable", "message": "Manual update controls require the packaged Windows launcher."}
    launcher = Path(script)
    if launcher.is_symlink() or not launcher.is_file():
        raise HTTPException(status_code=503, detail="Packaged launcher is unavailable.")
    command = [sys.executable, str(launcher), "--download-update" if action == "download" else "--check-update"]

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, capture_output=True, text=True, timeout=8 * 60 * 60,
                              check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    try:
        result = await asyncio.to_thread(run)
    except (OSError, subprocess.SubprocessError) as error:
        return {"status": "error", "message": f"Update action could not run: {error}"}
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        payload = {"status": "error", "message": (result.stderr or "Update action returned no result.")[-2000:]}
    if not isinstance(payload, dict):
        return {"status": "error", "message": "Update action returned a malformed result."}
    if result.returncode and payload.get("status") not in {"trust_not_configured", "up_to_date", "update_available", "downloaded", "already_verified"}:
        payload.setdefault("message", f"Update action exited with code {result.returncode}.")
    return payload


@router.post("/check")
async def check_updates(request: Request) -> dict[str, object]:
    _require_same_origin(request)
    return await _run_launcher_update_command("check")


@router.post("/download")
async def download_updates(request: Request) -> dict[str, object]:
    _require_same_origin(request)
    return await _run_launcher_update_command("download")
