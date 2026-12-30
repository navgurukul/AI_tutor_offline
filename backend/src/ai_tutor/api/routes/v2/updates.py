"""MITRA's self-update, as the profile picker sees it (#149): GET /api/v2/updates and
POST /api/v2/updates/apply.

The launcher's updater does the work and writes `<data>/updates/status.json`; this only reads it.
When it says `ready` (the new version is downloaded, checked and staged), the picker offers
Update now, which writes `<data>/updates/apply.json`. The updater sees that file, closes MITRA
and starts it again on the new version.

`<data>` is the launcher's data folder: AITUTOR_DATA_DIR, else the folder above the one tutor.db
is in (the launcher puts it in `<data>/data/`). A status whose version is not newer than the one
running is idle: that version is already installed.
"""

import json
import logging
import os
import re
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ai_tutor.common.errors import TutorError
from ai_tutor.composition.build import tutor_db_path

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/updates", tags=["system"])

UpdateState = Literal["idle", "checking", "downloading", "ready", "failed"]
STATES: frozenset[str] = frozenset(UpdateState.__args__)  # type: ignore[attr-defined]
VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
IDLE = {"state": "idle", "version": None}
# The hosts a packaged build listens on, as serve.py's LOOPBACK (importing it here would loop).
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class UpdateStatus(BaseModel):
    state: UpdateState
    version: str | None


def updates_dir() -> Path:
    data = os.environ.get("AITUTOR_DATA_DIR")
    return (Path(data) if data else tutor_db_path().parent.parent) / "updates"


def running_version() -> str:
    """The version of MITRA running now, without a build suffix: 1.0.0."""
    try:
        return metadata.version("ai-tutor-backend").split("+")[0]
    except metadata.PackageNotFoundError:
        return "0"


def _parse(version: str) -> tuple[int, ...] | None:
    match = VERSION.match(version)
    return tuple(int(part) for part in match.groups()) if match else None


def read_status() -> UpdateStatus:
    """What status.json says; idle when it is missing, cannot be read, or names a version that is
    not newer than the running one."""
    path = updates_dir() / "status.json"
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return UpdateStatus(**IDLE)
    except (OSError, ValueError) as error:
        logger.warning("Could not read %s: %s", path, error)
        return UpdateStatus(**IDLE)
    state = body.get("state") if isinstance(body, dict) else None
    if not isinstance(state, str) or state not in STATES:
        logger.warning("%s has no known state", path)
        return UpdateStatus(**IDLE)
    version = body.get("version")
    if not isinstance(version, str):
        return UpdateStatus(state=state, version=None)  # type: ignore[arg-type]
    running, offered = _parse(running_version()), _parse(version)
    if running is not None and (offered is None or offered <= running):
        return UpdateStatus(**IDLE)
    return UpdateStatus(state=state, version=version)  # type: ignore[arg-type]


def _require_same_origin(request: Request) -> None:
    """Only the MITRA window, which the API itself serves on loopback, may restart the app. The
    host check stops a page whose own name was pointed at 127.0.0.1 (DNS rebinding), which
    would otherwise be "same origin"."""
    origin = request.headers.get("origin")
    if (request.url.hostname not in LOOPBACK or not origin
            or origin.rstrip("/").casefold() != str(request.base_url).rstrip("/").casefold()):
        raise TutorError(
            "CROSS_SITE_REJECTED",
            "Updates can only be started from the MITRA app.",
            status=403,
            title="Not allowed",
        )


def _write_atomically(path: Path, body: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(body) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@router.get("", operation_id="getUpdateStatus")
async def get_update_status() -> UpdateStatus:
    return read_status()


@router.post("/apply", operation_id="applyUpdate", status_code=202)
async def apply_update(request: Request) -> UpdateStatus:
    """Asks the updater to restart MITRA on the version it has ready."""
    _require_same_origin(request)
    status = read_status()
    if status.state != "ready":
        raise TutorError(
            "UPDATE_NOT_READY",
            "There is no new version of MITRA ready to install.",
            status=409,
            title="No update ready",
        )
    requested_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    _write_atomically(updates_dir() / "apply.json", {"requested_at": requested_at})
    logger.info("Update to %s requested", status.version)
    return status
