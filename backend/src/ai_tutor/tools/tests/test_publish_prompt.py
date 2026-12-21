"""publish_prompt against a fake of the project's REST API: the next version, nothing added for
the same text, switching and switching off, and clear errors."""

import json
from typing import Any

import httpx
import pytest

from ai_tutor.tools.publish_prompt import (
    PUBLISH_NEEDED,
    Gateway,
    PublishError,
    activate,
    check,
    main,
    off,
    publish,
    release,
    status,
    status_report,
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
            if any(  # the table's primary key: (template_set, version)
                (r["template_set"], r["version"]) == (body["template_set"], body["version"])
                for r in self.versions
            ):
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


def _row(version: int, sha: str = "a" * 64, channel: str = "dev") -> dict[str, Any]:
    return {
        "template_set": "deepseek-v2", "version": version, "contract": PROMPT_CONTRACT,
        "channel": channel, "sha256": sha, "notes": "", "created_at": "2026-12-01T00:00:00Z",
    }


def test_the_first_publish_is_version_1_and_holds_the_bundled_text() -> None:
    rest = FakeRest()

    message = publish(rest.gateway(), "deepseek-v2", notes="First", activate=True)

    assert "added dev version 1" in message  # a developer's, unless told prod
    stored = rest.versions[0]
    assert stored["sha256"] == SHA and stored["notes"] == "First" and stored["channel"] == "dev"
    assert PromptParts.from_json(stored).sha256() == SHA  # what the laptop will check
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "dev"): 1}


def test_new_text_is_the_next_version_and_not_live_without_activate() -> None:
    rest = FakeRest([_row(1), _row(2)])

    message = publish(rest.gateway(), "deepseek-v2", notes="Shorter", activate=False)

    assert "added dev version 3" in message and "Not live yet" in message
    assert rest.active == {}


def test_the_same_text_adds_nothing() -> None:
    rest = FakeRest([_row(1, SHA)])

    message = publish(rest.gateway(), "deepseek-v2", notes="again", activate=True)

    assert "already dev version 1" in message
    assert rest.writes == ["POST tutor_prompt_active"]


def test_going_back_to_an_older_wording_adds_it_again_as_the_next_version() -> None:
    """Review of #100: prod v1 is text A, v3 is text B and live, then the wording goes back to
    A. Reusing v1 would build an installer with min_version 1, whose laptops get v3 (B), the
    wording just reverted. A is added again as v4."""
    rest = FakeRest([
        _row(1, SHA, channel="prod"), _row(2, "c" * 64, channel="dev"),
        _row(3, "b" * 64, channel="prod"),
    ])
    rest.active[("deepseek-v2", PROMPT_CONTRACT, "prod")] = 3

    message = publish(
        rest.gateway(), "deepseek-v2", notes="Back to A", activate=False,
        channel="prod", allow_prod=True,
    )

    assert "added prod version 4" in message
    assert rest.versions[-1]["sha256"] == SHA and rest.versions[-1]["channel"] == "prod"
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 3}  # not live yet


def test_going_back_to_an_older_wording_with_activate_makes_the_new_version_live() -> None:
    rest = FakeRest([_row(1, SHA, channel="prod"), _row(3, "b" * 64, channel="prod")])
    rest.active[("deepseek-v2", PROMPT_CONTRACT, "prod")] = 3

    message = publish(
        rest.gateway(), "deepseek-v2", notes="Back to A", activate=True,
        channel="prod", allow_prod=True,
    )

    assert "added prod version 4" in message
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 4}


def test_the_newest_version_of_another_channel_does_not_count() -> None:
    """Prod's newest is A, dev's newest is B: publishing A to prod adds nothing."""
    rest = FakeRest([_row(1, SHA, channel="prod"), _row(2, "b" * 64, channel="dev")])

    assert "already prod version 1" in publish(
        rest.gateway(), "deepseek-v2", notes="x", activate=False, channel="prod", allow_prod=True
    )


@pytest.mark.parametrize("argv", [
    ["--dry-run", "publish", "deepseek-v2", "--notes", "x", "--activate"],
    ["publish", "deepseek-v2", "--notes", "x", "--activate", "--dry-run"],
    ["--dry-run", "--allow-prod", "activate", "deepseek-v2", "1"],
    ["activate", "deepseek-v2", "1", "--dry-run", "--allow-prod"],
    ["off", "deepseek-v2", "--channel", "prod", "--allow-prod", "--dry-run"],
])
def test_dry_run_and_allow_prod_work_before_or_after_the_command(argv: list[str]) -> None:
    rest = FakeRest([_row(1, SHA, channel="prod")])
    assert main(argv, rest.gateway()) == 0
    assert rest.writes == []


def test_prod_by_hand_still_needs_allow_prod_after_the_command() -> None:
    rest = FakeRest([_row(1, SHA, channel="prod")])
    assert main(["activate", "deepseek-v2", "1", "--dry-run"], rest.gateway()) == 1
    assert main(["--allow-prod", "activate", "deepseek-v2", "1"], rest.gateway()) == 0


def test_a_dry_run_changes_nothing() -> None:
    rest = FakeRest()
    assert publish(rest.gateway(), "deepseek-v2", notes="x", activate=True, dry_run=True)
    assert rest.writes == []


def test_activate_rolls_back_and_off_returns_to_the_bundled_prompt() -> None:
    rest = FakeRest([_row(1), _row(2)])
    gateway = rest.gateway()

    activate(gateway, "deepseek-v2", 1)
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "dev"): 1}
    table = status(gateway).split("Versions in the gateway:\n")[1].splitlines()
    assert "live" in table[0]
    assert table[1].split()[3:5] == ["dev", "yes"]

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
    assert "added dev version 1" in capsys.readouterr().out


def test_dev_and_prod_keep_their_own_versions_with_one_numbering() -> None:
    """#79: the same text tried on dev is stored again for prod, as the next number; the same
    text twice in one channel adds nothing."""
    rest = FakeRest()
    gateway = rest.gateway()

    assert "added dev version 1" in publish(
        gateway, "deepseek-v2", notes="Try", activate=True, channel="dev"
    )
    assert "added prod version 2" in publish(
        gateway, "deepseek-v2", notes="Release", activate=False, channel="prod", allow_prod=True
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
    activate(gateway, "deepseek-v2", 1, allow_prod=True)
    assert rest.active == {
        ("deepseek-v2", PROMPT_CONTRACT, "dev"): 2,
        ("deepseek-v2", PROMPT_CONTRACT, "prod"): 1,
    }
    table = status(gateway).split("Versions in the gateway:\n")[1].splitlines()
    live = [line.split()[1:5] for line in table[1:]]
    contract = str(PROMPT_CONTRACT)
    assert live == [["1", contract, "prod", "yes"], ["2", contract, "dev", "yes"]]

    off(gateway, "deepseek-v2", PROMPT_CONTRACT, "dev")
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT, "prod"): 1}


def test_rows_from_before_channels_count_as_prod() -> None:
    old = {k: v for k, v in _row(1, SHA).items() if k != "channel"}
    rest = FakeRest([old])

    assert "already prod version 1" in publish(
        rest.gateway(), "deepseek-v2", notes="x", activate=False, channel="prod", allow_prod=True
    )


def test_an_unknown_channel_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    rest = FakeRest()
    with pytest.raises(PublishError, match="expected dev or prod"):
        publish(rest.gateway(), "deepseek-v2", notes="x", activate=False, channel="staging")
    with pytest.raises(SystemExit):
        main(["publish", "deepseek-v2", "--notes", "x", "--channel", "staging"], rest.gateway())
    assert rest.writes == []


def test_prod_is_refused_by_hand_unless_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """#79: prod is what installed apps get, stored when a release is tagged (`release`), even
    in GitHub Actions: no workflow holds the service role key."""
    rest = FakeRest([_row(1, channel="prod")])
    gateway = rest.gateway()

    for change in (
        lambda: publish(gateway, "deepseek-v2", notes="x", activate=True, channel="prod"),
        lambda: activate(gateway, "deepseek-v2", 1),
        lambda: off(gateway, "deepseek-v2", PROMPT_CONTRACT, "prod"),
    ):
        with pytest.raises(PublishError, match="--allow-prod"):
            change()
    assert rest.writes == []

    assert main(["--allow-prod", "activate", "deepseek-v2", "1"], gateway) == 0
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(PublishError, match="--allow-prod"):
        publish(gateway, "deepseek-v2", notes="From main", activate=False, channel="prod")


def _live(rest: FakeRest, version: int, channel: str = "dev") -> None:
    rest.active[("deepseek-v2", PROMPT_CONTRACT, channel)] = version


def test_status_says_publish_needed_when_the_folder_differs_from_live_dev() -> None:
    """#79: a change to templates/deepseek-v2/ is tried on dev; status says when it is not."""
    rest = FakeRest([_row(1)])  # stored text that is not the folder's
    _live(rest, 1)

    text, needed = status_report(rest.gateway())

    assert needed
    assert text.startswith("PUBLISH NEEDED: templates/deepseek-v2 differs from live dev v1")
    assert 'publish_prompt publish deepseek-v2 --notes "what changed" --activate' in text
    assert "Versions in the gateway:" in text


def test_status_says_up_to_date_when_the_folder_is_live_dev_and_shows_prod() -> None:
    rest = FakeRest([_row(1, channel="prod"), _row(2, SHA)])
    _live(rest, 2)
    _live(rest, 1, "prod")

    text, needed = status_report(rest.gateway())

    assert not needed
    assert text.splitlines()[0] == (
        "UP TO DATE: the online prompt (deepseek-v2) in this code is live dev v2. "
        "Nothing to publish."
    )
    assert text.splitlines()[1] == "  prod: live v1."


def test_status_says_publish_needed_when_nothing_is_live_on_dev() -> None:
    rest = FakeRest([_row(1, SHA, channel="prod")])
    _live(rest, 1, "prod")  # prod's text is the folder's, but dev has nothing to try

    text, needed = status_report(rest.gateway())

    assert needed and text.startswith("PUBLISH NEEDED: no dev version of deepseek-v2 is live")


def test_status_compares_only_this_apps_contract_and_sets_in_the_checkout() -> None:
    old = {**_row(1), "contract": PROMPT_CONTRACT + 1}
    gone = {**_row(2), "template_set": "deepseek-v0"}
    rest = FakeRest([old, gone])
    rest.active = {
        ("deepseek-v2", PROMPT_CONTRACT + 1, "dev"): 1,  # another app's contract
        ("deepseek-v0", PROMPT_CONTRACT, "dev"): 2,
    }

    text, needed = status_report(rest.gateway())

    assert not needed and "deepseek-v2" not in text.split("\n\n")[0]
    assert text.splitlines()[0] == (
        "NOT CHECKED: templates/deepseek-v0 is not in this checkout (live dev is v2)."
    )


def test_status_on_the_command_line_exits_3_when_publish_is_needed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rest = FakeRest([_row(1)])
    _live(rest, 1)
    assert main(["status"], rest.gateway()) == PUBLISH_NEEDED
    assert "pull the latest dev first" in capsys.readouterr().out


class FakePromptFunction:
    """The gateway's tutor-prompt function, as a laptop's token sees it."""

    def __init__(self, live: dict[str, Any] | None, *, status: int = 200) -> None:
        self.live, self.status = live, status
        self.asked: list[httpx.Request] = []

    def client(self) -> httpx.Client:
        def handle(request: httpx.Request) -> httpx.Response:
            self.asked.append(request)
            if self.status != 200:
                return httpx.Response(self.status, json={"error": {"message": "token refused"}})
            return httpx.Response(200, json=self.live or {"version": None})

        return httpx.Client(transport=httpx.MockTransport(handle))


URL = "https://x.supabase.co/functions/v1/tutor-prompt"


def test_check_asks_for_dev_with_a_laptops_token_not_the_service_key() -> None:
    gateway = FakePromptFunction({"version": 2, "sha256": SHA})

    found = check("deepseek-v2", url=URL, token="tut_abc", client=gateway.client())

    assert not found.publish_needed and found.text.startswith("UP TO DATE")
    [request] = gateway.asked
    assert request.headers["Authorization"] == "Bearer tut_abc"
    assert dict(request.url.params) == {
        "set": "deepseek-v2", "contract": str(PROMPT_CONTRACT), "channel": "dev"
    }


def test_check_says_publish_needed_when_live_dev_is_not_the_folders_text() -> None:
    gateway = FakePromptFunction({"version": 1, "sha256": "a" * 64})
    found = check("deepseek-v2", url=URL, token="tut_abc", client=gateway.client())
    assert found.publish_needed and found.text.startswith("PUBLISH NEEDED")

    nothing = FakePromptFunction(None)
    found = check("deepseek-v2", url=URL, token="tut_abc", client=nothing.client())
    assert found.publish_needed and "no dev version" in found.text


def test_check_explains_a_refused_token() -> None:
    with pytest.raises(PublishError, match="not a DeepSeek key"):
        refused = FakePromptFunction(None, status=401).client()
        check("deepseek-v2", url=URL, token="sk-x", client=refused)


@pytest.fixture
def bare_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "AITUTOR_GATEWAY_TOKEN", "AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL", "SUPABASE_URL",
        "AITUTOR_LLM_API_KEY", "SUPABASE_SERVICE_ROLE_KEY", "AITUTOR_LLM_GATEWAY",
        "PROMPT_PUBLISH_SECRET", "GITHUB_OUTPUT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_check_finds_the_gateway_and_token_in_the_environment_only(
    bare_env: None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(PublishError, match="tutor-enroll"):
        check("deepseek-v2", client=FakePromptFunction(None).client())

    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co/")
    monkeypatch.setenv("AITUTOR_LLM_API_KEY", "sk-deepseek")  # a DeepSeek key is not a token
    with pytest.raises(PublishError, match="tutor-enroll"):
        check("deepseek-v2", client=FakePromptFunction(None).client())

    monkeypatch.setenv("AITUTOR_LLM_API_KEY", "tut_from_the_app")
    gateway = FakePromptFunction(None)
    found = check("deepseek-v2", client=gateway.client())
    assert str(gateway.asked[0].url).startswith(URL) and "from the environment" in found.asked
    assert gateway.asked[0].headers["Authorization"] == "Bearer tut_from_the_app"

    monkeypatch.setenv(
        "AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL", "https://y.supabase.co/functions/v1/tutor-llm"
    )
    monkeypatch.setenv("AITUTOR_GATEWAY_TOKEN", "tut_own")
    gateway = FakePromptFunction(None)
    check("deepseek-v2", client=gateway.client())
    assert str(gateway.asked[0].url).startswith("https://y.supabase.co/functions/v1/tutor-prompt")
    assert gateway.asked[0].headers["Authorization"] == "Bearer tut_own"


def test_check_on_the_command_line_needs_no_service_key_and_exits_3_when_behind(
    bare_env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("AITUTOR_GATEWAY_TOKEN", "tut_abc")

    behind = FakePromptFunction({"version": 1, "sha256": "a" * 64})
    assert main(["check"], prompt_client=behind.client()) == PUBLISH_NEEDED
    out = capsys.readouterr().out
    assert out.startswith("PUBLISH NEEDED") and "pull the latest dev first" in out

    live = FakePromptFunction({"version": 2, "sha256": SHA})
    assert main(["check"], prompt_client=live.client()) == 0
    assert capsys.readouterr().out.startswith("UP TO DATE")


class FakePublishFunction:
    """The gateway's tutor-prompt-publish function: it copies a dev version with the same text."""

    def __init__(self, dev_shas: dict[str, int], *, secret: str = "s" * 64) -> None:
        self.dev, self.secret = dev_shas, secret
        self.prod: dict[str, int] = {}
        self.newest = max(dev_shas.values(), default=0)
        self.asked: list[httpx.Request] = []

    def client(self) -> httpx.Client:
        def handle(request: httpx.Request) -> httpx.Response:
            self.asked.append(request)
            if request.headers.get("Authorization") != f"Bearer {self.secret}":
                return httpx.Response(401, json={"error": {"message": "secret refused"}})
            body = json.loads(request.content)
            if body["sha256"] in self.prod:
                return httpx.Response(200, json={"version": self.prod[body["sha256"]],
                                                 "added": False})
            if body["sha256"] not in self.dev:
                return httpx.Response(409, json={"error": {"message": "never published to dev"}})
            self.newest += 1
            self.prod[body["sha256"]] = self.newest
            return httpx.Response(200, json={
                "version": self.newest, "added": True,
                "from_dev_version": self.dev[body["sha256"]],
            })

        return httpx.Client(transport=httpx.MockTransport(handle))


PUBLISH_URL = "https://x.supabase.co/functions/v1/tutor-prompt-publish"


def test_release_stores_the_folders_text_as_prod_from_its_dev_version_once() -> None:
    gateway = FakePublishFunction({SHA: 7, "b" * 64: 8})  # 8: someone else trying a change

    version, message = release(
        "deepseek-v2", notes="installer-0.4.0", url=PUBLISH_URL, secret="s" * 64,
        client=gateway.client(),
    )
    assert version == 9 and "prod v9 from dev v7" in message and "not live" in message
    body = json.loads(gateway.asked[0].content)
    assert body == {"set": "deepseek-v2", "contract": PROMPT_CONTRACT, "sha256": SHA,
                    "notes": "installer-0.4.0"}  # a hash, never text of its own

    again, message = release(
        "deepseek-v2", notes="re-run", url=PUBLISH_URL, secret="s" * 64, client=gateway.client()
    )
    assert again == 9 and "already holds" in message


def test_release_is_refused_when_dev_never_had_the_text_or_the_secret_is_wrong() -> None:
    with pytest.raises(PublishError, match="never published to dev"):
        release("deepseek-v2", notes="x", url=PUBLISH_URL, secret="s" * 64,
                client=FakePublishFunction({"a" * 64: 1}).client())
    with pytest.raises(PublishError, match="Edge Function secrets"):
        release("deepseek-v2", notes="x", url=PUBLISH_URL, secret="wrong",
                client=FakePublishFunction({SHA: 1}).client())


@pytest.mark.parametrize("argv", [
    ["--dry-run", "release", "--notes", "x"],
    ["release", "--notes", "x", "--dry-run"],
])
def test_a_dry_run_release_sends_nothing_and_gives_no_version(
    bare_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Any,
    capsys: pytest.CaptureFixture[str], argv: list[str],
) -> None:
    monkeypatch.setenv("AITUTOR_LLM_GATEWAY", "https://y.supabase.co/functions/v1")
    outputs = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    gateway = FakePublishFunction({SHA: 3})

    assert main(argv, prompt_client=gateway.client()) == 0  # no secret needed to look
    assert gateway.asked == [] and not outputs.exists()
    assert "[dry run]" in capsys.readouterr().out


@pytest.mark.parametrize("gateway_variable", [
    "https://y.supabase.co/functions/v1",
    "https://y.supabase.co/functions/v1/",
    " https://y.supabase.co/functions/v1\n",
    "https://y.supabase.co/functions/v1/tutor-llm",
])
def test_release_finds_the_publish_function_from_the_gateway_variable_the_installers_use(
    bare_env: None, monkeypatch: pytest.MonkeyPatch, gateway_variable: str,
) -> None:
    # The repository variable is the functions base the launcher adds tutor-llm to.
    monkeypatch.setenv("AITUTOR_LLM_GATEWAY", gateway_variable)
    monkeypatch.setenv("PROMPT_PUBLISH_SECRET", "s" * 64)
    gateway = FakePublishFunction({SHA: 3})

    assert main(["release", "--notes", "x"], prompt_client=gateway.client()) == 0
    assert str(gateway.asked[-1].url) == (
        "https://y.supabase.co/functions/v1/tutor-prompt-publish"
    )


def test_release_on_the_command_line_finds_the_gateway_and_writes_the_version_for_the_next_job(
    bare_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gateway = FakePublishFunction({SHA: 3})
    assert main(["release", "--notes", "x"], prompt_client=gateway.client()) == 1
    assert "AITUTOR_LLM_GATEWAY" in capsys.readouterr().err

    monkeypatch.setenv(
        "AITUTOR_LLM_GATEWAY", "https://y.supabase.co/functions/v1/tutor-llm"
    )
    monkeypatch.setenv("PROMPT_PUBLISH_SECRET", "s" * 64)
    outputs = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))

    assert main(["release", "--notes", "installer-0.4.0"], prompt_client=gateway.client()) == 0
    assert str(gateway.asked[-1].url) == (
        "https://y.supabase.co/functions/v1/tutor-prompt-publish"
    )
    assert outputs.read_text() == "version=4\n"
    assert "prod v4" in capsys.readouterr().out


OFFLINE_SHA = PromptParts.read("poc-v1").sha256()


def test_the_offline_prompt_is_published_as_its_own_set() -> None:
    """poc-v1 is numbered on its own beside deepseek-v2, stored as one system part, and the
    sha is the one a laptop checks for it."""
    rest = FakeRest([_row(1, SHA), _row(2, SHA, channel="prod")])

    message = publish(rest.gateway(), "poc-v1", notes="Offline as bundled", activate=True)

    assert "poc-v1: added dev version 1" in message
    stored = rest.versions[-1]
    assert stored["template_set"] == "poc-v1" and stored["sha256"] == OFFLINE_SHA
    assert stored["modules"] == ["system"] and stored["interactions"] == {}
    assert PromptParts.from_json(stored).sha256() == OFFLINE_SHA
    assert rest.active == {("poc-v1", PROMPT_CONTRACT, "dev"): 1}


def test_release_stores_the_offline_prompt_by_its_own_hash() -> None:
    gateway = FakePublishFunction({OFFLINE_SHA: 1})

    version, message = release(
        "poc-v1", notes="installer-1.1.0", url=PUBLISH_URL, secret="s" * 64,
        client=gateway.client(),
    )
    assert version is not None and message.startswith("poc-v1: stored as prod")
    assert json.loads(gateway.asked[0].content)["sha256"] == OFFLINE_SHA
