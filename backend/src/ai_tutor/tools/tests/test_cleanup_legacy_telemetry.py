"""The legacy telemetry cleanup: a dry run by default, and only laptops whose rows are all in Postgres."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from ai_tutor.tools import cleanup_legacy_telemetry as cleanup

NOW = datetime(2027, 1, 30, tzinfo=UTC)
OLD = (NOW - timedelta(days=40)).isoformat()
RECENT = (NOW - timedelta(days=2)).isoformat()
DONE = (NOW - timedelta(days=30)).isoformat()


class Project:
    """A project's REST and Storage APIs: sources by laptop, and each laptop's folder."""

    def __init__(self, sources: dict[str, list[str | None]], folders: dict[str, list[dict[str, Any]]]) -> None:
        self.sources = sources
        self.folders = folders
        self.requests: list[tuple[str, str]] = []
        self.deleted: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        if request.url.path == "/rest/v1/telemetry_sync_sources":
            return httpx.Response(200, json=[
                {"device_id": device, "source_id": f"{device}-{i}", "backfilled_at": done}
                for device, dones in self.sources.items() for i, done in enumerate(dones)
            ])
        if request.url.path == "/storage/v1/object/list/telemetry":
            return httpx.Response(200, json=self.folders.get(json.loads(request.content)["prefix"], []))
        if request.method == "DELETE" and request.url.path == "/storage/v1/object/telemetry":
            self.deleted += json.loads(request.content)["prefixes"]
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    def client(self) -> httpx.Client:
        return httpx.Client(base_url="https://x.supabase.co", transport=httpx.MockTransport(self.handle))


def legacy(updated: str, name: str = "telemetry.db") -> dict[str, Any]:
    return {"name": name, "updated_at": updated, "metadata": {"size": 1234}}


def project() -> Project:
    return Project(
        sources={"ready": [DONE, DONE], "draining": [DONE, None], "recent": [DONE], "none-stored": [DONE]},
        folders={
            "ready": [legacy(OLD), legacy(OLD, "export-20261201T000000000Z.zip")],
            "draining": [legacy(OLD)],
            "recent": [legacy(RECENT)],
            "none-stored": [],
        },
    )


def test_only_a_laptop_whose_databases_are_all_backfilled_and_whose_file_is_old_is_listed() -> None:
    plans = {p.device_id: p for p in cleanup.plan(project().client(), now=NOW)}
    assert [f.name for f in plans["ready"].files] == ["telemetry.db"] and plans["ready"].reason == ""
    assert "not backfilled" in plans["draining"].reason and plans["draining"].files == []
    assert "less than 14 days" in plans["recent"].reason and plans["recent"].files == []
    assert plans["none-stored"].reason == "nothing to delete"


def test_zips_are_listed_only_when_asked_for_and_one_laptop_can_be_chosen() -> None:
    plans = cleanup.plan(project().client(), now=NOW, include_zips=True, device="ready")
    assert [p.device_id for p in plans] == ["ready"]
    assert [f.name for f in plans[0].files] == ["telemetry.db", "export-20261201T000000000Z.zip"]
    assert cleanup.plan(project().client(), now=NOW, min_age_days=1, device="recent")[0].files


class _Clock:
    @staticmethod
    def now(tz: Any = None) -> datetime:
        return NOW

    fromisoformat = staticmethod(datetime.fromisoformat)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cleanup, "datetime", _Clock)


def test_a_dry_run_deletes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    fake = project()
    assert cleanup.main([], client=fake.client()) == 0
    out = capsys.readouterr().out
    assert "would delete  ready/telemetry.db" in out and "dry run: nothing was deleted" in out
    assert fake.deleted == [] and not [r for r in fake.requests if r[0] == "DELETE"]


def test_apply_deletes_only_what_was_listed() -> None:
    fake = project()
    assert cleanup.main(["--apply", "--yes"], client=fake.client()) == 0
    assert fake.deleted == ["ready/telemetry.db"]  # not the zip, not the laptops that are not ready


def test_apply_asks_first(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = project()
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert cleanup.main(["--apply"], client=fake.client()) == 1
    assert fake.deleted == []


def test_the_service_key_is_needed(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    assert cleanup.main([]) == 2
    assert "SUPABASE_URL" in capsys.readouterr().err
