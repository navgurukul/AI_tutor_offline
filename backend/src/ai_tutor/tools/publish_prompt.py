"""Publishes a prompt to the gateway's database, and switches or rolls back the version laptops
get (supabase/README.md, "Online prompt" and "Offline prompt"): the online one (deepseek-v2) or
the offline one (poc-v1), each its own template set. Run by a person, never by the app.

It talks to the project's REST API with the service role key, read from the environment and
never stored:

    export SUPABASE_URL=https://<project-ref>.supabase.co
    export SUPABASE_SERVICE_ROLE_KEY=...        # Dashboard > Project Settings > API keys
    cd backend

    uv run python -m ai_tutor.tools.publish_prompt status   # is templates/ the live dev text?
    uv run python -m ai_tutor.tools.publish_prompt publish deepseek-v2 --notes "..." --activate
    uv run python -m ai_tutor.tools.publish_prompt activate deepseek-v2 1   # live, or roll back
    uv run python -m ai_tutor.tools.publish_prompt off deepseek-v2          # bundled prompt again
    uv run python -m ai_tutor.tools.publish_prompt publish poc-v1 --notes "..." --activate  # offline

Each version belongs to a channel (#79). `dev` is a developer's: `publish` and `off` use it
unless told --channel prod, and a developer's checkout asks for it. `prod` is what installed apps
get, and is stored by GitHub Actions when a release is tagged (`release`, below); by hand it
needs --allow-prod, for an urgent roll back. `activate` uses the version's own channel.

Is the prompt in this checkout the live dev text? `check` answers with a laptop's gateway token
(tut_..., from tutor-enroll) instead of the service role key, as laptops fetch it:

    export SUPABASE_URL=https://<project-ref>.supabase.co
    export AITUTOR_GATEWAY_TOKEN=tut_...
    uv run python -m ai_tutor.tools.publish_prompt check     # exit 3: publish needed

`publish` reads backend/src/ai_tutor/tutor/templates/<set>/ through the app's own loader and
checks, and adds it as the next version. When the channel's newest version already holds the
same text, it adds nothing (and with --activate makes that one live). An older version with the
same text is not reused: going back to an earlier wording adds it again as the next version, so
a release that asks for its own version never gets a newer one. Add --dry-run to any command to
see what it would do without changing anything.

`release` is for GitHub Actions on a release tag (.github/workflows/installers.yml): it asks the
gateway's tutor-prompt-publish function to store this checkout's text as a prod version, not
live, copied from the dev version that holds the same text. It needs PROMPT_PUBLISH_SECRET, not
the service role key, and prints the prod version the installer is built with.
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
from ai_tutor.tutor.remote_prompts import (
    PROMPT_CONTRACT,
    PromptRejected,
    check_buildable,
    prompt_url,
)

VERSIONS = "tutor_prompt_versions"
ACTIVE = "tutor_prompt_active"
CHANNELS = ("dev", "prod")
DEFAULT_CHANNEL = "dev"
PUBLISH_NEEDED = 3  # check's and status's exit code when the live dev text is not the folder's
COMPARED_WITH = "Compared with templates/ in this checkout: pull the latest dev first."
PUBLISH_SECRET = "PROMPT_PUBLISH_SECRET"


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
    """The set's text as the app would use it; refuses one the app would not. A single-file set
    (poc-v1, the offline prompt) is stored as its one system part (PromptParts.read)."""
    bundled = TemplateSet.load(template_set)
    check_buildable(bundled)
    parts = PromptParts.read(template_set)
    # What a laptop builds from the stored copy must be the prompt it bundles.
    if TemplateSet.from_stored(template_set, parts, modular=bundled.modular) != bundled:
        raise PublishError(f"{template_set!r}: its stored form would not give the same prompt")
    return parts


def publish(
    gateway: Gateway,
    template_set: str,
    *,
    notes: str,
    activate: bool,
    contract: int = PROMPT_CONTRACT,
    channel: str = DEFAULT_CHANNEL,
    dry_run: bool = False,
    allow_prod: bool = False,
) -> str:
    _check_channel(channel)
    _check_prod(channel, allow_prod)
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
    gateway: Gateway, template_set: str, version: int, *, dry_run: bool = False,
    allow_prod: bool = False,
) -> str:
    rows = [row for row in gateway.versions(template_set) if row["version"] == version]
    if not rows:
        raise PublishError(f"{template_set} has no version {version}; see `status`.")
    _check_prod(_channel(rows[0]), allow_prod)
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
    *, dry_run: bool = False, allow_prod: bool = False,
) -> str:
    _check_channel(channel)
    _check_prod(channel, allow_prod)
    if not dry_run:
        gateway.clear_active(template_set, contract, channel)
    return ("[dry run] " if dry_run else "") + (
        f"No live {channel} version of {template_set} for contract {contract}: laptops on "
        f"{channel} use the prompt bundled in their app."
    )


def status(gateway: Gateway) -> str:
    """The verdict for each set live on dev for this app's contract, then every stored version."""
    return status_report(gateway)[0]


def status_report(gateway: Gateway) -> tuple[str, bool]:
    """status()'s text, and whether the live dev text is behind templates/ in this checkout."""
    active = gateway.active()
    live = {
        (row["template_set"], row["contract"], _channel(row)): row["version"] for row in active
    }
    rows = gateway.versions()
    shas = {(r["template_set"], r["version"]): r["sha256"] for r in rows}
    sets = sorted({r["template_set"] for r in rows if r["contract"] == PROMPT_CONTRACT})
    verdicts = [
        verdict(name, live.get((name, PROMPT_CONTRACT, "dev")),
                shas.get((name, live.get((name, PROMPT_CONTRACT, "dev")) or 0)))
        for name in sets
    ]
    lines = [v.text for v in verdicts] or [
        "NOTHING STORED: laptops use the prompt bundled in their app. Nothing to compare."
    ]
    for name in sets:
        prod = live.get((name, PROMPT_CONTRACT, "prod"))
        lines.append(
            f"  prod: live v{prod}." if prod is not None
            else "  prod: nothing live; installed apps use the prompt bundled in them."
        )
    lines += ["", "Versions in the gateway:"]
    lines.append("set           version  contract  channel  live  sha256        created     notes")
    for row in rows:
        is_live = live.get((row["template_set"], row["contract"], _channel(row))) == row["version"]
        lines.append(
            f"{row['template_set']:<13} {row['version']:>7}  {row['contract']:>8}  "
            f"{_channel(row):<7}  {'yes' if is_live else '':<4}  {row['sha256'][:12]}  "
            f"{str(row['created_at'])[:10]}  {row['notes']}"
        )
    if not rows:
        lines.append("(no versions yet)")
    return "\n".join(lines), any(v.publish_needed for v in verdicts)


@dataclass(frozen=True)
class Verdict:
    text: str
    publish_needed: bool
    asked: str = ""  # check(): which gateway it asked


def verdict(template_set: str, version: int | None, live_sha: str | None) -> Verdict:
    """Whether templates/<set>/ in this checkout is the live dev text (#79). A change to the
    folder is tried on dev before it is merged: until then the dev version is behind."""
    publish = (
        f"  Run: uv run python -m ai_tutor.tools.publish_prompt publish {template_set} "
        '--notes "what changed" --activate\n'
        "  (needs SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY; --dry-run shows what it would do)"
    )
    try:
        folder = PromptParts.read(template_set).sha256()
    except OSError:
        return Verdict(
            f"NOT CHECKED: templates/{template_set} is not in this checkout "
            f"(live dev is {'v' + str(version) if version else 'none'}).",
            False,
        )
    if version is None:
        return Verdict(
            f"PUBLISH NEEDED: no dev version of {template_set} is live, so this code's online "
            f"prompt can't be tried through the gateway.\n{publish}",
            True,
        )
    if folder == live_sha:
        return Verdict(
            f"UP TO DATE: the online prompt ({template_set}) in this code is live dev "
            f"v{version}. Nothing to publish.",
            False,
        )
    return Verdict(
        f"PUBLISH NEEDED: templates/{template_set} differs from live dev v{version}, so a "
        f"checkout through the gateway still gets v{version}.\n{publish}",
        True,
    )


def check(
    template_set: str,
    *,
    url: str | None = None,
    token: str | None = None,
    client: httpx.Client | None = None,
) -> Verdict:
    """The verdict from the gateway's tutor-prompt function for dev, with a laptop's own gateway
    token, as a developer's checkout fetches it: no service role key needed just to look."""
    asked = "the gateway given"
    if not (url and token):
        url, token, asked = _gateway_access()
    client = client or httpx.Client(timeout=30.0)
    try:
        response = client.get(
            url,
            params={"set": template_set, "contract": str(PROMPT_CONTRACT), "channel": "dev"},
            headers={"Authorization": f"Bearer {token}"},
        )
    except httpx.HTTPError as error:
        reason = type(error).__name__
        raise PublishError(f"Could not reach the gateway ({reason}): {url}") from error
    if response.status_code == 401:
        raise PublishError(
            "The gateway refused the token: AITUTOR_GATEWAY_TOKEN must be a laptop's gateway "
            "token (tut_...) from tutor-enroll for this project, not a DeepSeek key."
        )
    if response.status_code >= 400:
        raise PublishError(f"The gateway said {response.status_code}: {response.text[:200]}")
    body = response.json()
    found = verdict(template_set, body.get("version"), body.get("sha256"))
    return Verdict(found.text, found.publish_needed, asked)


def release(
    template_set: str,
    *,
    notes: str,
    url: str | None = None,
    secret: str | None = None,
    client: httpx.Client | None = None,
    dry_run: bool = False,
) -> tuple[int | None, str]:
    """Stores this checkout's text of `template_set` as a prod version, not live, through the
    gateway's tutor-prompt-publish function (#79): the prod version a release installer is built
    with, and what happened. The function copies the dev version with the same text, so a text
    nobody published to dev is refused. A dry run sends nothing and has no version."""
    sha = bundled_parts(template_set).sha256()
    url = url or _publish_endpoint()
    secret = secret or os.environ.get(PUBLISH_SECRET)
    if not url:
        raise PublishError(
            "No gateway to publish to: set AITUTOR_LLM_GATEWAY "
            "(https://<ref>.supabase.co/functions/v1) or SUPABASE_URL."
        )
    if dry_run:
        return None, (
            f"[dry run] {template_set}: would ask {url} to store this text (sha {sha[:12]}) as "
            "prod, copied from the dev version that holds it, not live."
        )
    if not secret:
        raise PublishError(
            f"{PUBLISH_SECRET} is not set (a GitHub repository secret, not a variable)."
        )
    client = client or httpx.Client(timeout=60.0)
    try:
        response = client.post(
            url,
            json={"set": template_set, "contract": PROMPT_CONTRACT, "sha256": sha,
                  "notes": notes},
            headers={"Authorization": f"Bearer {secret}"},
        )
    except httpx.HTTPError as error:
        reason = type(error).__name__
        raise PublishError(f"Could not reach the gateway ({reason}): {url}") from error
    if response.status_code == 401:
        raise PublishError(
            f"The gateway refused the secret: {PUBLISH_SECRET} must be the same in GitHub's "
            "secrets and in the project's Edge Function secrets."
        )
    if response.status_code >= 400:
        try:
            reason = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            reason = response.text[:300]
        raise PublishError(f"The gateway said {response.status_code}: {reason}")
    body = response.json()
    version = int(body["version"])
    if body.get("added"):
        message = (
            f"{template_set}: stored as prod v{version} from dev v{body.get('from_dev_version')} "
            f"(sha {sha[:12]}), not live."
        )
    else:
        message = (
            f"{template_set}: prod's newest version, v{version}, already holds this text "
            f"(sha {sha[:12]})."
        )
    return version, message + " Installers built from this commit ask for it."


def _publish_endpoint() -> str | None:
    """tutor-prompt-publish in the gateway's project: from the AITUTOR_LLM_GATEWAY variable the
    installers are built with (the functions base, https://<ref>.supabase.co/functions/v1, as the
    launcher reads it), from a tutor-llm URL, else from the project SUPABASE_URL names."""
    for name in ("AITUTOR_LLM_GATEWAY", "AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL"):
        base = (os.environ.get(name) or "").strip().rstrip("/")
        if base.endswith("/tutor-llm"):
            return base[: -len("tutor-llm")] + "tutor-prompt-publish"
        if base.endswith("/functions/v1"):
            return base + "/tutor-prompt-publish"
    project = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    return f"{project}/functions/v1/tutor-prompt-publish" if project else None


def _github_output(name: str, value: str) -> None:
    """A step output for the next jobs, when run by GitHub Actions."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write(f"{name}={value}\n")


def _gateway_access() -> tuple[str, str, str]:
    """The tutor-prompt URL, a gateway token, and where they came from. Only the environment:
    an installed app's own token asks for prod, which a developer's change is not compared with."""
    url, token = _prompt_endpoint(), _gateway_token()
    if url and token:
        return url, token, f"{url} (from the environment)"
    raise PublishError(
        "No gateway to ask. Set both:\n"
        "  export SUPABASE_URL=https://<project-ref>.supabase.co\n"
        "  export AITUTOR_GATEWAY_TOKEN=tut_...   # from: curl -s "
        "$SUPABASE_URL/functions/v1/tutor-enroll "
        "-d '{\"install_id\":\"dev-<your-name>\",\"label\":\"Dev laptop\"}'"
    )


def _prompt_endpoint() -> str | None:
    base = os.environ.get("AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL")
    if base and prompt_url(base):
        return prompt_url(base)
    project = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    return f"{project}/functions/v1/tutor-prompt" if project else None


def _gateway_token() -> str | None:
    """AITUTOR_GATEWAY_TOKEN, else the app's own key when it is a gateway token (on a developer's
    computer AITUTOR_LLM_API_KEY is often a DeepSeek key, which the gateway refuses)."""
    token = os.environ.get("AITUTOR_GATEWAY_TOKEN")
    if token:
        return token
    key = os.environ.get("AITUTOR_LLM_API_KEY") or ""
    return key if key.startswith("tut_") else None


def _channel(row: dict[str, Any]) -> str:
    """A row's channel; rows read before the channels migration have none, and are prod."""
    return str(row.get("channel") or "prod")


def _check_channel(channel: str) -> None:
    if channel not in CHANNELS:
        raise PublishError(f"channel: expected dev or prod, not {channel!r}")


def _check_prod(channel: str, allow_prod: bool) -> None:
    """Prod is stored by GitHub Actions when a release is tagged, through `release` (#79); by
    hand only with --allow-prod, for an urgent roll back, so nobody changes what students get by
    mistake."""
    if channel == "prod" and not allow_prod:
        raise PublishError(
            "prod is stored by GitHub Actions when a release is tagged. To change it by hand (an "
            "urgent roll back), add --allow-prod."
        )


def main(
    argv: Sequence[str] | None = None,
    gateway: Gateway | None = None,
    prompt_client: httpx.Client | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--dry-run", action="store_true", help="show what it would do")
    parser.add_argument(
        "--allow-prod", action="store_true",
        help="change prod by hand (a release tag stores it): an urgent roll back",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    chk = commands.add_parser(
        "check",
        help="is the prompt in this code the live dev text? (a gateway token is enough)",
    )
    chk.add_argument("template_set", nargs="?", default="deepseek-v2")
    commands.add_parser("status", help="the same answer, and every stored version")
    pub = commands.add_parser("publish", help="add the template folder as the next version")
    pub.add_argument("template_set")
    pub.add_argument("--notes", required=True, help="what changed, kept with the version")
    pub.add_argument("--activate", action="store_true", help="also make it live")
    pub.add_argument("--contract", type=int, default=PROMPT_CONTRACT)
    pub.add_argument("--channel", choices=CHANNELS, default=DEFAULT_CHANNEL)
    rel = commands.add_parser(
        "release",
        help="GitHub Actions on a release tag: store this code's text as prod, not live",
    )
    rel.add_argument("template_set", nargs="?", default="deepseek-v2")
    rel.add_argument("--notes", required=True, help="the release, kept with the version")
    act = commands.add_parser("activate", help="make a stored version live (or roll back)")
    act.add_argument("template_set")
    act.add_argument("version", type=int)
    stop = commands.add_parser("off", help="no live version: laptops use their bundled prompt")
    stop.add_argument("template_set")
    stop.add_argument("--contract", type=int, default=PROMPT_CONTRACT)
    stop.add_argument("--channel", choices=CHANNELS, default=DEFAULT_CHANNEL)
    # Also taken after the command (`publish ... --dry-run`), where people type them. SUPPRESS
    # keeps the value given before the command when they are left out here.
    for command in (pub, act, stop):
        command.add_argument(
            "--dry-run", action="store_true", default=argparse.SUPPRESS,
            help="show what it would do",
        )
        command.add_argument(
            "--allow-prod", action="store_true", default=argparse.SUPPRESS,
            help="change prod by hand: an urgent roll back",
        )
    rel.add_argument(
        "--dry-run", action="store_true", default=argparse.SUPPRESS,
        help="show what it would send, and send nothing",
    )
    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            found = check(args.template_set, client=prompt_client)
            print(f"{found.text}\n\nAsked: {found.asked}\n{COMPARED_WITH}")
            return PUBLISH_NEEDED if found.publish_needed else 0
        if args.command == "release":
            version, message = release(
                args.template_set, notes=args.notes, client=prompt_client, dry_run=args.dry_run
            )
            print(message)
            if version is not None:
                _github_output("version", str(version))
            return 0
        gateway = gateway or Gateway.from_env()
        if args.command == "status":
            text, needed = status_report(gateway)
            print(f"{text}\n\n{COMPARED_WITH}")
            return PUBLISH_NEEDED if needed else 0
        elif args.command == "publish":
            print(publish(
                gateway, args.template_set, notes=args.notes, activate=args.activate,
                contract=args.contract, channel=args.channel, dry_run=args.dry_run,
                allow_prod=args.allow_prod,
            ))
        elif args.command == "activate":
            print(activate(
                gateway, args.template_set, args.version, dry_run=args.dry_run,
                allow_prod=args.allow_prod,
            ))
        else:
            print(off(
                gateway, args.template_set, args.contract, args.channel, dry_run=args.dry_run,
                allow_prod=args.allow_prod,
            ))
    except (PublishError, ProfileError, PromptRejected, OSError, httpx.HTTPError) as error:
        print(f"Not done: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
