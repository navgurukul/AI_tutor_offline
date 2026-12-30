"""Side-by-side version folders (#149): what the Windows payload builds, what Setup installs, and
where the launcher finds Python, the packages and Ollama. A Mac payload stays flat."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend" / "tools" / "payload"))
sys.path.insert(0, str(REPO / "packaging" / "installer" / "start"))
sys.path.insert(0, str(REPO / "packaging" / "installer" / "launcher"))
import aitutor_launcher as launcher
import aitutor_start as starter
import build_payload as payload

SCRIPT = (REPO / "packaging" / "installer" / "AITutor.iss").read_text(encoding="utf-8")
WHEELS = "fastapi==0.142.2 \\\n    --hash=sha256:aaa\nnumpy==2.2.6 \\\n    --hash=sha256:bbb\n"


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(payload.Target, "name", "windows")
    monkeypatch.setattr(payload, "app_version", lambda: "1.2.0")
    monkeypatch.setattr(payload, "runtime_id", lambda: "abc123def456")


def test_the_windows_payload_puts_each_part_in_its_folder(windows, tmp_path: Path) -> None:
    target = payload.Target
    assert target.app_dir(tmp_path) == tmp_path / "app-1.2.0"
    assert target.app_site_packages(tmp_path) == tmp_path / "app-1.2.0" / "site-packages"
    assert target.runtime_dir(tmp_path) == tmp_path / "runtime-abc123def456"
    assert target.site_packages(tmp_path) == tmp_path / "runtime-abc123def456" / "site-packages"
    expected = target.expected_files()
    for relative in ("python/pythonw.exe", "start/aitutor_start.py", "start/aitutor.ico",
                     "current.json", "runtime-abc123def456/site-packages/sqlite_vec/vec0.dll",
                     "app-1.2.0/web/index.html", "app-1.2.0/launcher/aitutor_launcher.py",
                     "app-1.2.0/config/models.json"):
        assert relative in expected
    assert "launcher/aitutor_launcher.py" in expected  # the stub, for pins made before #149
    assert not [relative for relative in expected if relative.startswith("web/")
                or relative.startswith("launcher/") and relative != "launcher/aitutor_launcher.py"]


def test_a_mac_payload_stays_flat(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(payload.Target, "name", "macos")
    site = tmp_path / "python" / "lib" / "python3.12" / "site-packages"
    assert payload.Target.app_dir(tmp_path) == payload.Target.runtime_dir(tmp_path) == tmp_path
    assert payload.Target.site_packages(tmp_path) == site
    assert payload.Target.app_site_packages(tmp_path) == site
    assert payload.Target.expected_files() == payload.MACOS_EXPECTED_FILES
    assert "launcher/aitutor_launcher.py" in payload.MACOS_EXPECTED_FILES


def test_the_runtime_id_follows_the_wheels_and_ollama_only(monkeypatch) -> None:
    monkeypatch.setattr(payload.Target, "name", "windows")
    pinned = {"ollama": {"version": "0.30.0", "sha256": "ccc"}, "python": {"version": "3.12.15"}}
    monkeypatch.setattr(payload, "pins", lambda: pinned)

    def runtime_id(wheels: str) -> str:
        monkeypatch.setattr(payload, "requirements", lambda: wheels)
        return payload.runtime_id.__wrapped__()

    first = runtime_id(WHEELS)
    assert len(first) == 12
    assert runtime_id("# uv export ... /another/checkout\n" + WHEELS) == first
    assert runtime_id(WHEELS.replace("numpy==2.2.6", "numpy==2.3.0")) != first
    assert runtime_id(WHEELS.replace("sha256:bbb", "sha256:bbc")) != first
    pinned["python"]["version"] = "3.12.16"  # the same ABI: wheels built for 3.12 still fit
    assert runtime_id(WHEELS) == first
    pinned["python"]["version"] = "3.13.1"
    assert runtime_id(WHEELS) != first
    pinned["python"]["version"] = "3.12.15"
    pinned["ollama"]["version"] = "0.31.0"
    assert runtime_id(WHEELS) != first


def test_the_layout_the_payload_writes_is_one_the_starter_opens(
        windows, tmp_path, monkeypatch) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "app-1.2.0" / "config").mkdir(parents=True)
    (tmp_path / "app-1.2.0" / "launcher").mkdir()
    (tmp_path / "runtime-abc123def456" / "site-packages").mkdir(parents=True)

    payload.write_layout(tmp_path)

    assert (tmp_path / "start" / "aitutor_start.py").read_bytes() == \
        (REPO / "packaging" / "installer" / "start" / "aitutor_start.py").read_bytes()
    assert (tmp_path / "start" / "aitutor.ico").is_file()
    assert (tmp_path / "launcher" / "aitutor_launcher.py").read_bytes() == \
        (REPO / "packaging" / "installer" / "start" / "pinned_launcher.py").read_bytes()
    assert json.loads((tmp_path / "current.json").read_text()) == {
        "current": {"app": "app-1.2.0", "runtime": "runtime-abc123def456"}}
    assert json.loads((tmp_path / "app-1.2.0" / "config" / "app.json").read_text()) == {
        "version": "1.2.0", "runtime_id": "abc123def456"}
    assert "runtime=runtime-abc123def456" in (tmp_path / "config" / "layout.ini").read_text()
    monkeypatch.setattr(starter, "INSTALL", tmp_path)
    assert starter.chosen() == (tmp_path / "app-1.2.0", tmp_path / "runtime-abc123def456")
    assert launcher.layout(tmp_path / "app-1.2.0") == (tmp_path, tmp_path / "runtime-abc123def456")


def test_a_flat_install_is_its_own_install_and_runtime(tmp_path: Path) -> None:
    assert launcher.layout(tmp_path) == (tmp_path, tmp_path)


def test_the_launcher_runs_python_from_the_install_and_ollama_from_the_runtime(
        monkeypatch, tmp_path: Path) -> None:
    app, runtime = tmp_path / "app-1.2.0", tmp_path / "runtime-abc123def456"
    monkeypatch.setattr(launcher, "APP", app)
    monkeypatch.setattr(launcher, "INSTALL", tmp_path)
    monkeypatch.setattr(launcher, "RUNTIME", runtime)
    monkeypatch.setattr(launcher, "SETTINGS", {})
    for name in ("AITUTOR_LAUNCHER_PYTHON", "AITUTOR_LAUNCHER_OLLAMA", "PYTHONPATH"):
        monkeypatch.delenv(name, raising=False)

    assert tmp_path / "python" in launcher.python_exe().parents
    assert launcher.ollama_exe().parent == runtime / "ollama"
    env = launcher.backend_env()
    assert env["PYTHONPATH"] == os.pathsep.join([str(app / "site-packages"),
                                                str(runtime / "site-packages")])
    assert env["WEB_DIR"] == str(app / "web")
    # A lite install's launcher.json names an earlier AI Tutor's Ollama, which stays.
    poc = r"C:\Program Files\AITutor\runtime\ollama\ollama.exe"
    monkeypatch.setattr(launcher, "SETTINGS", {"ollama_exe": poc})
    assert str(launcher.ollama_exe()) == poc


def test_a_flat_launcher_adds_no_python_path(monkeypatch, tmp_path: Path) -> None:
    for name, value in (("APP", tmp_path), ("INSTALL", tmp_path), ("RUNTIME", tmp_path)):
        monkeypatch.setattr(launcher, name, value)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    assert "PYTHONPATH" not in launcher.backend_env()


def test_setup_installs_the_layout_and_runs_everything_through_the_starter() -> None:
    shortcuts = [line for line in SCRIPT.splitlines() if line.startswith('Name: "{auto')]
    assert len(shortcuts) == 3
    assert all('"""{app}\\start\\aitutor_start.py""' in line for line in shortcuts)
    assert '-m ai_tutor.api.telemetry.viewer' in shortcuts[2]
    assert "aitutor_launcher.py" not in SCRIPT.split("[Code]")[1]
    # --enroll, --check, the first start and --download-models
    assert SCRIPT.count("Starter(App)") == 4
    assert "UninstallDisplayIcon={app}\\start\\aitutor.ico" in SCRIPT
    # Lite leaves out the runtime's Ollama, which config\layout.ini names.
    assert '\\{#RuntimeDir}\\ollama\\*' in SCRIPT


def test_an_upgrade_from_the_flat_layout_removes_it_but_keeps_the_data() -> None:
    section = SCRIPT.split("[InstallDelete]")[1].split("[Files]")[0]
    for old in ("python", "ollama", "web", "profiles", "launcher", "config", "start", "app-*",
                "runtime-*"):
        assert f'Type: filesandordirs; Name: "{{app}}\\{old}"' in section
    # In the data folder, only the old library's SQLite log goes, when a new library comes.
    data = [line for line in section.splitlines()
            if line.startswith("Type:") and "{localappdata}" in line]
    assert data and all("user-library.db-" in line for line in data)


def test_setup_never_names_its_own_ollama_in_launcher_json() -> None:
    procedure = SCRIPT.split("procedure WriteLauncherConfig")[1].split("end;")[0]
    online = procedure.split("#else")[1].split("#endif")[0]
    assert "OllamaExeLine := '';" in online
    assert "ollama.exe" not in online


def test_an_upgrade_cannot_reach_the_online_token() -> None:
    """online.json is in the data folder, which is not {app}, so removing {app}\\config keeps it."""
    assert "DefaultDirName={userpf}\\{#InstallName}" in SCRIPT
    assert "Result := ExpandConstant('{localappdata}\\{#InstallName}');" in SCRIPT
    assert 'Name: "{localappdata}\\{#InstallName}\\config"; Flags: uninsneveruninstall' in SCRIPT
    removed = SCRIPT.split("[InstallDelete]")[1].split("[Files]")[0]
    assert not [line for line in removed.splitlines() if line.startswith("Type:")
                and ("{localappdata}" in line and "config" in line or "online.json" in line)]
    # Setup writes launcher.json into {app}\config, which the payload's own config files recreate.
    assert "App + '\\config\\launcher.json'" in SCRIPT
