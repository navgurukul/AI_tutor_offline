"""The app's Online/Offline switch: GET /api/v2/online, PUT /api/v2/online.

`enabled` is the switch: off, the laptop's model (Ollama) answers every question and the online
one (DeepSeek) is never asked. `online` is whether the next question will be answered online:
the switch is on, the online model is set up, and it is not paused after a failure. It cannot
tell whether the internet is up until a question tries, so the app also checks the browser's
own network state. `switchable` is False when the profile has no online model at all.

The switch is kept for the whole laptop in online-switch.json beside tutor.db, so it survives
closing the AI Tutor; it starts on.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from ai_tutor.api.deps import AllServices
from ai_tutor.composition import Services
from ai_tutor.composition.build import tutor_db_path

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"])

SWITCH_FILE = "online-switch.json"


class OnlineStatus(BaseModel):
    switchable: bool
    enabled: bool
    online: bool


class OnlineSwitch(BaseModel):
    enabled: bool


@router.get("/online", operation_id="getOnlineStatus")
async def get_online(services: AllServices) -> OnlineStatus:
    return await _status(services)


@router.put("/online", operation_id="setOnlineSwitch")
async def set_online(body: OnlineSwitch, services: AllServices) -> OnlineStatus:
    """Switches online answers on or off for this laptop, and keeps the choice."""
    model = _switchable(services)
    if model is not None:
        model.set_online_enabled(body.enabled)
        _save(body.enabled)
    return await _status(services)


def restore_online_switch(services: Services) -> None:
    """Applies the switch kept from the last run. Called once the services are built."""
    model = _switchable(services)
    enabled = _load()
    if model is not None and enabled is not None:
        model.set_online_enabled(enabled)


async def _status(services: Services) -> OnlineStatus:
    model = _switchable(services)
    return OnlineStatus(
        switchable=model is not None,
        enabled=model.online_enabled if model is not None else False,
        online=await services.chat_model.online_ready(),
    )


def _switchable(services: Services) -> Any:
    """The chat model when it has an online model to switch (a hybrid model), else None."""
    model = services.chat_model
    return model if callable(getattr(model, "set_online_enabled", None)) else None


def _path() -> Path:
    override = os.environ.get("AITUTOR_ONLINE_SWITCH_PATH")
    return Path(override) if override else tutor_db_path().parent / SWITCH_FILE


def _load() -> bool | None:
    try:
        value = json.loads(_path().read_text(encoding="utf-8")).get("enabled")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, bool) else None


def _save(enabled: bool) -> None:
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"enabled": enabled}) + "\n", encoding="utf-8")
    except OSError as error:
        # Still switched for this run; the next start begins from the last saved choice.
        logger.warning("Could not save the online switch to %s: %s", path, error)
