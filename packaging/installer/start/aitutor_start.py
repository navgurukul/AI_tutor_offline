"""Starts MITRA: the version current.json names, on the runtime that version names (#149).

The one file an update cannot replace, so it stays small: it reads current.json, puts that
version's folders on the module path and runs its launcher in this same process (the signed
pythonw.exe the shortcut starts, so there is no program of ours for Windows to vet). Everything
else, the updater included, lives in the version folders, so an update can change it.

    <install>\\python\\                 the interpreter the shortcuts run; changes only with Setup
    <install>\\start\\aitutor_start.py  this file
    <install>\\runtime-<id>\\           site-packages\\ and ollama\\, for the versions that use it
    <install>\\app-<version>\\          launcher\\, site-packages\\ (ai_tutor), web\\, config\\
    <install>\\current.json            {"current": {"app": "app-<version>",
                                                "runtime": "runtime-<id>"}}

current.json keeps app and runtime pairs, so going back is pointing at an earlier pair. The
runtime is always the one the app folder's config\\app.json names, and the pair must agree.
Without current.json or any version folder (a flat install, from before #149) it runs
<install>\\launcher\\. Whatever stops it is shown, and written to <data>\\logs\\start.log.

Going back to an earlier version (#149 step 2) starts this file again in a new process, never a
second version in this one: sys.path and sys.modules keep what the first one loaded.

    pythonw.exe aitutor_start.py [launcher options]   that version's launcher (--check, ...)
    python.exe aitutor_start.py -m <module> [args]     one of its modules, such as the log viewer
"""

from __future__ import annotations

import json
import os
import re
import runpy
import sys
import time
import traceback
from pathlib import Path

INSTALL = Path(__file__).resolve().parents[1]
APP_NAME = "MITRA"


class BrokenInstall(Exception):
    """current.json, or a folder it names, cannot be used."""


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a BOM
    except (OSError, ValueError) as error:
        raise BrokenInstall(f"{path.name} cannot be read: {error}") from error
    if not isinstance(value, dict):
        raise BrokenInstall(f"{path.name} is not what Setup or the updater writes")
    return value


def folder(name: object, kind: str) -> Path:
    """A version or runtime folder in the install, by its bare name: never a path elsewhere."""
    if not isinstance(name, str) or not re.fullmatch(rf"{kind}-[0-9A-Za-z][0-9A-Za-z.+_-]*", name):
        raise BrokenInstall(f"{name!r} is not a {kind} folder name")
    path = INSTALL / name
    if not path.is_dir():
        raise BrokenInstall(f"{name} is missing")
    return path


def version_folders(pair: object) -> tuple[Path, Path]:
    """The app folder a current.json pair names, and the runtime its config/app.json names."""
    if not isinstance(pair, dict):
        raise BrokenInstall("current.json names no version")
    app = folder(pair.get("app"), "app")
    runtime_id = read_json(app / "config" / "app.json").get("runtime_id")
    runtime = folder(f"runtime-{runtime_id}" if isinstance(runtime_id, str) else None, "runtime")
    if pair.get("runtime") != runtime.name:
        raise BrokenInstall(f"{app.name} needs {runtime.name}, not {pair.get('runtime')}")
    return app, runtime


def chosen() -> tuple[Path, Path] | None:
    """The version to open, or None for a flat install."""
    path = INSTALL / "current.json"
    if not path.exists():
        if any(INSTALL.glob("app-*")) or any(INSTALL.glob("runtime-*")):
            raise BrokenInstall("current.json is missing")
        return None
    return version_folders(read_json(path).get("current"))


def run(version: tuple[Path, Path] | None, argv: list[str]) -> int:
    """Runs the version's launcher, or the module `-m` names, here; returns its exit code."""
    if version is None:
        launcher, packages = INSTALL / "launcher", []
    else:
        app, runtime = version
        launcher, packages = app / "launcher", [app / "site-packages", runtime / "site-packages"]
    # In front, in the order the launcher's PYTHONPATH gives the backend and Ollama's helpers.
    sys.path[:1] = [str(launcher), *map(str, packages)]
    try:
        if argv[:1] == ["-m"] and len(argv) > 1:
            sys.argv = argv[1:]
            runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
        else:
            script = launcher / "aitutor_launcher.py"
            sys.argv = [str(script), *argv]
            runpy.run_path(str(script), run_name="__main__")
    except SystemExit as stop:
        if stop.code is None or isinstance(stop.code, int):
            return stop.code or 0
        return fail(str(stop.code))
    return 0


def log(message: str) -> None:
    """Appends to the data folder's logs\\start.log, when launcher.json or the environment
    names the data folder: pythonw.exe has nowhere else to put it."""
    try:
        data = os.environ.get("AITUTOR_DATA_DIR") or json.loads(
            (INSTALL / "config" / "launcher.json").read_text(encoding="utf-8-sig"))["data_dir"]
        (Path(data) / "logs").mkdir(parents=True, exist_ok=True)
        with (Path(data) / "logs" / "start.log").open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except Exception:  # noqa: BLE001 - a log that cannot be written must not hide the message
        pass


def fail(message: str, detail: str = "") -> int:
    text = f"{APP_NAME} could not start: {message}. Install {APP_NAME} again to repair it."
    log(f"{text} (from {INSTALL})\n{detail}".rstrip())
    if sys.stderr is not None:  # python.exe, run by Setup's check or the log viewer's shortcut
        print(text, file=sys.stderr)
    elif sys.platform == "win32":  # pythonw.exe, from the shortcut: nowhere to print
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10)  # MB_ICONERROR
    return 1


def main(argv: list[str] | None = None) -> int:
    try:
        return run(chosen(), sys.argv[1:] if argv is None else argv)
    except BrokenInstall as error:
        return fail(str(error))
    except Exception as error:  # noqa: BLE001 - a version that cannot even load says so
        return fail(f"{type(error).__name__}: {error}", traceback.format_exc())


if __name__ == "__main__":
    sys.exit(main())
