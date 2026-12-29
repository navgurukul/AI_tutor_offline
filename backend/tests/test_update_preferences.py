from __future__ import annotations

import asyncio

from starlette.requests import Request

from ai_tutor.api.routes.v2 import updates


def local_request(origin: str = "http://127.0.0.1:8756") -> Request:
    return Request({
        "type": "http", "http_version": "1.1", "method": "PUT", "scheme": "http",
        "server": ("127.0.0.1", 8756), "client": ("127.0.0.1", 12345),
        "path": "/api/v2/updates", "raw_path": b"/api/v2/updates", "query_string": b"",
        "headers": [(b"origin", origin.encode("ascii"))],
    })


def test_update_preference_defaults_on_and_can_be_disabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("AITUTOR_UPDATE_PREFERENCES_PATH", str(tmp_path / "config" / "updates.json"))
    assert asyncio.run(updates.get_update_preference()) == {"automatic_enabled": True}
    saved = asyncio.run(updates.put_update_preference(
        updates.UpdatePreference(automatic_enabled=False), local_request()
    ))
    assert saved == {"automatic_enabled": False}
    assert asyncio.run(updates.get_update_preference()) == saved


def test_update_preference_rejects_malformed_file(tmp_path, monkeypatch) -> None:
    path = tmp_path / "updates.json"
    path.write_text('{"schema":1,"automatic_enabled":"false"}', encoding="utf-8")
    monkeypatch.setenv("AITUTOR_UPDATE_PREFERENCES_PATH", str(path))
    try:
        asyncio.run(updates.get_update_preference())
    except Exception as error:
        assert getattr(error, "status_code", None) == 500
    else:
        raise AssertionError("malformed update preference was accepted")


def test_manual_update_control_reports_unavailable_when_launcher_is_not_packaged(monkeypatch) -> None:
    monkeypatch.delenv("AITUTOR_LAUNCHER_PATH", raising=False)
    result = asyncio.run(updates.check_updates(local_request()))
    assert result["status"] == "unavailable"


def test_update_actions_reject_cross_origin_requests() -> None:
    try:
        asyncio.run(updates.check_updates(local_request("https://attacker.example")))
    except Exception as error:
        assert getattr(error, "status_code", None) == 403
    else:
        raise AssertionError("cross-origin update action was accepted")
