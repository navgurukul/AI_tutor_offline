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


URL_VARIABLE = "AITUTOR_SYNC_URL"
SYNC_TOKEN_VARIABLE = "AITUTOR_SYNC_TOKEN"
PARTIAL = "set both AITUTOR_SYNC_URL and AITUTOR_SYNC_TOKEN, or neither"


def resolve(
    sync_url: str, tutor_db: Path, *, packaged: bool, environ: Mapping[str, str] = os.environ,
) -> tuple[Endpoint | None, str]:
    """(endpoint, reason it is missing). Outside an installed app, AITUTOR_SYNC_URL and
    AITUTOR_SYNC_TOKEN (both, or neither) name a test project; they are ignored when installed.
    With only one of them set there is no sync, and the chat token is never sent to that URL."""
    if not packaged:
        own_url, own_token = environ.get(URL_VARIABLE, "").strip(), environ.get(SYNC_TOKEN_VARIABLE, "").strip()
        if own_url and own_token:
            return Endpoint(f"{functions_url(own_url)}/{FUNCTION}", own_token), ""
        if own_url or own_token:
            return None, PARTIAL
    online = _online_json(tutor_db)
    gateway = (sync_url if not packaged and sync_url else "") or environ.get(GATEWAY_VARIABLE, "") or str(online.get("gateway") or "")
    token = environ.get(TOKEN_VARIABLE, "") or str(online.get("token") or "")
    if not gateway:
        return None, "no Supabase functions URL: this build has no online gateway configured"
    if not token:
        return None, "this laptop is not enrolled yet (no token): the data stays here until it is"
    return Endpoint(f"{functions_url(gateway)}/{FUNCTION}", token), ""
