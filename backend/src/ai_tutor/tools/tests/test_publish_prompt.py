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
        self.active: dict[tuple[str, int], int] = {}
        self.writes: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        table = request.url.path.rsplit("/", 1)[-1]
        params = request.url.params
        if request.method == "GET" and table == "tutor_prompt_versions":
            rows = self.versions
            if "template_set" in params:
                rows = [r for r in rows if f"eq.{r['template_set']}" == params["template_set"]]
            return httpx.Response(200, json=rows)
        if request.method == "GET" and table == "tutor_prompt_active":
            return httpx.Response(200, json=[
                {"template_set": s, "contract": c, "version": v}
                for (s, c), v in self.active.items()
            ])
        body = json.loads(request.content) if request.content else {}
        self.writes.append(f"{request.method} {table}")
        if request.method == "POST" and table == "tutor_prompt_versions":
            if any(r["version"] == body["version"] for r in self.versions):
                return httpx.Response(409, json={"message": "duplicate key"})
            self.versions.append({**body, "created_at": "2026-12-08T00:00:00Z"})
        elif request.method == "POST" and table == "tutor_prompt_active":
            self.active[(body["template_set"], body["contract"])] = body["version"]
        elif request.method == "DELETE":
            self.active.clear()
        return httpx.Response(201)

    def gateway(self) -> Gateway:
        return Gateway(httpx.Client(
            base_url="https://x.supabase.co/rest/v1/", transport=httpx.MockTransport(self.handle)
        ))


def _row(version: int, sha: str = "a" * 64) -> dict[str, Any]:
    return {
        "template_set": "deepseek-v2", "version": version, "contract": PROMPT_CONTRACT,
        "sha256": sha, "notes": "", "created_at": "2026-12-01T00:00:00Z",
    }


def test_the_first_publish_is_version_1_and_holds_the_bundled_text() -> None:
    rest = FakeRest()

    message = publish(rest.gateway(), "deepseek-v2", notes="First", activate=True)

    assert "added version 1" in message
    stored = rest.versions[0]
    assert stored["sha256"] == SHA and stored["notes"] == "First"
    assert PromptParts.from_json(stored).sha256() == SHA  # what the laptop will check
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT): 1}


def test_new_text_is_the_next_version_and_not_live_without_activate() -> None:
    rest = FakeRest([_row(1), _row(2)])

    message = publish(rest.gateway(), "deepseek-v2", notes="Shorter", activate=False)

    assert "added version 3" in message and "Not live yet" in message
    assert rest.active == {}


def test_the_same_text_adds_nothing() -> None:
    rest = FakeRest([_row(1, SHA)])

    message = publish(rest.gateway(), "deepseek-v2", notes="again", activate=True)

    assert "already version 1" in message
    assert rest.writes == ["POST tutor_prompt_active"]


def test_a_dry_run_changes_nothing() -> None:
    rest = FakeRest()
    assert publish(rest.gateway(), "deepseek-v2", notes="x", activate=True, dry_run=True)
    assert rest.writes == []


def test_activate_rolls_back_and_off_returns_to_the_bundled_prompt() -> None:
    rest = FakeRest([_row(1), _row(2)])
    gateway = rest.gateway()

    activate(gateway, "deepseek-v2", 1)
    assert rest.active == {("deepseek-v2", PROMPT_CONTRACT): 1}
    assert "live" in status(gateway).splitlines()[0]
    assert status(gateway).splitlines()[1].split()[3] == "yes"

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
    assert "added version 1" in capsys.readouterr().out
