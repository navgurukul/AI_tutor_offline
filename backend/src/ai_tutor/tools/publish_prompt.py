"""Publishes the online (DeepSeek) prompt to the gateway's database, and switches or rolls back
the version laptops get (supabase/README.md, "Online prompt"). Run by a person, never by the app.

It talks to the project's REST API with the service role key, read from the environment and
never stored:

    export SUPABASE_URL=https://<project-ref>.supabase.co
    export SUPABASE_SERVICE_ROLE_KEY=...        # Dashboard > Project Settings > API keys
    cd backend

    uv run python -m ai_tutor.tools.publish_prompt status
    uv run python -m ai_tutor.tools.publish_prompt publish deepseek-v2 --notes "..."  # adds it
    uv run python -m ai_tutor.tools.publish_prompt publish deepseek-v2 --notes "..." --activate
    uv run python -m ai_tutor.tools.publish_prompt activate deepseek-v2 1   # live, or roll back
    uv run python -m ai_tutor.tools.publish_prompt off deepseek-v2          # bundled prompt again

Each version belongs to a channel (#79): `dev`, stored by a developer to try a change, or `prod`,
which laptops get unless they ask for dev. `publish` and `off` take --channel (default prod);
`activate` uses the version's own channel.

`publish` reads backend/src/ai_tutor/tutor/templates/<set>/ through the app's own loader and
checks, and adds it as the next version. When the channel's newest version already holds the
same text, it adds nothing (and with --activate makes that one live). An older version with the
same text is not reused: going back to an earlier wording adds it again as the next version, so
a release that asks for its own version never gets a newer one. Add --dry-run to any command to
see what it would do without changing anything.
"""

import argparse
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from ai_tutor.common.profile import ProfileError
from ai_tutor.tutor.prompts import PromptParts, TemplateSet
from ai_tutor.tutor.remote_prompts import PROMPT_CONTRACT, PromptRejected, check_buildable

VERSIONS = "tutor_prompt_versions"
ACTIVE = "tutor_prompt_active"
CHANNELS = ("dev", "prod")
DEFAULT_CHANNEL = "prod"


class PublishError(RuntimeError):
    """Something the person running the script must fix; its message says what."""


@dataclass(frozen=True)
class Gateway:
    """The tutor_prompt_* tables through the project's REST API (PostgREST)."""

    client: httpx.Client

    @classmethod
    def from_env(cls, url: str | None = None, key: str | None = None) -> "Gateway":
        url = (url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
        key = key or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""
        if not url or not key:
            raise PublishError(
                "Set SUPABASE_URL (https://<project-ref>.supabase.co) and "
                "SUPABASE_SERVICE_ROLE_KEY (Dashboard > Project Settings > API keys)."
            )
        headers = {"apikey": key, "Content-Type": "application/json"}
        if key.startswith("eyJ"):  # the legacy service_role JWT; new sb_secret_ keys need none
            headers["Authorization"] = f"Bearer {key}"
        return cls(httpx.Client(base_url=f"{url}/rest/v1/", headers=headers, timeout=30.0))

    def versions(self, template_set: str | None = None) -> list[dict[str, Any]]:
        params = {
            "select": "template_set,version,contract,channel,sha256,notes,created_at",
            "order": "template_set.asc,version.asc",
        }
        if template_set:
            params["template_set"] = f"eq.{template_set}"
        rows: list[dict[str, Any]] = self._json(self.client.get(VERSIONS, params=params))
        return rows

    def active(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self._json(
            self.client.get(ACTIVE, params={"select": "*", "order": "template_set.asc"})
        )
        return rows

    def insert_version(self, row: dict[str, Any]) -> None:
        self._json(self.client.post(VERSIONS, json=row, headers={"Prefer": "return=minimal"}))

    def set_active(self, template_set: str, contract: int, version: int, channel: str) -> None:
        self._json(self.client.post(
            ACTIVE,
            params={"on_conflict": "template_set,contract,channel"},
            json={
                "template_set": template_set, "contract": contract, "channel": channel,
                "version": version,
            },
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        ))

    def clear_active(self, template_set: str, contract: int, channel: str) -> None:
        self._json(self.client.delete(
            ACTIVE,
            params={
                "template_set": f"eq.{template_set}", "contract": f"eq.{contract}",
                "channel": f"eq.{channel}",
            },
            headers={"Prefer": "return=minimal"},
        ))

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        if response.status_code >= 400:
            try:
                detail = response.json().get("message") or response.text
            except ValueError:
                detail = response.text
            hint = ""
            if response.status_code in (401, 403):
                hint = " (is SUPABASE_SERVICE_ROLE_KEY the service role / secret key?)"
            elif response.status_code == 404:
                hint = " (has migrations/20261208120000_tutor_prompts.sql been run?)"
            elif "channel" in str(detail):
                hint = " (has migrations/20261214120000_tutor_prompt_channels.sql been run?)"
            raise PublishError(f"Supabase said {response.status_code}: {detail}{hint}")
        return response.json() if response.content else None


def bundled_parts(template_set: str) -> PromptParts:
    """The set's text as the app would use it; refuses one the app would not."""
    bundled = TemplateSet.load(template_set)
    if not bundled.interactions:
        raise PublishError(f"{template_set!r} has no modules.txt: only a modular set goes online")
    check_buildable(bundled)
    return PromptParts.read(template_set)


def publish(
    gateway: Gateway,
    template_set: str,
    *,
    notes: str,
    activate: bool,
    contract: int = PROMPT_CONTRACT,
    channel: str = DEFAULT_CHANNEL,
    dry_run: bool = False,
) -> str:
    _check_channel(channel)
    parts = bundled_parts(template_set)
    sha = parts.sha256()
    stored = gateway.versions(template_set)
    # Only the channel's newest version is reused. An older one with the same text is not: when
    # the wording goes back to it (v1 A, v3 B live, then A again), a release that asked for v1
    # would get v3, the wording just reverted (review of #100). The text is added again instead.
    on_channel = [
        row for row in stored if row["contract"] == contract and _channel(row) == channel
    ]
    newest = max(on_channel, key=lambda row: row["version"], default=None)
    if newest is not None and newest["sha256"] == sha:
        version = newest["version"]
        message = (
            f"{template_set}: this text is already {channel} version {version}; nothing added."
        )
    else:
        # One numbering for both channels, so a version number always names one row.
        version = max((row["version"] for row in stored), default=0) + 1
        message = (
            f"{template_set}: added {channel} version {version} (contract {contract}, "
            f"sha {sha[:12]})."
        )
        if not dry_run:
            gateway.insert_version({
                "template_set": template_set,
                "version": version,
                "contract": contract,
                "channel": channel,
                **parts.as_json(),
                "sha256": sha,
                "notes": notes,
            })
    if activate:
        message += " " + _activate(
            gateway, template_set, contract, version, channel, dry_run=dry_run
        )
    else:
        message += f" Not live yet: run `activate {template_set} {version}` to make it live."
    return ("[dry run] " if dry_run else "") + message


def activate(
    gateway: Gateway, template_set: str, version: int, *, dry_run: bool = False
) -> str:
    rows = [row for row in gateway.versions(template_set) if row["version"] == version]
    if not rows:
        raise PublishError(f"{template_set} has no version {version}; see `status`.")
    contract = int(rows[0]["contract"])
    return ("[dry run] " if dry_run else "") + _activate(
        gateway, template_set, contract, version, _channel(rows[0]), dry_run=dry_run
    )


def _activate(
    gateway: Gateway, template_set: str, contract: int, version: int, channel: str,
    *, dry_run: bool,
) -> str:
    if not dry_run:
        gateway.set_active(template_set, contract, version, channel)
    return (
        f"Version {version} is live on {channel} for contract {contract}: laptops on {channel} "
        "get it at their next check (at start, and every 6 hours)."
    )


def off(
    gateway: Gateway, template_set: str, contract: int, channel: str = DEFAULT_CHANNEL,
    *, dry_run: bool = False,
) -> str:
    _check_channel(channel)
    if not dry_run:
        gateway.clear_active(template_set, contract, channel)
    return ("[dry run] " if dry_run else "") + (
        f"No live {channel} version of {template_set} for contract {contract}: laptops on "
        f"{channel} use the prompt bundled in their app."
    )


def status(gateway: Gateway) -> str:
    live = {
        (row["template_set"], row["contract"], _channel(row)): row["version"]
        for row in gateway.active()
    }
    lines = ["set           version  contract  channel  live  sha256        created     notes"]
    for row in gateway.versions():
        is_live = live.get((row["template_set"], row["contract"], _channel(row))) == row["version"]
        lines.append(
            f"{row['template_set']:<13} {row['version']:>7}  {row['contract']:>8}  "
            f"{_channel(row):<7}  {'yes' if is_live else '':<4}  {row['sha256'][:12]}  "
            f"{str(row['created_at'])[:10]}  {row['notes']}"
        )
    if len(lines) == 1:
        lines.append("(no versions yet: laptops use the prompt bundled in their app)")
    return "\n".join(lines)


def _channel(row: dict[str, Any]) -> str:
    """A row's channel; rows read before the channels migration have none, and are prod."""
    return str(row.get("channel") or "prod")


def _check_channel(channel: str) -> None:
    if channel not in CHANNELS:
        raise PublishError(f"channel: expected dev or prod, not {channel!r}")


def main(argv: Sequence[str] | None = None, gateway: Gateway | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--dry-run", action="store_true", help="show what it would do")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="list the versions and which one is live")
    pub = commands.add_parser("publish", help="add the template folder as the next version")
    pub.add_argument("template_set")
    pub.add_argument("--notes", required=True, help="what changed, kept with the version")
    pub.add_argument("--activate", action="store_true", help="also make it live")
    pub.add_argument("--contract", type=int, default=PROMPT_CONTRACT)
    pub.add_argument("--channel", choices=CHANNELS, default=DEFAULT_CHANNEL)
    act = commands.add_parser("activate", help="make a stored version live (or roll back)")
    act.add_argument("template_set")
    act.add_argument("version", type=int)
    stop = commands.add_parser("off", help="no live version: laptops use their bundled prompt")
    stop.add_argument("template_set")
    stop.add_argument("--contract", type=int, default=PROMPT_CONTRACT)
    stop.add_argument("--channel", choices=CHANNELS, default=DEFAULT_CHANNEL)
    args = parser.parse_args(argv)

    try:
        gateway = gateway or Gateway.from_env()
        if args.command == "status":
            print(status(gateway))
        elif args.command == "publish":
            print(publish(
                gateway, args.template_set, notes=args.notes, activate=args.activate,
                contract=args.contract, channel=args.channel, dry_run=args.dry_run,
            ))
        elif args.command == "activate":
            print(activate(gateway, args.template_set, args.version, dry_run=args.dry_run))
        else:
            print(off(
                gateway, args.template_set, args.contract, args.channel, dry_run=args.dry_run
            ))
    except (PublishError, ProfileError, PromptRejected, OSError, httpx.HTTPError) as error:
        print(f"Not done: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
