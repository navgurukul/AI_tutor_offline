"""publish_prompt against a fake of the project's REST API: the next version, nothing added for
the same text, switching and switching off, and clear errors."""

import json
from typing import Any

import httpx
import pytest

from ai_tutor.tools.publish_prompt import (
    Gateway,
    PublishError,
    activate,
    main,
    off,
    publish,
    status,
)
from ai_tutor.tutor.prompts import PromptParts
from ai_tutor.tutor.remote_prompts import PROMPT_CONTRACT

SHA = PromptParts.read("deepseek-v2").sha256()


class FakeRest:
    """tutor_prompt_versions and tutor_prompt_active, as PostgREST serves them."""

    def __init__(self, versions: list[dict[str, Any]] | None = None) -> None:
        self.versions = versions or []
        self.active: dict[tuple[str, int, str], int] = {}
        self.writes: list[str] = []
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        table = request.url.path.rsplit("/", 1)[-1]
        params = request.url.params
        self.requests.append(request)
        if request.method == "GET" and table == "tutor_prompt_versions":
            rows = self.versions
            if "template_set" in params:
                rows = [r for r in rows if f"eq.{r['template_set']}" == params["template_set"]]
            return httpx.Response(200, json=rows)
        if request.method == "GET" and table == "tutor_prompt_active":
            return httpx.Response(200, json=[
                {"template_set": s, "contract": c, "channel": ch, "version": v}
                for (s, c, ch), v in self.active.items()
            ])
        body = json.loads(request.content) if request.content else {}
        self.writes.append(f"{request.method} {table}")
        if request.method == "POST" and table == "tutor_prompt_versions":
            if any(r["version"] == body["version"] for r in self.versions):
                return httpx.Response(409, json={"message": "duplicate key"})
            self.versions.append({**body, "created_at": "2026-12-08T00:00:00Z"})
        elif request.method == "POST" and table == "tutor_prompt_active":
            if params.get("on_conflict") != "template_set,contract,channel":
                return httpx.Response(400, json={"message": "no unique constraint matching"})
            self.active[(body["template_set"], body["contract"], body["channel"])] = body["version"]
        elif request.method == "DELETE":
            key = (
                params["template_set"].removeprefix("eq."),
                int(params["contract"].removeprefix("eq.")),
                params["channel"].removeprefix("eq."),
            )
            self.active.pop(key, None)
        return httpx.Response(201)

    def gateway(self) -> Gateway:
        return Gateway(httpx.Client(
            base_url="https://x.supabase.co/rest/v1/", transport=httpx.MockTransport(self.handle)
        ))


def _row(version: int, sha: str = "a" * 64, channel: str = "prod") -> dict[str, Any]:
    return {
        "template_set": "deepseek-v2", "version": version, "contract": PROMPT_CONTRACT,
        "channel": channel, "sha256": sha, "notes": "", "created_at": "2026-12-01T00:00:00Z",
    }


def test_the_first_publish_is_version_1_and_holds_the_bundled_text() -> None:
    rest = FakeRest()

    message = publish(rest.gateway(), "deepseek-v2", notes="First", activate=True)

    assert "added prod version 1" in message
    stored = rest.versions[0]
    assert stored["sha256"] == SHA and stored["notes"] == "First" and stored["channel"] == "prod"
    assert PromptParts.from_json(stored).sha256() == SHA  # what the laptop will check
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 1}


def test_new_text_is_the_next_version_and_not_live_without_activate() -> None:
    rest = FakeRest([_row(1), _row(2)])

    message = publish(rest.gateway(), "deepseek-v2", notes="Shorter", activate=False)

    assert "added prod version 3" in message and "Not live yet" in message
    assert rest.active == {}


def test_the_same_text_adds_nothing() -> None:
    rest = FakeRest([_row(1, SHA)])

    message = publish(rest.gateway(), "deepseek-v2", notes="again", activate=True)

    assert "already prod version 1" in message
    assert rest.writes == ["POST tutor_prompt_active"]


def test_going_back_to_an_older_wording_adds_it_again_as_the_next_version() -> None:
    """Review of #100: prod v1 is text A, v3 is text B and live, then the wording goes back to
    A. Reusing v1 would build an installer with min_version 1, whose laptops get v3 (B), the
    wording just reverted. A is added again as v4."""
    rest = FakeRest([_row(1, SHA), _row(2, "c" * 64, channel="dev"), _row(3, "b" * 64)])
    rest.active[("deepseek-v2", PROMPT_CONTRACT, "prod")] = 3

    message = publish(rest.gateway(), "deepseek-v2", notes="Back to A", activate=False)

    assert "added prod version 4" in message
    assert rest.versions[-1]["sha256"] == SHA and rest.versions[-1]["channel"] == "prod"
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 3}  # not live yet


def test_going_back_to_an_older_wording_with_activate_makes_the_new_version_live() -> None:
    rest = FakeRest([_row(1, SHA), _row(3, "b" * 64)])
    rest.active[("deepseek-v2", PROMPT_CONTRACT, "prod")] = 3

    message = publish(rest.gateway(), "deepseek-v2", notes="Back to A", activate=True)

    assert "added prod version 4" in message
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 4}


def test_the_newest_version_of_another_channel_does_not_count() -> None:
    """Prod's newest is A, dev's newest is B: publishing A to prod adds nothing."""
    rest = FakeRest([_row(1, SHA), _row(2, "b" * 64, channel="dev")])

    assert "already prod version 1" in publish(
        rest.gateway(), "deepseek-v2", notes="x", activate=False
    )


def test_a_dry_run_changes_nothing() -> None:
    rest = FakeRest()
    assert publish(rest.gateway(), "deepseek-v2", notes="x", activate=True, dry_run=True)
    assert rest.writes == []


def test_activate_rolls_back_and_off_returns_to_the_bundled_prompt() -> None:
    rest = FakeRest([_row(1), _row(2)])
    gateway = rest.gateway()

    activate(gateway, "deepseek-v2", 1)
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 1}
    assert "live" in status(gateway).splitlines()[0]
    assert status(gateway).splitlines()[1].split()[3:5] == ["prod", "yes"]

    off(gateway, "deepseek-v2", PROMPT_CONTRACT)
    assert rest.active == {}

    with pytest.raises(PublishError, match="no version 9"):
        activate(gateway, "deepseek-v2", 9)


def test_supabase_errors_say_what_to_fix() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Invalid API key"})

    gateway = Gateway(httpx.Client(base_url="https://x/rest/v1/", transport=httpx.MockTransport(refuse)))
    with pytest.raises(PublishError, match="service role"):
        status(gateway)


def test_the_command_line_needs_the_projects_url_and_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    assert main(["status"]) == 1
    assert "SUPABASE_URL" in capsys.readouterr().err

    rest = FakeRest()
    assert main(["publish", "deepseek-v2", "--notes", "First", "--activate"], rest.gateway()) == 0
    assert "added prod version 1" in capsys.readouterr().out


def test_dev_and_prod_keep_their_own_versions_with_one_numbering() -> None:
    """#79: the same text tried on dev is stored again for prod, as the next number; the same
    text twice in one channel adds nothing."""
    rest = FakeRest()
    gateway = rest.gateway()

    assert "added dev version 1" in publish(
        gateway, "deepseek-v2", notes="Try", activate=True, channel="dev"
    )
    assert "added prod version 2" in publish(
        gateway, "deepseek-v2", notes="Release", activate=False, channel="prod"
    )
    assert "already dev version 1" in publish(
        gateway, "deepseek-v2", notes="Again", activate=False, channel="dev"
    )

    assert [(r["version"], r["channel"]) for r in rest.versions] == [(1, "dev"), (2, "prod")]
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "dev"): 1}  # prod not live


def test_a_version_goes_live_on_its_own_channel_and_off_clears_only_that_one() -> None:
    rest = FakeRest([_row(1, channel="prod"), _row(2, channel="dev")])
    gateway = rest.gateway()

    assert "live on dev" in activate(gateway, "deepseek-v2", 2)
    activate(gateway, "deepseek-v2", 1)
    assert rest.active == {
        ("deepseek-v2", PROMPT_CONTRACT, "dev"): 2,
        ("deepseek-v2", PROMPT_CONTRACT, "prod"): 1,
    }
    live = [line.split()[1:5] for line in status(gateway).splitlines()[1:]]
    contract = str(PROMPT_CONTRACT)
    assert live == [["1", contract, "prod", "yes"], ["2", contract, "dev", "yes"]]

    off(gateway, "deepseek-v2", PROMPT_CONTRACT, "dev")
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 1}


def test_rows_from_before_channels_count_as_prod() -> None:
    old = {k: v for k, v in _row(1, SHA).items() if k != "channel"}
    rest = FakeRest([old])

    assert "already prod version 1" in publish(
        rest.gateway(), "deepseek-v2", notes="x", activate=False
    )


def test_an_unknown_channel_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    rest = FakeRest()
    with pytest.raises(PublishError, match="expected dev or prod"):
        publish(rest.gateway(), "deepseek-v2", notes="x", activate=False, channel="staging")
    with pytest.raises(SystemExit):
        main(["publish", "deepseek-v2", "--notes", "x", "--channel", "staging"], rest.gateway())
    assert rest.writes == []
