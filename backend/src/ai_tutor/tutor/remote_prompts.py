"""The prompts' fixed text, fetched from the gateway so it can change without a new installer
(supabase/README.md, "Online prompt" and "Offline prompt"): the online (DeepSeek) one, and the
offline (Ollama) one.

Which template set an answer uses, best first:

1. the version fetched from the gateway's tutor-prompt function, once it passed every check;
2. the last one that did, kept in the data folder, so a restart without internet keeps it;
3. the set bundled in the app (templates/<name>/), exactly as before this module.

A fetch never delays a question: it runs in the background when the backend starts and every
few hours, and a question uses whichever set is current. Any failure (no internet, the gateway
down, a refused token, a row edited by hand, a version this app cannot fill) is logged and the
current set is kept. Only the gateway saying there is no live version (version null) goes back to
the bundled set, so removing the row in tutor_prompt_active switches every laptop back.

Each version belongs to a channel (#79): a developer's checkout asks for `dev`, to try a change
it stored there; an installed app asks for `prod` ([prompts.online] channel in its profile).

The offline prompt is fetched the same way, whenever the laptop has the gateway and its token,
and kept on disk: the laptop needs internet once, at any check, and then answers offline with it
until a newer one arrives. A question never waits for a fetch, online or offline.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.metadata
import json
import logging
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import ProfileError
from ai_tutor.tutor.prompts import PromptParts, StudentContext, TemplateSet, build_messages

logger = logging.getLogger(__name__)

# What this app can fill and read: the fields in prompts._SYSTEM_FIELDS and _CONTEXT_FIELDS, the
# reply types in interactions.INTERACTIONS, and the markers its replies are read for (<<<APP,
# <<<SUPPORT>>>). Raise it with any change to those, and publish the prompt that needs the change
# under the new number: laptops with this app keep getting this contract's live version.
PROMPT_CONTRACT = 1

CHANNELS = ("dev", "prod")

REFRESH_S = 6 * 3600.0  # how often a running backend asks for a newer version
RETRY_S = 15 * 60.0  # after a failed fetch
FETCH_TIMEOUT_S = 10.0

# The markers the app reads from a reply: a fetched set must keep every one its bundled set has.
_MARKER = re.compile(r"<<<[A-Z_]+(?:>>>)?")

try:
    _APP_VERSION = importlib.metadata.version("ai-tutor-backend")
except importlib.metadata.PackageNotFoundError:
    _APP_VERSION = "unknown"


class PromptRejected(ValueError):
    """A fetched or cached version this app must not use."""


def prompt_url(base_url: str) -> str | None:
    """The tutor-prompt URL beside the gateway's tutor-llm one; None for any other online model
    (a developer's DeepSeek key in dev.toml), which keeps the bundled set."""
    trimmed = base_url.rstrip("/")
    if not trimmed.endswith("/tutor-llm"):
        return None
    return trimmed[: -len("tutor-llm")] + "tutor-prompt"


KINDS = ("online", "offline")


class RemotePrompts:
    """The template set to use now for one kind of answer (`kind`, online or offline):
    `current()`. Bundled until a version is fetched or found in `cache_dir`."""

    def __init__(
        self,
        bundled: TemplateSet,
        *,
        url: str,
        token: str,
        cache_dir: Path,
        channel: str = "prod",
        min_version: int | None = None,
        client: httpx.AsyncClient | None = None,
        refresh_s: float = REFRESH_S,
        retry_s: float = RETRY_S,
        kind: str = "online",
    ) -> None:
        if kind not in KINDS:
            raise ValueError(f"kind: expected online or offline, not {kind!r}")
        section = "prompts.online" if kind == "online" else "prompts"
        if channel not in CHANNELS:
            raise ProfileError(f"{section}.channel: expected dev or prod, not {channel!r}")
        self._kind = kind
        # How the log names it: "Online prompt: deepseek-v2@v5", "Offline prompt: poc-v1@v2".
        self._label = f"{kind.capitalize()} prompt"
        self._bundled = bundled
        self._current = bundled
        self._version: int | None = None
        self._url = url
        self._channel = channel
        # A release installer's own prod version (#79): the gateway serves at least this one,
        # and an older one, cached or fetched, is never used: the bundled set is this release's
        # text. Only prod has release versions, so a dev checkout ignores it.
        self._min_version = min_version if channel == "prod" else None
        # Each channel keeps its own copy, so switching a checkout to prod never starts on dev's.
        # Prod keeps the name it had before channels, so installed laptops keep their copy.
        suffix = "" if channel == "prod" else f".{channel}"
        self._cache = cache_dir / f"{bundled.name}{suffix}.json"
        self._client = client or httpx.AsyncClient(
            timeout=FETCH_TIMEOUT_S,
            headers={"Authorization": f"Bearer {token}", "X-Tutor-App-Version": _APP_VERSION},
        )
        self._owns_client = client is None
        self._refresh_s = refresh_s
        self._retry_s = retry_s
        self._task: asyncio.Task[None] | None = None
        self._load_cache()

    def current(self) -> TemplateSet:
        return self._current

    @property
    def version(self) -> int | None:
        """The fetched version in use; None while the bundled set is."""
        return self._version

    def start(self) -> None:
        """Fetches now and every `refresh_s` in the background, until aclose()."""
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"{self._kind}-prompts")

    async def aclose(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if self._owns_client:
            await self._client.aclose()

    async def refresh(self) -> bool:
        """Asks the gateway for the live version. True when the answer was used (a new version,
        the same one, or none live); False when it failed and the current set was kept."""
        try:
            response = await self._client.get(
                self._url,
                params={
                    "set": self._bundled.name,
                    "contract": str(PROMPT_CONTRACT),
                    "channel": self._channel,
                    **({"min_version": str(self._min_version)}
                       if self._min_version is not None else {}),
                    **({"have": str(self._version)} if self._version is not None else {}),
                },
            )
        except httpx.HTTPError as error:
            log_event(
                logger, "prompts.fetch_failed", f"{self._label} not fetched: {type(error).__name__}",
                level=logging.INFO, error=type(error).__name__,
            )
            return False
        if response.status_code == 304:
            return True
        if response.status_code != 200:
            log_event(
                logger, "prompts.fetch_failed",
                f"{self._label} not fetched: the gateway said {response.status_code}",
                level=logging.WARNING, status=response.status_code,
            )
            return False
        try:
            body = response.json()
            if isinstance(body, Mapping) and body.get("version") is None:
                self._use_bundled()
                return True
            version, templates = self._accept(body)
        except (PromptRejected, ValueError) as error:
            log_event(
                logger, "prompts.rejected", f"{self._label} refused, kept the current one: {error}",
                level=logging.WARNING, error=str(error)[:300],
            )
            return False
        if version != self._version:
            self._use(version, templates)
            self._save(body)
        return True

    async def _run(self) -> None:
        while True:
            try:
                ok = await self.refresh()
            except Exception as error:  # noqa: BLE001 - the loop must outlive any one failure
                log_event(
                    logger, "prompts.fetch_failed", f"{self._label} not fetched: {error!r}",
                    level=logging.WARNING, error=type(error).__name__,
                )
                ok = False
            await asyncio.sleep(self._refresh_s if ok else self._retry_s)

    def _accept(self, body: object) -> tuple[int, TemplateSet]:
        """The version and its set, or PromptRejected saying why this app must not use it."""
        if not isinstance(body, Mapping):
            raise PromptRejected("expected an object")
        version = body.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise PromptRejected("version: expected a positive number")
        if self._min_version is not None and version < self._min_version:
            raise PromptRejected(
                f"version {version} is older than v{self._min_version}, which this release was "
                "built with: its bundled prompt is that text"
            )
        if body.get("template_set") != self._bundled.name:
            raise PromptRejected(f"template_set: expected {self._bundled.name!r}")
        if body.get("contract") != PROMPT_CONTRACT:
            raise PromptRejected(
                f"contract {body.get('contract')!r}: this app fills contract {PROMPT_CONTRACT}"
            )
        try:
            parts = PromptParts.from_json(body.get("content"))
        except ValueError as error:
            raise PromptRejected(f"content: {error}") from error
        if parts.sha256() != body.get("sha256"):
            raise PromptRejected("sha256 does not match its content (was the row edited by hand?)")
        try:
            templates = TemplateSet.from_stored(
                f"{self._bundled.name}@v{version}", parts, modular=self._bundled.modular
            )
        except ValueError as error:
            raise PromptRejected(f"content: {error}") from error
        try:
            templates.check()
        except ProfileError as error:
            raise PromptRejected(str(error)) from error
        missing = _markers(self._bundled) - _markers(templates)
        if missing:
            raise PromptRejected(f"the app reads {', '.join(sorted(missing))}, which it lacks")
        check_buildable(templates)
        return version, templates

    def _use(self, version: int, templates: TemplateSet) -> None:
        previous = self._version
        self._current, self._version = templates, version
        log_event(
            logger, "prompts.version", f"{self._label}: {templates.name}",
            template_set=self._bundled.name, version=version, previous=previous,
        )

    def _use_bundled(self) -> None:
        if self._version is not None:
            log_event(
                logger, "prompts.version", f"{self._label}: bundled {self._bundled.name}",
                template_set=self._bundled.name, version=None, previous=self._version,
            )
        self._current, self._version = self._bundled, None
        with contextlib.suppress(OSError):
            self._cache.unlink(missing_ok=True)

    def _load_cache(self) -> None:
        try:
            body = json.loads(self._cache.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            log_event(
                logger, "prompts.cache_unreadable", f"Kept {self._kind} prompt unreadable: {error}",
                level=logging.WARNING,
            )
            return
        try:
            version, templates = self._accept(body)
        except PromptRejected as error:
            # Such as a copy fetched for the contract of an app since updated: the next fetch
            # gets this app's.
            log_event(
                logger, "prompts.rejected", f"Kept {self._kind} prompt not used: {error}",
                level=logging.INFO, error=str(error)[:300],
            )
            return
        self._use(version, templates)

    def _save(self, body: Mapping[str, Any]) -> None:
        """Written to a temporary file first, so a crash mid-write never leaves half a copy."""
        try:
            self._cache.parent.mkdir(parents=True, exist_ok=True)
            partial = self._cache.with_suffix(".json.tmp")
            partial.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            os.replace(partial, self._cache)
        except OSError as error:
            log_event(
                logger, "prompts.cache_failed", f"{self._label} not kept on disk: {error}",
                level=logging.WARNING,
            )


# The online prompt's name since #79; code and tests written before the offline prompt use it.
OnlinePrompts = RemotePrompts


def _markers(templates: TemplateSet) -> set[str]:
    texts = [templates.system, templates.context, *templates.interactions.values()]
    return {marker for text in texts for marker in _MARKER.findall(text)}


def check_buildable(templates: TemplateSet) -> None:
    """Builds a question's messages for every reply type, as a turn would: a stray brace that
    check() cannot see would otherwise fail every online question."""
    student = StudentContext(student="s", facts="f")
    for interaction in [*templates.interactions, ""]:
        try:
            build_messages(
                templates, grade=8, subject="science", question="q", excerpts="e", history="h",
                student=student, teaching_notes="n", interaction=interaction, app_note="a",
            )
            build_messages(templates, grade=8, subject=None, question="q", excerpts="e")
        except (KeyError, IndexError, ValueError) as error:
            raise PromptRejected(f"a question's prompt cannot be built: {error!r}") from error
