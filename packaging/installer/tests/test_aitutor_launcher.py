"""Command line dispatch for the launcher, without starting external processes."""

from __future__ import annotations

import sys
import types
import io
import json
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_launcher as launcher


def test_install_pending_is_recognized_and_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(sys, "argv", ["aitutor_launcher.py", "--install-pending"])
    monkeypatch.setattr(launcher, "_install_pending_update", lambda: calls.append("install") or 0)
    monkeypatch.setattr(launcher, "run", lambda _no_browser: pytest.fail("run must not start"))

    assert launcher.main() == 0
    assert calls == ["install"]


def test_install_pending_failure_code_is_propagated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["aitutor_launcher.py", "--install-pending"])
    monkeypatch.setattr(launcher, "WINDOWS", False)
    assert launcher._install_pending_update() == 1
    monkeypatch.setattr(launcher, "_install_pending_update", lambda: 7)

    assert launcher.main() == 7


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--check"], ("check", False)),
        (["--check", "--models"], ("check", True)),
        (["--no-browser"], ("run", True)),
    ],
)
def test_normal_dispatch_without_install_pending(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], expected: tuple[str, bool]
) -> None:
    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(sys, "argv", ["aitutor_launcher.py", *argv])
    monkeypatch.setattr(launcher, "check", lambda models: calls.append(("check", models)) or 0)
    monkeypatch.setattr(launcher, "run", lambda no_browser: calls.append(("run", no_browser)) or 0)

    assert launcher.main() == 0
    assert calls == [expected]


@pytest.mark.parametrize(
    ("argv", "target", "result"),
    [
        (["--download-models"], "download_models", 0),
        (["--enroll"], "enroll", 0),
    ],
)
def test_existing_command_flags_still_dispatch(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], target: str, result: int
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(sys, "argv", ["aitutor_launcher.py", *argv])
    monkeypatch.setattr(launcher, "setup_logging", lambda: None)
    monkeypatch.setattr(launcher, target, lambda *args: calls.append(target) or result)

    assert launcher.main() == result
    assert calls == [target]


def test_pending_update_handoff_uses_native_broker_and_installation_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[object] = []
    data_dir = tmp_path / "user-data"
    cache = data_dir / "cache" / "updates"
    cache.mkdir(parents=True)
    sidecar = cache / "release.sha256.release.json"
    sidecar.write_text("{}", encoding="utf-8")

    class FakeBroker:
        def handoff(self, path: Path) -> None:
            calls.append(("handoff", path))

    monkeypatch.setattr(launcher, "WINDOWS", True)
    monkeypatch.setattr(launcher, "APP", tmp_path / "Programs" / "AITutor")
    monkeypatch.setattr(launcher, "DATA", data_dir)
    monkeypatch.setitem(sys.modules, "aitutor_supervisor_broker", types.SimpleNamespace(
        start_broker=lambda root, installation_id, actual_data, lock: calls.append(
            ("start", root, installation_id, actual_data, lock)
        ) or FakeBroker()
    ))
    monkeypatch.setitem(sys.modules, "aitutor_update_engine", types.SimpleNamespace(
        load_or_create_installation_id=lambda actual_data: calls.append(("identity", actual_data)) or "id-1"
    ))

    assert launcher._install_pending_update() == 0
    assert calls == [
        ("identity", data_dir),
        ("start", tmp_path / "Programs" / "AITutor", "id-1", data_dir,
         tmp_path / "Programs" / ".aitutor-update.lock"),
        ("handoff", sidecar),
    ]


def test_pending_update_handoff_refuses_when_broker_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    data_dir = tmp_path / "user-data"
    cache = data_dir / "cache" / "updates"
    cache.mkdir(parents=True)
    (cache / "release.release.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(launcher, "WINDOWS", True)
    monkeypatch.setattr(launcher, "DATA", data_dir)
    monkeypatch.setitem(sys.modules, "aitutor_supervisor_broker", types.SimpleNamespace(
        start_broker=lambda *_args: (_ for _ in ()).throw(OSError("blocked by policy"))
    ))
    monkeypatch.setitem(sys.modules, "aitutor_update_engine", types.SimpleNamespace(
        load_or_create_installation_id=lambda _data: "id-1"
    ))

    assert launcher._install_pending_update() == 1


def test_startup_falls_back_to_offline_app_when_pending_handoff_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(launcher, "WINDOWS", True)
    monkeypatch.setattr(launcher, "setup_logging", lambda: None)
    monkeypatch.setattr(launcher, "_pending_update_sidecar", lambda: tmp_path / "release.release.json")
    monkeypatch.setattr(launcher, "_install_pending_update", lambda: 1)
    monkeypatch.setattr(launcher, "find_browser", lambda: None)
    monkeypatch.setattr(launcher, "first_instance", lambda: True)
    monkeypatch.setattr(launcher, "stop_leftovers", lambda: None)
    monkeypatch.setattr(launcher, "answers", lambda _url: False)
    monkeypatch.setattr(launcher, "Stack", lambda: calls.append("stack") or types.SimpleNamespace(
        online_setup=None, stop=lambda: calls.append("stack-stopped")
    ))
    monkeypatch.setattr(launcher, "set_up_online_in_background", lambda: None)
    monkeypatch.setattr(launcher.models, "pending", lambda *_args: False)
    monkeypatch.setattr(launcher, "model_groups", lambda: [])
    monkeypatch.setattr(launcher, "with_splash", lambda fn, _downloading: fn(launcher.Quiet()))
    monkeypatch.setattr(launcher, "get_ready", lambda *_args: None)
    monkeypatch.setattr(launcher, "open_window", lambda _browser: "window")
    monkeypatch.setattr(launcher, "wait_for_window_to_close", lambda _window: calls.append("window-ready"))
    monkeypatch.setattr(launcher, "_start_update_worker", lambda: None)

    assert launcher.run(no_browser=False) == 0
    assert calls == ["stack", "window-ready", "stack-stopped"]


def test_startup_hands_pending_update_off_before_starting_application(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(launcher, "WINDOWS", True)
    monkeypatch.setattr(launcher, "setup_logging", lambda: None)
    monkeypatch.setattr(launcher, "_pending_update_sidecar", lambda: tmp_path / "release.release.json")
    monkeypatch.setattr(launcher, "_install_pending_update", lambda: calls.append("handoff") or 0)
    monkeypatch.setattr(launcher, "find_browser", lambda: pytest.fail("application must not start"))

    assert launcher.run(no_browser=False) == 0
    assert calls == ["handoff"]


def test_new_enrollment_uses_stable_device_id(monkeypatch: pytest.MonkeyPatch,
                                              tmp_path: Path) -> None:
    class JsonResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    captured: list[dict[str, str]] = []

    def open_url(request, timeout):
        assert timeout == launcher.ENROLL_TIMEOUT_S
        captured.append(json.loads(request.data))
        return JsonResponse(b'{"token":"new-token"}')

    monkeypatch.setattr(launcher, "DATA", tmp_path)
    monkeypatch.setattr(launcher, "ONLINE", tmp_path / "config" / "online.json")
    monkeypatch.setattr(launcher, "GATEWAY", "https://example.test/functions/v1")
    monkeypatch.setattr(launcher.socket, "gethostname", lambda: "new-test-device")
    monkeypatch.setattr(launcher.urllib.request, "urlopen", open_url)

    assert launcher.enroll() is True
    canonical_id = launcher.laptop_id()
    stored = json.loads(launcher.ONLINE.read_text(encoding="utf-8"))
    assert canonical_id is not None
    assert captured == [{"install_id": canonical_id, "label": "new-test-device"}]
    assert stored["install_id"] == canonical_id
    assert stored["token"] == "new-token"


def test_existing_enrollment_id_and_token_are_not_rotated(monkeypatch: pytest.MonkeyPatch,
                                                          tmp_path: Path) -> None:
    legacy_id = "a" * 32
    online_path = tmp_path / "config" / "online.json"
    online_path.parent.mkdir(parents=True)
    existing = {
        "install_id": legacy_id,
        "label": "legacy-device",
        "gateway": "https://example.test/functions/v1",
        "token": "existing-token",
    }
    online_path.write_text(json.dumps(existing), encoding="utf-8")
    monkeypatch.setattr(launcher, "DATA", tmp_path)
    monkeypatch.setattr(launcher, "ONLINE", online_path)
    monkeypatch.setattr(launcher, "GATEWAY", existing["gateway"])
    monkeypatch.setattr(launcher.socket, "gethostname", lambda: "legacy-device")
    monkeypatch.setattr(launcher, "laptop_id", lambda: legacy_id)
    monkeypatch.setattr(launcher.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: pytest.fail("existing token must be retained"))

    assert launcher.enroll() is True
    assert json.loads(online_path.read_text(encoding="utf-8")) == existing
