"""Where to sync to and as whom: the existing enrollment's token and the functions URL.

The online model's gateway is `<functions URL>/tutor-llm` and the laptop's token for it is
`AITUTOR_LLM_API_KEY`; the launcher also keeps both in `config/online.json` beside `data/`, which
is read when the environment has none (a laptop registered after the backend started). The sync
function lives at `<functions URL>/telemetry-sync`. Nothing is built into the app: an unenrolled
laptop keeps its data and tries again.
"""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

GATEWAY_VARIABLE = "AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL"
TOKEN_VARIABLE = "AITUTOR_LLM_API_KEY"
FUNCTION = "telemetry-sync"
LLM_FUNCTION = "tutor-llm"


@dataclass(frozen=True)
class Endpoint:
    url: str
    token: str = ""


def functions_url(gateway: str) -> str:
    base = gateway.strip().rstrip("/")
    return base.removesuffix("/" + LLM_FUNCTION) if base.endswith("/" + LLM_FUNCTION) else base


def _online_json(tutor_db: Path) -> Mapping[str, object]:
    try:
        data = json.loads((tutor_db.parent.parent / "config" / "online.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def resolve(
    sync_url: str, tutor_db: Path, *, packaged: bool, environ: Mapping[str, str] = os.environ,
) -> tuple[Endpoint | None, str]:
    """(endpoint, reason it is missing). `sync_url` is honoured only outside an installed app."""
    online = _online_json(tutor_db)
    gateway = (sync_url if not packaged and sync_url else "") or environ.get(GATEWAY_VARIABLE, "") or str(online.get("gateway") or "")
    token = environ.get(TOKEN_VARIABLE, "") or str(online.get("token") or "")
    if not gateway:
        return None, "no Supabase functions URL: this build has no online gateway configured"
    if not token:
        return None, "this laptop is not enrolled yet (no token): the data stays here until it is"
    return Endpoint(f"{functions_url(gateway)}/{FUNCTION}", token), ""
