"""What students see of the app on Windows: its name, its title and its icon."""

from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_launcher as launcher

INSTALLER = Path(__file__).resolve().parents[1]
TITLE = "MITRA: My Interactive Tutor, Runs Anywhere"
SCRIPT = (INSTALLER / "AITutor.iss").read_text(encoding="utf-8")


def test_the_launcher_names_the_app_mitra_and_titles_its_windows() -> None:
    assert (launcher.APP_NAME, launcher.APP_TITLE) == ("MITRA", TITLE)


def test_the_icon_has_every_size_windows_asks_for() -> None:
    data = (INSTALLER / "aitutor.ico").read_bytes()
    count = struct.unpack("<HHH", data[:6])[2]
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}  # width 0 means 256
    assert {16, 20, 24, 32, 40, 48, 64, 128, 256} <= sizes


def test_the_wizard_images_are_32_bit_at_the_sizes_setup_uses() -> None:
    for size in (55, 69, 83, 110):
        data = (INSTALLER / f"wizard-small-{size}.bmp").read_bytes()
        width, height, _, bits = struct.unpack("<iiHH", data[18:30])
        assert (data[:2], width, height, bits) == (b"BM", size, size, 32)


def test_the_installer_and_shortcuts_carry_the_new_name_and_icon() -> None:
    assert f'#define AppTitle "{TITLE}"' in SCRIPT
    assert '#define ShortcutName "MITRA"' in SCRIPT
    assert "SetupIconFile=aitutor.ico" in SCRIPT
    shortcuts = [line for line in SCRIPT.splitlines() if line.startswith('Name: "{auto')]
    assert shortcuts and all("{#ShortcutName}" in line for line in shortcuts)
    assert all('IconFilename: "{app}\\launcher\\aitutor.ico"' in line for line in shortcuts)


def test_an_upgrade_removes_the_old_shortcuts_but_keeps_its_folders() -> None:
    for old in ("{autoprograms}\\AI Tutor (test build).lnk",
                "{autoprograms}\\AI Tutor (test build) Logs.lnk",
                "{autodesktop}\\AI Tutor (test build).lnk"):
        assert f'Type: files; Name: "{old}"' in SCRIPT
    assert '#define InstallName "AITutor-Test"' in SCRIPT
    assert "AppId={{2C10CE7B-4E18-4501-9596-3664A3B52DC1}" in SCRIPT


def test_setup_shows_no_test_build_label() -> None:
    # Comments and the old shortcuts Setup deletes may name the test builds; nothing shown may.
    lines = [line for line in SCRIPT.splitlines()
             if not line.lstrip().startswith((";", "{", "Type: files"))]
    shown = re.findall(r"'[^']*'|\"[^\"]*\"", "\n".join(lines))
    assert not [text for text in shown if re.search("test build", text, re.IGNORECASE)]


def test_a_release_installer_carries_its_prompt_version_and_a_test_build_none(
    monkeypatch,
) -> None:
    """#79: launcher.json's prompt_min_version, from /DPromptMinVersion, reaches the backend."""
    assert '#if PromptMinVersion != ""' in SCRIPT
    assert '"prompt_min_version": {#PromptMinVersion},' in SCRIPT
    assert launcher.prompt_min_version({"prompt_min_version": 9}) == 9
    for value in (None, 0, -1, "9", True):
        assert launcher.prompt_min_version({"prompt_min_version": value}) is None
    assert launcher.prompt_min_version({}) is None

    monkeypatch.setattr(launcher, "PROMPT_MIN_VERSION", 9)
    assert launcher.backend_env()["AITUTOR__PROMPTS__ONLINE__MIN_VERSION"] == "9"
    monkeypatch.setattr(launcher, "PROMPT_MIN_VERSION", None)
    monkeypatch.delenv("AITUTOR__PROMPTS__ONLINE__MIN_VERSION", raising=False)
    assert "AITUTOR__PROMPTS__ONLINE__MIN_VERSION" not in launcher.backend_env()


def test_a_release_installer_carries_its_offline_prompt_version_and_a_test_build_none(
    monkeypatch,
) -> None:
    """The offline prompt's own release version: launcher.json's offline_prompt_min_version,
    from /DOfflinePromptMinVersion, reaches the backend as [prompts] min_version, never as the
    online prompt's."""
    assert '#if OfflinePromptMinVersion != ""' in SCRIPT
    assert '"offline_prompt_min_version": {#OfflinePromptMinVersion},' in SCRIPT
    settings = {"prompt_min_version": 9, "offline_prompt_min_version": 3}
    assert launcher.prompt_min_version(settings, "offline_prompt_min_version") == 3
    online_only = {"prompt_min_version": 9}
    assert launcher.prompt_min_version(online_only, "offline_prompt_min_version") is None

    monkeypatch.setattr(launcher, "PROMPT_MIN_VERSION", 9)
    monkeypatch.setattr(launcher, "OFFLINE_PROMPT_MIN_VERSION", 3)
    env = launcher.backend_env()
    assert env["AITUTOR__PROMPTS__MIN_VERSION"] == "3"
    assert env["AITUTOR__PROMPTS__ONLINE__MIN_VERSION"] == "9"
    monkeypatch.setattr(launcher, "OFFLINE_PROMPT_MIN_VERSION", None)
    monkeypatch.delenv("AITUTOR__PROMPTS__MIN_VERSION", raising=False)
    assert "AITUTOR__PROMPTS__MIN_VERSION" not in launcher.backend_env()
