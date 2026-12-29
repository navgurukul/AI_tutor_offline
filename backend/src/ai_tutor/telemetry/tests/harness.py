"""The scenario harness: the real app, with a scripted online model and a scripted local model.

`Harness` starts `create_app` with telemetry on and a hybrid chat model whose two children are
`Scripted` models (registered as the provider `tel_scripted`), so a test says what each model does
(answer, fail, hang, answer nothing) and then asks questions through the real HTTP stack, the real
TurnService, the real hybrid model and the real recorder. A fake retriever is the sample knowledge base.
"""

import json
import sqlite3
import sys
import types
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.common.errors import ModelUnavailable, TutorError
from ai_tutor.common.profile import Profile
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm.ports import ChatCapabilities, ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.telemetry.constants import NETWORK_HINT, NOT_SET_UP_HINT

REPLY = "Inertia is the tendency of an object to keep doing what it is already doing."
QUESTION = "What is inertia?"
CANARY_NAME = "Zorblax-Canary-Name"
CANARY_QUERY = "What is inertia, asks zq9canaryquery"
CANARY_ANSWER = "zq9canaryanswer Inertia is the tendency of an object to keep doing what it is already doing."
CANARY_MEMORY = "zq9canarymemory"
CANARY_CHUNK_WORD = "inertia"  # the sample passage text itself is the chunk canary, read from the trace


def network_error() -> TutorError:
    return ModelUnavailable("The online AI model can't be reached.", NETWORK_HINT)


def limit_error() -> TutorError:
    error = ModelUnavailable("The online AI model couldn't answer that.", "Please ask again.")
    error.retry_after_s = 0.0
    return error


def token_error() -> TutorError:
    error = ModelUnavailable("The online AI model isn't set up on this laptop.", NOT_SET_UP_HINT)
    error.retry_after_s = 3600.0
    return error


def upstream_error() -> TutorError:
    return ModelUnavailable("The online AI model couldn't answer that.", "Please ask again.")


class Scripted:
    """A chat model that does what its script says, one entry per question; the last repeats.

    Entries: "ok", "hang", "empty", "slow", ("raise", error), ("after", words, error).
    """

    def __init__(self, id: str, reply: str = REPLY, usage: UsageReport | None = None) -> None:
        self.id = id
        self.capabilities = ChatCapabilities(True, False, 4096, False)
        self.reply = reply
        self.script: list[Any] = ["ok"]
        self.calls: list[ChatRequest] = []
        self.usage = usage

    def will(self, *entries: Any) -> "Scripted":
        self.script = list(entries)
        return self

    async def warm(self) -> None: ...

    async def prime(self, system_prefix: str) -> bool:
        return True

    async def online_ready(self) -> bool:
        return True

    async def health(self) -> ComponentHealth:
        return ComponentHealth("ready")

    async def aclose(self) -> None: ...

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        import asyncio

        index = min(len(self.calls), len(self.script) - 1)
        self.calls.append(request)
        entry = self.script[index]
        kind = entry if isinstance(entry, str) else entry[0]
        if kind == "raise":
            raise entry[1]
        if kind == "hang":
            await asyncio.sleep(30)
        words = self.reply.split(" ")
        if kind == "empty":
            words = []
        if kind == "after":
            for count, word in enumerate(words):
                if count == entry[1]:
                    raise entry[2]
                yield TextDelta(word + " ")
        else:
            for word in words:
                await asyncio.sleep(0.15 if kind == "slow" else 0.002)
                yield TextDelta(word + " ")
        yield Completed(self.usage or UsageReport(120, max(len(words), 1), None, None, None), "stop")


import itertools

_names = itertools.count(1)


@dataclass
class Harness:
    client: TestClient
    directory: Path
    online: Scripted
    local: Scripted
    log_dir: Path
    profile_ids: list[str] = field(default_factory=list)

    @property
    def app(self) -> Any:
        return self.client.app

    def profile(self, name: str | None = None, class_level: int = 9, **body: Any) -> str:
        if name is None:
            name = f"{CANARY_NAME}-{next(_names)}"
        response = self.client.post("/api/v2/profiles", json={"name": name, "class": class_level, **body})
        assert response.status_code == 201, response.text
        pid = str(response.json()["profile_id"])
        self.profile_ids.append(pid)
        return pid

    def agree(self, profile_id: str) -> None:
        response = self.client.put(f"/api/v2/profiles/{profile_id}/privacy", json={"version": "2026-11-25-draft", "choice": "agreed"})
        assert response.status_code in (200, 204), response.text

    def session(self, profile_id: str, subject: str | None = "science") -> str:
        response = self.client.post(f"/api/v2/profiles/{profile_id}/sessions", json={"subject": subject})
        assert response.status_code == 201, response.text
        return str(response.json()["session_id"])

    def ask(self, profile_id: str, session_id: str | None, question: str = QUESTION, **body: Any) -> dict[str, Any]:
        """One question; returns the final `completed`/`error` data. The turn's id is in the result."""
        url = f"/api/v2/profiles/{profile_id}/" + (f"sessions/{session_id}/" if session_id else "") + "turns"
        response = self.client.post(url, json={"question": question, **body})
        events = []
        for block in response.text.strip().split("\n\n"):
            if block.strip():
                fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
                events.append((fields.get("event"), json.loads(fields.get("data", "null"))))
        started = next((data for name, data in events if name == "turn.started"), None)
        return {"events": events, "turn_id": started["turn_id"] if started else None, "status": response.status_code,
                "session_id": started["session_id"] if started else session_id}

    def interrupt(self, profile_id: str, session_id: str | None = None, question: str = QUESTION) -> str:
        """Asks a question and stops reading the answer after its first words, as a student who
        presses Stop does; returns the turn's id. (TestClient cannot stop a stream mid-way.)"""
        from ai_tutor.tutor.turns import AnswerDelta

        turns = self.app.state.services.turns

        async def stop_early() -> str:
            accepted = await turns.start(profile_id, session_id, question)
            stream = turns.run(accepted)
            async for event in stream:
                if isinstance(event, AnswerDelta):
                    break
            await stream.aclose()
            return str(accepted.turn_id)

        return str(self.client.portal.call(stop_early))  # type: ignore[union-attr]

    def flush(self) -> None:
        """Waits until the writer has written everything queued."""
        hub = self.app.state.telemetry.hub
        assert hub.flush(), "telemetry writer did not drain"

    def rows(self, sql: str, *params: Any, db: str = "telemetry.db") -> list[dict[str, Any]]:
        self.flush()
        conn = sqlite3.connect(self.directory / db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    def turn(self, turn_id: str) -> dict[str, Any]:
        rows = self.rows("SELECT * FROM turns WHERE turn_id = ?", turn_id)
        assert len(rows) == 1, f"no telemetry row for {turn_id}"
        return rows[0]

    def log_lines(self, name: str = "backend.log") -> list[dict[str, Any]]:
        path = self.log_dir / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def make_profile(
    telemetry: Mapping[str, Any] | None = None, logging: Mapping[str, Any] | None = None, *,
    memory: bool = False,
) -> Profile:
    sections: dict[str, Any] = {
        "chat_model": {
            "provider": "hybrid", "first_token_timeout_s": 0.3, "cooldown_s": 60.0, "word_timeout_s": 2.0,
            "primary": {"provider": "tel_scripted", "name": "online"},
            "fallback": {"provider": "tel_scripted", "name": "local"},
        },
        "knowledge_base": {"provider": "tel_kb"},
        "generation": {"temperature": 0.3, "max_tokens": 200, "online": {"max_tokens": 200}},
        "context": {
            "passages": 2, "budget_chars": 1000, "passage_max_chars": 600, "history_turns": 1,
            "online": {"passages": 4, "budget_chars": 3000, "passage_max_chars": 900, "history_turns": 3},
        },
        "prompts": {"template_set": "poc-v1", "online": {"template_set": "deepseek-v2"}},
        "logging": {"file": True, "debug_log": True, "console": "off", "turn_csv": False, **(logging or {})},
        "memory": {"enabled": memory},
    }
    if telemetry is not None:
        sections["telemetry"] = {"enabled": True, **telemetry}
    return Profile("test", sections)


SCRIPTS: dict[str, Scripted] = {}


class SlowRetriever:
    """The sample knowledge base, taking a measurable few milliseconds as a real search does."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def retrieve(self, query: Any) -> Any:
        import asyncio

        from ai_tutor.rag.ports import RetrievalResult

        await asyncio.sleep(0.004)
        found = await self._inner.retrieve(query)
        return RetrievalResult(found.passages, max(found.retrieval_ms, 4))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _install_provider() -> None:
    module = types.ModuleType("ai_tutor.llm.providers.tel_scripted")

    def create_chat_model(settings: Mapping[str, Any], ctx: Any) -> Scripted:
        return SCRIPTS[str(settings["name"])]

    module.create_chat_model = create_chat_model  # type: ignore[attr-defined]
    sys.modules["ai_tutor.llm.providers.tel_scripted"] = module

    kb = types.ModuleType("ai_tutor.rag.providers.tel_kb")

    def create_knowledge_base(settings: Mapping[str, Any], ctx: Any) -> SlowRetriever:
        from ai_tutor.rag.providers.sample import create_knowledge_base as sample

        return SlowRetriever(sample({"max_distance": 0.95}, ctx))

    kb.create_knowledge_base = create_knowledge_base  # type: ignore[attr-defined]
    sys.modules["ai_tutor.rag.providers.tel_kb"] = kb


@contextmanager
def harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, telemetry: Mapping[str, Any] | None = None,
    logging: Mapping[str, Any] | None = None, memory: bool = False, packaged: bool = False,
    exact: Mapping[str, Any] | None = None, before: Callable[[Path, Path], None] | None = None,
) -> Iterator[Harness]:
    """`packaged` runs it as an installed app; `exact` is the whole [telemetry] section, as
    given (the default adds trace_capture "all"); `before(telemetry_dir, log_dir)` runs first."""
    _install_provider()
    directory = tmp_path / "telemetry"
    log_dir = tmp_path / "logs"
    monkeypatch.setenv("AITUTOR_TELEMETRY_DIR", str(directory))
    monkeypatch.setenv("AITUTOR_LOG_DIR", str(log_dir))
    monkeypatch.delenv("AITUTOR_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("PACKAGED", raising=False)
    if packaged:
        monkeypatch.setenv("PACKAGED", "1")
    if before is not None:
        directory.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)
        before(directory, log_dir)
    SCRIPTS["online"] = Scripted("tel:online", usage=UsageReport(300, 30, None, None, None, cached_prompt_tokens=100))
    SCRIPTS["local"] = Scripted("tel:local", usage=UsageReport(200, 20, 120, 800, 5))
    if exact is not None:
        section: Mapping[str, Any] | None = exact
    elif telemetry is not None:
        section = {"enabled": True, "trace_capture": "all", "janitor_interval_s": 3600, "sync": False, **telemetry}
    else:
        section = None
    profile = make_profile(None, logging, memory=memory)
    if section is not None:
        profile.sections["telemetry"] = dict(section)
    app = create_app(profile)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Harness(client, directory, SCRIPTS["online"], SCRIPTS["local"], log_dir)
