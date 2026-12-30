"""Lists, and only when told removes, the old `telemetry.db` copies that laptops uploaded before their rows
went to Postgres (supabase/README.md, "Telemetry sync"). Run by a person, never by the app or a deploy.

It talks to the project's REST and Storage APIs with the service role key, read from the environment and
never stored:

    export SUPABASE_URL=https://<project-ref>.supabase.co
    export SUPABASE_SERVICE_ROLE_KEY=...        # Dashboard > Project Settings > API keys
    cd backend

    uv run python -m ai_tutor.tools.cleanup_legacy_telemetry              # dry run: only says what it would delete
    uv run python -m ai_tutor.tools.cleanup_legacy_telemetry --apply      # deletes, after asking
    uv run python -m ai_tutor.tools.cleanup_legacy_telemetry --include-zips

A laptop's `{device_id}/telemetry.db` is only listed when everything that makes it redundant holds:

* the laptop has synced rows, and every database it has synced is backfilled (`telemetry_sync_sources.
  backfilled_at`: its whole queue reached Postgres), and
* the file has not been written for `--min-age-days` (14), which shows that no laptop user on an old app
  still uploads it (one laptop shared by several Windows users has one folder, and old apps overwrite one
  file there).

`--include-zips` also lists that laptop's `export-*.zip` files (the Full exports). They are separate from
the rows and the app still uploads zips, so they are left alone unless asked for. `--device <id>` limits
the run to one laptop. Nothing here changes a row, a table or a function.
"""

import argparse
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

BUCKET = "telemetry"
LEGACY_FILE = "telemetry.db"
SOURCES = "telemetry_sync_sources"
DEFAULT_MIN_AGE_DAYS = 14


class CleanupError(RuntimeError):
    """Something the person running the script must fix; its message says what."""


@dataclass
class Candidate:
    name: str
    size: int | None
    updated_at: datetime | None


@dataclass
class Plan:
    device_id: str
    reason: str = ""  # why nothing is listed for this laptop; empty when it is eligible
    files: list[Candidate] = field(default_factory=list)


def client_from_env(url: str | None = None, key: str | None = None) -> httpx.Client:
    url = (url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
    key = key or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""
    if not url or not key:
        raise CleanupError(
            "Set SUPABASE_URL (https://<project-ref>.supabase.co) and "
            "SUPABASE_SERVICE_ROLE_KEY (Dashboard > Project Settings > API keys)."
        )
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):  # the legacy service_role JWT; new sb_secret_ keys need none
        headers["Authorization"] = f"Bearer {key}"
    return httpx.Client(base_url=url, headers=headers, timeout=60.0)


def _json(response: httpx.Response) -> Any:
    if response.status_code >= 400:
        raise CleanupError(f"{response.request.method} {response.request.url.path} answered {response.status_code}")
    return response.json() if response.content else None


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def sources(client: httpx.Client) -> dict[str, list[dict[str, Any]]]:
    rows = _json(client.get(f"/rest/v1/{SOURCES}", params={"select": "device_id,source_id,backfilled_at"}))
    by_device: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_device.setdefault(str(row["device_id"]), []).append(row)
    return by_device


def stored_files(client: httpx.Client, device_id: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = _json(client.post(
            f"/storage/v1/object/list/{BUCKET}",
            json={"prefix": device_id, "limit": 1000, "offset": offset, "sortBy": {"column": "name", "order": "asc"}},
        ))
        found += page
        if len(page) < 1000:
            return found
        offset += len(page)


def plan(
    client: httpx.Client, *, now: datetime | None = None, min_age_days: int = DEFAULT_MIN_AGE_DAYS,
    include_zips: bool = False, device: str | None = None,
) -> list[Plan]:
    now = now or datetime.now(UTC)
    plans: list[Plan] = []
    for device_id, rows in sorted(sources(client).items()):
        if device and device_id != device:
            continue
        result = Plan(device_id)
        plans.append(result)
        pending = [r for r in rows if not r.get("backfilled_at")]
        if pending:
            result.reason = f"{len(pending)} of its {len(rows)} database(s) are not backfilled yet"
            continue
        legacy = [f for f in stored_files(client, device_id) if f.get("name") == LEGACY_FILE]
        zips = [f for f in stored_files(client, device_id) if str(f.get("name", "")).startswith("export-")] if include_zips else []
        if legacy:
            written = _time(legacy[0].get("updated_at")) or _time(legacy[0].get("created_at"))
            if written is None or now - written < timedelta(days=min_age_days):
                result.reason = f"{LEGACY_FILE} was written less than {min_age_days} days ago (or its age is unknown): an old app may still upload it"
                continue
        for item in legacy + zips:
            size = (item.get("metadata") or {}).get("size")
            result.files.append(Candidate(item["name"], size if isinstance(size, int) else None,
                                          _time(item.get("updated_at"))))
        if not result.files:
            result.reason = "nothing to delete"
    return plans


def delete(client: httpx.Client, plans: Sequence[Plan]) -> int:
    deleted = 0
    for item in plans:
        if item.reason or not item.files:
            continue
        paths = [f"{item.device_id}/{f.name}" for f in item.files]
        _json(client.request("DELETE", f"/storage/v1/object/{BUCKET}", json={"prefixes": paths}))
        deleted += len(paths)
    return deleted


def report(plans: Sequence[Plan], *, apply: bool) -> str:
    lines = []
    for item in plans:
        if item.reason:
            lines.append(f"skip   {item.device_id}: {item.reason}")
        for f in item.files:
            size = f"{f.size} bytes" if f.size is not None else "size unknown"
            lines.append(f"{'delete' if apply else 'would delete'}  {item.device_id}/{f.name} ({size})")
    return "\n".join(lines) or "no laptop has synced rows yet: nothing to do"


def main(argv: Sequence[str] | None = None, client: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--apply", action="store_true", help="delete what is listed (without it: a dry run)")
    parser.add_argument("--yes", action="store_true", help="with --apply: do not ask first")
    parser.add_argument("--include-zips", action="store_true", help="also the Full export zips")
    parser.add_argument("--min-age-days", type=int, default=DEFAULT_MIN_AGE_DAYS)
    parser.add_argument("--device", help="only this laptop's device_id")
    args = parser.parse_args(argv)
    try:
        client = client or client_from_env()
        plans = plan(client, min_age_days=args.min_age_days, include_zips=args.include_zips, device=args.device)
        print(report(plans, apply=args.apply))
        wanted = sum(len(p.files) for p in plans if not p.reason)
        if not args.apply:
            print(f"dry run: nothing was deleted ({wanted} file(s) would be). Run again with --apply to delete.")
            return 0
        if wanted and not args.yes and input(f"Delete {wanted} file(s) from the {BUCKET} bucket? Type yes: ").strip() != "yes":
            print("nothing was deleted")
            return 1
        print(f"deleted {delete(client, plans)} file(s)")
        return 0
    except CleanupError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
