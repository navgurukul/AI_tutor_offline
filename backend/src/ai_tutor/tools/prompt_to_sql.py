"""Writes the SQL that puts a template set's fixed text in the gateway's database, as one version
of the online prompt (deepseek-v2) or the offline one (poc-v1) (supabase/migrations/
*_tutor_prompts.sql, supabase/README.md "Online prompt" and "Offline prompt"). It changes nothing
itself: paste its output into the SQL editor, or run it with psql.

    cd backend
    uv run python -m ai_tutor.tools.prompt_to_sql deepseek-v2 --version 1 --activate \\
        --notes "First version, as bundled in the app" > ../supabase/prompt-v1.sql

The text is read from backend/src/ai_tutor/tutor/templates/<set>/ through the app's own loader
and checks, so a set the app would refuse is never written. Running the output twice does
nothing the second time; it stops with an error if that version already holds other text.
Without --activate the version is only added: laptops get it once tutor_prompt_active points at it.
--channel says whose version it is (#79): dev (the default) to try a change, or prod, which a
release tag normally stores; by hand only for an urgent roll back.
"""

import argparse
import json
import sys

from ai_tutor.common.profile import ProfileError
from ai_tutor.tutor.prompts import PromptParts, TemplateSet
from ai_tutor.tutor.remote_prompts import PROMPT_CONTRACT, PromptRejected, check_buildable


def build_sql(
    template_set: str,
    version: int,
    *,
    contract: int = PROMPT_CONTRACT,
    activate: bool = False,
    notes: str = "",
    channel: str = "dev",
) -> str:
    """Raises ProfileError, OSError or PromptRejected for a set the app would not use."""
    if channel not in ("dev", "prod"):
        raise ProfileError(f"channel: expected dev or prod, not {channel!r}")
    bundled = TemplateSet.load(template_set)  # the app's own checks
    check_buildable(bundled)
    parts = PromptParts.read(template_set)  # a single-file set: its one system part
    if TemplateSet.from_stored(template_set, parts, modular=bundled.modular) != bundled:
        raise ProfileError(f"{template_set!r}: its stored form would not give the same prompt")
    sha = parts.sha256()
    content = parts.as_json()
    text = "".join([
        json.dumps(content["parts"], ensure_ascii=False),
        str(content["context"]),
        json.dumps(content["interactions"], ensure_ascii=False),
        notes,
    ])

    def quoted(value: str) -> str:
        return f"{tag}{value}{tag}"

    tag = _dollar_tag(text)
    modules = ", ".join(_literal(m) for m in parts.modules)
    name = _literal(template_set)
    lines = [
        f"-- {'Online' if bundled.modular else 'Offline'} prompt {template_set} version "
        f"{version}, contract {contract}, {channel}.",
        f"-- sha256 {sha}",
        "-- Written by ai_tutor.tools.prompt_to_sql from the repository's template folder.",
        "begin;",
        "",
        "insert into public.tutor_prompt_versions",
        "  (template_set, version, contract, channel, modules, parts, context, interactions,",
        "   sha256, notes)",
        "values (",
        f"  {name}, {version}, {contract}, {_literal(channel)},",
        f"  array[{modules}]::text[],",
        f"  {quoted(json.dumps(content['parts'], ensure_ascii=False, indent=2))}::jsonb,",
        f"  {quoted(str(content['context']))},",
        f"  {quoted(json.dumps(content['interactions'], ensure_ascii=False, indent=2))}::jsonb,",
        f"  {_literal(sha)},",
        f"  {quoted(notes)}",
        ")",
        "on conflict (template_set, version) do nothing;",
        "",
        "-- The same version number with other text is a mistake: stop rather than leave it.",
        "do $check$",
        "begin",
        "  if (select (sha256, channel) from public.tutor_prompt_versions",
        f"      where template_set = {name} and version = {version})",
        f"     is distinct from ({_literal(sha)}::text, {_literal(channel)}::text) then",
        (
            f"    raise exception 'version {version} of {template_set} already holds other "
            "text or another channel: use the next version number';"
        ),
        "  end if;",
        "end",
        "$check$;",
    ]
    if activate:
        lines += [
            "",
            f"-- Laptops with this contract on {channel} get this version at their next check.",
            "insert into public.tutor_prompt_active (template_set, contract, channel, version)",
            f"values ({name}, {contract}, {_literal(channel)}, {version})",
            "on conflict (template_set, contract, channel)",
            "  do update set version = excluded.version;",
        ]
    lines += ["", "commit;", ""]
    return "\n".join(lines)


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _dollar_tag(text: str) -> str:
    """A dollar-quote tag that the text does not contain."""
    tag, n = "$prompt$", 0
    while tag in text:
        n += 1
        tag = f"$prompt{n}$"
    return tag


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the SQL that stores a template set as a version of a prompt."
    )
    parser.add_argument("template_set", help="the folder under tutor/templates, e.g. deepseek-v2")
    parser.add_argument("--version", type=int, required=True, help="the new version number")
    parser.add_argument(
        "--contract", type=int, default=PROMPT_CONTRACT,
        help=f"the app contract it is written for (this app: {PROMPT_CONTRACT})",
    )
    parser.add_argument(
        "--activate", action="store_true", help="also make it the version laptops get"
    )
    parser.add_argument("--notes", default="", help="what changed, kept with the version")
    parser.add_argument(
        "--channel", choices=("dev", "prod"), default="dev",
        help="dev to try a change; prod is what laptops get unless they ask for dev",
    )
    args = parser.parse_args(argv)
    if args.version < 1 or args.contract < 1:
        parser.error("--version and --contract must be at least 1")
    if args.contract != PROMPT_CONTRACT:
        print(
            f"Note: this app fills contract {PROMPT_CONTRACT}; laptops on it never get a "
            f"contract {args.contract} version.",
            file=sys.stderr,
        )
    try:
        sql = build_sql(
            args.template_set, args.version, contract=args.contract, activate=args.activate,
            notes=args.notes, channel=args.channel,
        )
    except (ProfileError, OSError, PromptRejected) as error:
        print(f"Not written: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(sql)
    return 0


if __name__ == "__main__":
    sys.exit(main())
