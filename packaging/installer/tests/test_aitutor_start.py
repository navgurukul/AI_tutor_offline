"""The starter opens the version current.json names, on that version's runtime, in its own
process (#149)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "start"))
import aitutor_start as starter

# Writes what the launcher saw, then exits with the code the test asks for.
FAKE_LAUNCHER = """
import json, os, sys
from pathlib import Path
Path(os.environ["RECORD"]).write_text(json.dumps(
    {"argv": sys.argv[1:], "path": sys.path[:3], "pid": os.getpid(), "file": __file__}))
code = os.environ.get("EXIT_WITH", "0")
sys.exit(int(code) if code.isdigit() else code)
"""


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(starter, "INSTALL", tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    monkeypatch.setenv("RECORD", str(tmp_path / "record.json"))
    return tmp_path


def add_version(install: Path, app: str, runtime_id: str) -> Path:
    folder = install / app
    (folder / "launcher").mkdir(parents=True)
    (folder / "launcher" / "aitutor_launcher.py").write_text(FAKE_LAUNCHER, encoding="utf-8")
    (folder / "site-packages").mkdir()
    (folder / "config").mkdir()
    (folder / "config" / "app.json").write_text(
        json.dumps({"version": app.removeprefix("app-"), "runtime_id": runtime_id}))
    (install / f"runtime-{runtime_id}" / "site-packages").mkdir(parents=True, exist_ok=True)
    return folder


def write_current(install: Path, value: object) -> None:
    text = value if isinstance(value, str) else json.dumps(value)
    (install / "current.json").write_text(text, encoding="utf-8")


def record(install: Path) -> dict:
    return json.loads((install / "record.json").read_text(encoding="utf-8"))


def test_it_opens_the_current_pair_with_its_runtime_in_this_process(install: Path) -> None:
    add_version(install, "app-1.0.0", "aaa111")
    app = add_version(install, "app-1.1.0", "bbb222")
    write_current(install, {"current": {"app": "app-1.1.0", "runtime": "runtime-bbb222"},
                            "previous": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}})

    assert starter.main(["--check", "--models"]) == 0

    seen = record(install)
    assert seen["argv"] == ["--check", "--models"]
    assert seen["pid"] == os.getpid()
    assert Path(seen["file"]) == app / "launcher" / "aitutor_launcher.py"
    assert seen["path"] == [str(app / "launcher"), str(app / "site-packages"),
                            str(install / "runtime-bbb222" / "site-packages")]


def test_the_launchers_exit_code_is_the_starters(install: Path, monkeypatch) -> None:
    add_version(install, "app-1.0.0", "aaa111")
    write_current(install, {"current": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}})
    monkeypatch.setenv("EXIT_WITH", "9")
    assert starter.main([]) == 9
    monkeypatch.setenv("EXIT_WITH", "a message instead of a code")
    assert starter.main([]) == 1


def test_minus_m_runs_a_module_of_the_version(install: Path, monkeypatch) -> None:
    app = add_version(install, "app-1.0.0", "aaa111")
    (app / "site-packages" / "mitra_test_viewer.py").write_text(FAKE_LAUNCHER, encoding="utf-8")
    write_current(install, {"current": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}})
    monkeypatch.delitem(sys.modules, "mitra_test_viewer", raising=False)

    assert starter.main(["-m", "mitra_test_viewer", "--log-dir", "logs"]) == 0

    seen = record(install)
    assert seen["argv"] == ["--log-dir", "logs"]
    assert Path(seen["file"]) == app / "site-packages" / "mitra_test_viewer.py"


def test_without_current_json_it_runs_a_flat_install_as_before(install: Path) -> None:
    (install / "launcher").mkdir()
    (install / "launcher" / "aitutor_launcher.py").write_text(FAKE_LAUNCHER, encoding="utf-8")

    assert starter.main(["--download-models"]) == 0

    seen = record(install)
    assert seen["argv"] == ["--download-models"]
    assert seen["path"][0] == str(install / "launcher")
    assert str(install / "launcher") not in seen["path"][1:]


@pytest.mark.parametrize("current", [
    "{not json",
    "[]",
    {"previous": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}},
    {"current": "app-1.0.0"},
    {"current": {"app": "../app-1.0.0", "runtime": "runtime-aaa111"}},
    {"current": {"app": "app-1.0.0", "runtime": "runtime-zzz999"}},  # not what app.json names
])
def test_a_broken_current_json_stops_with_a_message(install: Path, current, capsys) -> None:
    add_version(install, "app-1.0.0", "aaa111")
    write_current(install, current)

    assert starter.main([]) == 1

    assert not (install / "record.json").exists()
    assert "Install MITRA again" in capsys.readouterr().err


@pytest.mark.parametrize("missing", ["app", "runtime", "app.json"])
def test_a_missing_folder_stops_with_a_message(install: Path, missing: str, capsys) -> None:
    app = add_version(install, "app-1.0.0", "aaa111")
    write_current(install, {"current": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}})
    if missing == "app":
        shutil.rmtree(app)
    elif missing == "runtime":
        shutil.rmtree(install / "runtime-aaa111")
    else:
        (app / "config" / "app.json").unlink()

    assert starter.main([]) == 1

    assert not (install / "record.json").exists()
    assert "could not start" in capsys.readouterr().err


@pytest.mark.parametrize("name", [
    "..", "../app-1.0.0", "..\\app-1.0.0", "app-1.0.0/..", "app-1.0.0\\..\\..", "app-..",
    "app-", "app-1.0.0\n", "/tmp/app-1.0.0", "C:\\app-1.0.0", "\\\\host\\share\\app-1.0.0",
    "runtime-aaa111", None, 7,
])
def test_current_json_cannot_name_a_folder_outside_the_install(install: Path, name) -> None:
    add_version(install, "app-1.0.0", "aaa111")
    write_current(install, {"current": {"app": name, "runtime": "runtime-aaa111"}})
    with pytest.raises(starter.BrokenInstall):
        starter.chosen()


@pytest.mark.parametrize("runtime_id", [None, "", 5, "../x", "aaa111/..", "aaa111\\..\\.."])
def test_app_json_cannot_point_the_runtime_elsewhere(install: Path, runtime_id) -> None:
    app = add_version(install, "app-1.0.0", "aaa111")
    (app / "config" / "app.json").write_text(json.dumps({"runtime_id": runtime_id}))
    write_current(install, {"current": {"app": "app-1.0.0", "runtime": f"runtime-{runtime_id}"}})
    with pytest.raises(starter.BrokenInstall):
        starter.chosen()


def test_under_pythonw_a_broken_install_shows_a_message_box(
        install: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes
    from types import SimpleNamespace

    shown = []
    user32 = SimpleNamespace(MessageBoxW=lambda *args: shown.append(args))
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "stderr", None)
    write_current(install, "{not json")

    assert starter.main([]) == 1

    assert len(shown) == 1 and "Install MITRA again" in shown[0][1]


# Imports one package from each folder, here and in a child given the launcher's PYTHONPATH.
PROBE = """
import os, subprocess, sys
import aitutor_launcher as launcher, in_app, in_runtime
child = subprocess.run(
    [sys.executable, "-c", "import in_app, in_runtime; print(in_app.__file__, in_runtime.__file__,"
     " sep=chr(10))"],
    env={**os.environ, **launcher.python_path(), "PYTHONIOENCODING": "utf-8"},
    capture_output=True, encoding="utf-8", check=True)
with open(sys.argv[1], "w", encoding="utf-8") as out:
    out.write(os.linesep.join([in_app.__file__, in_runtime.__file__, *child.stdout.split(chr(10))]))
"""


def real_install(root: Path) -> Path:
    """An install with the real starter and launcher, as the shortcuts find it on disk."""
    installer = Path(__file__).resolve().parents[1]
    app = root / "app-1.0.0"
    runtime = root / "runtime-aaa111"
    shutil.copytree(installer / "launcher", app / "launcher",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(installer / "start", root / "start",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for folder, package in ((app, "in_app"), (runtime, "in_runtime")):
        (folder / "site-packages").mkdir(parents=True)
        (folder / "site-packages" / f"{package}.py").write_text("", encoding="utf-8")
    (app / "site-packages" / "probe.py").write_text(PROBE, encoding="utf-8")
    (app / "config").mkdir()
    (app / "config" / "app.json").write_text('{"version": "1.0.0", "runtime_id": "aaa111"}')
    write_current(root, {"current": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}})
    return root


def start(root: Path, tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    env |= {"AITUTOR_DATA_DIR": str(tmp_path / "data"), "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(root / "start" / "aitutor_start.py"), *args],
                          env=env, cwd=tmp_path, capture_output=True, encoding="utf-8",
                          timeout=60, check=False)


def test_a_user_name_with_spaces_and_hindi_reaches_the_launcher_and_its_children(
        tmp_path: Path) -> None:
    root = real_install(tmp_path / "Users" / "आशा Kumari (school)" / "AITutor-Test")
    out = tmp_path / "seen.txt"

    done = start(root, tmp_path, "-m", "probe", str(out))

    assert done.returncode == 0, done.stderr
    seen = [line for line in out.read_text(encoding="utf-8").splitlines() if line]
    in_app = str(root / "app-1.0.0" / "site-packages" / "in_app.py")
    in_runtime = str(root / "runtime-aaa111" / "site-packages" / "in_runtime.py")
    assert seen == [in_app, in_runtime, in_app, in_runtime]
    # And the real launcher, run through the starter, finds its own modules beside it.
    done = start(root, tmp_path, "--help")
    assert done.returncode == 0, done.stderr
    assert "--download-models" in done.stdout


# The starter is the one file no update can replace, and pythonw.exe has nowhere to print: each of
# these ends in a traceback nobody sees, so the student's click does nothing.
@pytest.mark.parametrize("damage", ["no current.json", "no launcher", "launcher cut short"])
def test_a_damaged_versioned_install_says_so_instead_of_dying_silently(
        tmp_path: Path, damage: str) -> None:
    root = real_install(tmp_path / "install")
    launcher_file = root / "app-1.0.0" / "launcher" / "aitutor_launcher.py"
    if damage == "no current.json":
        (root / "current.json").unlink()
    elif damage == "no launcher":
        launcher_file.unlink()
    else:
        launcher_file.write_text("def main(", encoding="utf-8")

    done = start(root, tmp_path)

    assert done.returncode == 1
    assert "Install MITRA again" in done.stderr


def test_a_current_json_saved_with_a_bom_still_opens(install: Path) -> None:
    add_version(install, "app-1.0.0", "aaa111")
    (install / "current.json").write_text(
        json.dumps({"current": {"app": "app-1.0.0", "runtime": "runtime-aaa111"}}),
        encoding="utf-8-sig")  # as Notepad saves it
    assert starter.main([]) == 0


def test_what_stops_the_start_is_written_to_the_data_folders_log(tmp_path: Path) -> None:
    root = real_install(tmp_path / "install")
    (root / "app-1.0.0" / "launcher" / "aitutor_launcher.py").write_text("def main(")

    assert start(root, tmp_path).returncode == 1

    written = (tmp_path / "data" / "logs" / "start.log").read_text(encoding="utf-8")
    assert "Install MITRA again" in written and "SyntaxError" in written
    assert "Traceback" in written


def pin_stub(root: Path) -> Path:
    stub = root / "launcher" / "aitutor_launcher.py"
    stub.parent.mkdir()
    shutil.copy2(Path(__file__).resolve().parents[1] / "start" / "pinned_launcher.py", stub)
    return stub


def test_a_pin_made_before_149_opens_the_version_through_the_starter(tmp_path: Path) -> None:
    """1.0.0's pins run python\\pythonw.exe <install>\\launcher\\aitutor_launcher.py."""
    root = real_install(tmp_path / "install")
    stub = pin_stub(root)
    out = tmp_path / "seen.txt"
    env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    env |= {"AITUTOR_DATA_DIR": str(tmp_path / "data"), "PYTHONDONTWRITEBYTECODE": "1"}

    def pinned(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(stub), *args], env=env, cwd=tmp_path,
                              capture_output=True, encoding="utf-8", timeout=60, check=False)

    done = pinned("-m", "probe", str(out))
    assert done.returncode == 0, done.stderr
    assert str(root / "app-1.0.0" / "site-packages" / "in_app.py") in out.read_text("utf-8")
    done = pinned("--help")
    assert done.returncode == 0, done.stderr
    assert "--download-models" in done.stdout


def test_a_pin_with_no_version_left_says_so_instead_of_looping(tmp_path: Path) -> None:
    root = tmp_path / "install"
    shutil.copytree(Path(__file__).resolve().parents[1] / "start", root / "start",
                    ignore=shutil.ignore_patterns("__pycache__"))
    pin_stub(root)

    done = start(root, tmp_path)

    assert done.returncode == 1
    assert "no version of MITRA is installed" in done.stderr
    assert "Install MITRA again" in done.stderr
