"""The online prompt fetched from the gateway: used only once every check passes, kept on disk,
and the bundled set whenever anything is wrong (remote_prompts.py)."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from ai_tutor.common.profile import ProfileError
from ai_tutor.tutor.prompts import PromptParts, TemplateSet
from ai_tutor.tutor.remote_prompts import PROMPT_CONTRACT, OnlinePrompts, prompt_url
from ai_tutor.tutor.tests.test_turns import ONLINE_POLICY, AnsweredOnline, Tutor
from ai_tutor.tutor.turns import PromptSettings, TurnService

SET = "deepseek-v2"
URL = "https://gateway.example/functions/v1/tutor-prompt"
BUNDLED = TemplateSet.load(SET)


def _body(
    version: int = 2,
    *,
    change: Callable[[PromptParts], PromptParts] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """What tutor-prompt answers for the bundled text, with `change` applied to it and the
    sha256 of the changed text unless `overrides` says otherwise."""
    parts = PromptParts.read(SET)
    if change is not None:
        parts = change(parts)
    body: dict[str, Any] = {
        "template_set": SET,
        "version": version,
        "contract": PROMPT_CONTRACT,
        "sha256": parts.sha256(),
        "content": parts.as_json(),
    }
    body.update(overrides)
    return body


def _with_core(text: str) -> Callable[[PromptParts], PromptParts]:
    return lambda parts: replace(parts, parts={**parts.parts, "core": text})


class Gateway:
    """tutor-prompt, answering each request with the next of `replies` (status, body)."""

    def __init__(self, *replies: tuple[int, object] | Exception) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body = reply
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status)

    def prompts(
        self, cache_dir: Path, channel: str = "prod", min_version: int | None = None
    ) -> OnlinePrompts:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        return OnlinePrompts(
            BUNDLED, url=URL, token="t", cache_dir=cache_dir, client=client, channel=channel,
            min_version=min_version,
        )


def test_the_prompt_url_is_beside_the_gateways_tutor_llm() -> None:
    assert prompt_url("https://x.supabase.co/functions/v1/tutor-llm/") == (
        "https://x.supabase.co/functions/v1/tutor-prompt"
    )
    assert prompt_url("https://api.deepseek.com") is None
    assert prompt_url("") is None


async def test_the_bundled_set_until_a_version_is_fetched(tmp_path: Path) -> None:
    gateway = Gateway((200, _body(2)))
    prompts = gateway.prompts(tmp_path)
    assert prompts.current() is BUNDLED and prompts.version is None

    assert await prompts.refresh()

    assert prompts.version == 2
    assert prompts.current().name == "deepseek-v2@v2"
    assert prompts.current().system == BUNDLED.system
    sent = gateway.requests[0]
    assert dict(sent.url.params) == {
        "set": SET, "contract": str(PROMPT_CONTRACT), "channel": "prod"
    }
    await prompts.aclose()


async def test_a_new_wording_is_used_and_kept_for_the_next_start(tmp_path: Path) -> None:
    gateway = Gateway((200, _body(3, change=_with_core("You are a kind tutor."))))
    prompts = gateway.prompts(tmp_path)
    assert await prompts.refresh()
    assert prompts.current().system.startswith("You are a kind tutor.")
    await prompts.aclose()

    # Restarted without internet: the kept copy, and it asks only for something newer.
    offline = Gateway(httpx.ConnectError("no internet"))
    again = offline.prompts(tmp_path)
    assert again.version == 3
    assert again.current().system.startswith("You are a kind tutor.")
    assert not await again.refresh()
    assert again.version == 3
    assert offline.requests[0].url.params["have"] == "3"
    await again.aclose()


async def test_the_same_version_is_not_fetched_again(tmp_path: Path) -> None:
    gateway = Gateway((200, _body(2)), (304, None))
    prompts = gateway.prompts(tmp_path)
    await prompts.refresh()
    current = prompts.current()

    assert await prompts.refresh()

    assert prompts.current() is current
    await prompts.aclose()


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ConnectError("no internet"),
        httpx.ReadTimeout("slow"),
        (401, {"error": {"message": "token refused"}}),
        (503, {"error": {"message": "the gateway could not read the prompt"}}),
        (404, None),
        (200, "not json object"),
    ],
)
async def test_a_failed_fetch_keeps_the_current_set(
    tmp_path: Path, reply: tuple[int, object] | Exception
) -> None:
    gateway = Gateway((200, _body(2)), reply)
    prompts = gateway.prompts(tmp_path)
    await prompts.refresh()

    assert not await prompts.refresh()

    assert prompts.version == 2
    await prompts.aclose()


@pytest.mark.parametrize(
    ("body", "why"),
    [
        (_body(2, sha256="0" * 64), "edited by hand"),
        (_body(2, contract=PROMPT_CONTRACT + 1), "another app's contract"),
        (_body(2, template_set="deepseek-v1"), "another set"),
        (_body(0), "no version number"),
        (_body(2, change=_with_core("Class {grade}. Board: {board}.")), "a field nothing fills"),
        (_body(2, change=_with_core("Use { braces } freely.")), "a stray brace"),
        (
            _body(2, change=lambda p: replace(
                p, parts={**p.parts, "app_block": p.parts["app_block"].replace("<<<APP", "APP:")}
            )),
            "a marker the app reads is gone",
        ),
        (
            _body(2, change=lambda p: replace(
                p, interactions={k: v for k, v in p.interactions.items() if k != "greeting"}
            )),
            "a reply type is missing",
        ),
        (
            _body(2, change=lambda p: replace(p, modules=(*p.modules, "extra"))),
            "a module with no text",
        ),
    ],
)
async def test_a_version_this_app_cannot_use_is_refused(
    tmp_path: Path, body: dict[str, Any], why: str
) -> None:
    gateway = Gateway((200, body))
    prompts = gateway.prompts(tmp_path)

    assert not await prompts.refresh(), why

    assert prompts.current() is BUNDLED, why
    assert not (tmp_path / f"{SET}.json").exists(), why
    await prompts.aclose()


async def test_no_live_version_goes_back_to_the_bundled_set(tmp_path: Path) -> None:
    gateway = Gateway((200, _body(2)), (200, {"version": None}))
    prompts = gateway.prompts(tmp_path)
    await prompts.refresh()
    assert (tmp_path / f"{SET}.json").exists()

    assert await prompts.refresh()

    assert prompts.current() is BUNDLED and prompts.version is None
    assert not (tmp_path / f"{SET}.json").exists()
    await prompts.aclose()


@pytest.mark.parametrize(
    "kept",
    [
        "{not json",
        json.dumps(_body(2, contract=PROMPT_CONTRACT + 1)),
        json.dumps(_body(2, sha256="1" * 64)),
    ],
)
async def test_a_kept_copy_that_does_not_check_out_is_ignored(tmp_path: Path, kept: str) -> None:
    (tmp_path / f"{SET}.json").write_text(kept, encoding="utf-8")

    prompts = Gateway().prompts(tmp_path)

    assert prompts.current() is BUNDLED
    await prompts.aclose()


async def test_an_online_turn_uses_the_fetched_set_and_records_its_version(
    tmp_path: Path,
) -> None:
    gateway = Gateway((200, _body(4, change=_with_core("FETCHED CORE."))))
    prompts = gateway.prompts(tmp_path)
    assert ONLINE_POLICY.online is not None
    policy = replace(
        ONLINE_POLICY,
        online=replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set=SET)),
    )
    tutor = Tutor(chat=AnsweredOnline("Inertia is resistance to change."), policy=policy)
    tutor.service = TurnService(
        tutor.chat, tutor.knowledge, tutor.sessions, policy, tutor.log, online_prompts=prompts
    )

    await tutor.ask("What is inertia?")  # before the fetch: bundled
    await prompts.refresh()
    await tutor.ask("What is mass?")

    first, second = (r.online for r in tutor.chat.requests)
    assert first is not None and second is not None
    assert not first.messages[0].content.startswith("FETCHED CORE.")
    assert second.messages[0].content.startswith("FETCHED CORE.")
    assert tutor.log.records[-1].template_set == "deepseek-v2@v4"
    await prompts.aclose()


async def test_a_dev_checkout_asks_for_dev_and_keeps_its_own_copy(tmp_path: Path) -> None:
    """#79: a developer's checkout tries the dev version; its copy never stands in for prod's."""
    dev = Gateway((200, _body(5, change=_with_core("Dev wording."))))
    prompts = dev.prompts(tmp_path, channel="dev")
    assert await prompts.refresh()
    assert dev.requests[0].url.params["channel"] == "dev"
    assert prompts.current().system.startswith("Dev wording.")
    await prompts.aclose()
    assert (tmp_path / f"{SET}.dev.json").exists() and not (tmp_path / f"{SET}.json").exists()

    # The same folder on prod, offline: dev's copy is not used.
    prod = Gateway(httpx.ConnectError("no internet")).prompts(tmp_path, channel="prod")
    assert prod.version is None and prod.current() is BUNDLED
    await prod.aclose()


def test_an_unknown_channel_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="dev or prod"):
        OnlinePrompts(BUNDLED, url=URL, token="t", cache_dir=tmp_path, channel="staging")
    with pytest.raises(ProfileError, match="dev or prod"):
        PromptSettings(template_set=SET, channel="staging")


async def test_a_release_asks_for_its_own_version_and_never_uses_an_older_one(
    tmp_path: Path,
) -> None:
    """#79 Plan B: an installer built with prod v9 asks for at least v9. A laptop updated from
    v6 never uses its kept v6, even offline: the bundled set is the release's own text."""
    old = Gateway((200, _body(6, change=_with_core("Old wording."))))
    before_update = old.prompts(tmp_path)
    assert await before_update.refresh() and before_update.version == 6
    await before_update.aclose()

    offline = Gateway(httpx.ConnectError("no internet"))
    updated = offline.prompts(tmp_path, min_version=9)
    assert updated.version is None and updated.current() is BUNDLED
    assert not await updated.refresh()
    assert offline.requests[0].url.params["min_version"] == "9"
    await updated.aclose()

    online = Gateway((200, _body(9)), (200, _body(6, change=_with_core("Old wording."))))
    updated = online.prompts(tmp_path, min_version=9)
    assert await updated.refresh() and updated.version == 9
    assert not await updated.refresh()  # an older one (a gateway without min_version) is refused
    assert updated.version == 9
    await updated.aclose()


async def test_a_test_build_or_a_dev_checkout_sends_no_min_version(tmp_path: Path) -> None:
    unpinned = Gateway((200, _body(2)))
    prompts = unpinned.prompts(tmp_path)
    await prompts.refresh()
    assert "min_version" not in unpinned.requests[0].url.params
    await prompts.aclose()

    dev = Gateway((200, _body(3)))
    prompts = dev.prompts(tmp_path, channel="dev", min_version=9)  # release versions are prod's
    assert await prompts.refresh() and prompts.version == 3
    assert "min_version" not in dev.requests[0].url.params
    await prompts.aclose()


def test_a_min_version_that_is_not_a_version_is_refused() -> None:
    with pytest.raises(ProfileError, match="min_version"):
        PromptSettings(template_set=SET, min_version=0)
