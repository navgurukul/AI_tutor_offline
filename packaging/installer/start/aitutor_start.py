"""Starts MITRA: the version current.json names, on the runtime that version names (#149).

The one file an update cannot replace, so it holds only what must work when a new version is
broken: choosing the version, trying a new one, going back. It runs the version's launcher in
this same process (the signed pythonw.exe the shortcut starts, so there is no program of ours for
Windows to vet). Everything else, the updater included, lives in the version folders.

    <install>\\python\\                 the interpreter the shortcuts run; changes only with Setup
    <install>\\start\\aitutor_start.py  this file
    <install>\\runtime-<id>\\           site-packages\\ and ollama\\, for the versions that use it
    <install>\\app-<version>\\          launcher\\, site-packages\\ (ai_tutor), web\\, config\\
    <install>\\current.json            {"current": {"app": "app-<version>", "runtime": ...},
                                        "previous": {...}, "next": {..., "tries": 1}}

The runtime is always the one the app folder's config\\app.json names, and the pair must agree.
Without current.json or any version folder (a flat install, from before #149) it runs
<install>\\launcher\\. Whatever stops it is shown, and written to <data>\\logs\\start.log.

A new version, `next`, which the updater writes, is tried when the shortcut starts MITRA and no
MITRA is running. Before its first try, tutor.db is copied to <data>\\updates\\, and `next`
records the copy. Each try counts before it starts. Once the launcher writes the file
AITUTOR_HEALTH_FILE names (its backend answers, the window is open), `next` becomes `current`.
A crash, an error, or no health within HEALTH_WAIT_S fails the try: a fresh process (never this
one, whose sys.path and sys.modules hold the failed version) opens `current`, which a trial never
changes; a later start tries again. Closing a trial before it is ready counts as a try too. After
TRIES tries, the version goes into <data>\\updates\\bad.json and is never tried again. Whatever
goes wrong with `next`, `current` opens. However a trial ends short of `current`, tutor.db is put
back from the copy, which is deleted only once the restored file passes SQLite's check; a copy
that cannot be put back within RESTORE_S is kept as tutor-before-<app>-kept.db, never restored or
deleted here, and the version is given up. A version that was healthy is never restored over:
if current.json cannot record it, the next start does. A second click during a try waits for it:
`current` never opens for use while the copy from a try is still to be put back. The launcher's
exit code RESTART (Update now) also starts a fresh starter.

    pythonw.exe aitutor_start.py [launcher options]   that version's launcher (--check, ...)
    python.exe aitutor_start.py -m <module> [args]     one of its modules, such as the log viewer
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

INSTALL = Path(__file__).resolve().parents[1]
APP_NAME = "MITRA"
RESTART = 75  # the launcher's exit code that asks for a fresh start
TRIES = 2
# The launcher's own budget (BACKEND_READY_S 300 + OLLAMA_READY_S 60) and margin; time while the
# launcher refreshes <marker>.busy (a model download, a retry it asks about) does not count.
HEALTH_WAIT_S = float(os.environ.get("AITUTOR_HEALTH_WAIT_S") or 600)
# How long a copy of tutor.db may wait for a killed backend's handles, or another holder, to let go.
RESTORE_S = float(os.environ.get("AITUTOR_RESTORE_S") or 30)
HEALTH, AFTER, FAILED = "AITUTOR_HEALTH_FILE", "AITUTOR_START_AFTER", "AITUTOR_TRY_FAILED"
held: list = []  # the trial's lock, held until this process ends


class BrokenInstall(Exception):
    """current.json, or a folder it names, cannot be used."""


class Busy(Exception):
    """Another starter is still trying `next`: nothing may be opened over it yet."""


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a BOM
    except (OSError, ValueError) as error:
        raise BrokenInstall(f"{path.name} cannot be read: {error}") from error
    if not isinstance(value, dict):
        raise BrokenInstall(f"{path.name} is not what Setup or the updater writes")
    return value


def write_json(path: Path, value: dict) -> None:
    """A power cut leaves the old file or the new one, never half of one."""
    part = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    with part.open("w", encoding="utf-8") as out:
        json.dump(value, out, indent=2)
        out.flush()
        os.fsync(out.fileno())
    os.replace(part, path)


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


def state_path() -> Path:
    return INSTALL / "current.json"


def read_state() -> dict | None:
    """current.json, or None for a flat install."""
    if not state_path().exists():
        if any(INSTALL.glob("app-*")) or any(INSTALL.glob("runtime-*")):
            raise BrokenInstall("current.json is missing")
        return None
    return read_json(state_path())


def chosen() -> tuple[Path, Path] | None:
    """The version current.json names, or None for a flat install."""
    state = read_state()
    return None if state is None else version_folders(state.get("current"))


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


def settings() -> dict:
    with contextlib.suppress(BrokenInstall):
        return read_json(INSTALL / "config" / "launcher.json")
    return {}


def data_dir() -> Path | None:
    data = os.environ.get("AITUTOR_DATA_DIR") or settings().get("data_dir")
    return Path(data) if data else None


def locked(path: Path) -> bool:
    """True while another process holds the lock on `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock(path)
    if handle:
        handle.close()
    return handle is None


def trying(data: Path) -> bool:
    """True while another starter holds the trial lock: it ends with that starter's process."""
    return locked(data / "updates" / "trial.lock")


def wait_while(busy, seconds: float = 60) -> None:  # noqa: ANN001
    deadline = time.monotonic() + seconds
    while busy() and time.monotonic() < deadline:
        time.sleep(0.25)


def lock(path: Path):  # noqa: ANN201 - an open file, or None
    """An exclusive lock on `path`, held while the file stays open; None when another has it."""
    handle = path.open("a+")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def running(data: Path) -> bool:
    """True while a MITRA launcher holds its lock: its Windows mutex, or a Mac's flock."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.OpenMutexW.restype = ctypes.c_void_p  # a handle, 64 bits wide
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        name = f"Global\\{settings().get('name', 'AITutor')}.Launcher"  # the launcher's MUTEX_NAME
        handle = kernel32.OpenMutexW(0x00100000, False, name)  # SYNCHRONIZE
        if handle:
            kernel32.CloseHandle(handle)
        return bool(handle)
    return locked(data / "launcher.lock")


def restart(argv: list[str], failed: str = "") -> None:
    """A fresh starter, which waits for this process to end: sys.path and sys.modules here keep
    whatever the version that ran loaded. After a failed try it opens `current`."""
    env = {name: value for name, value in os.environ.items() if name != HEALTH}
    subprocess.Popen(  # noqa: S603 - this interpreter and this file
        [sys.executable, str(Path(__file__).resolve()), *argv],
        env={**env, AFTER: "1", **({FAILED: failed} if failed else {})},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=0x208 if sys.platform == "win32" else 0,  # detached, own process group
        start_new_session=sys.platform != "win32")


def copy_db(source: Path, target: Path) -> None:
    """SQLite's own copy, so a -wal file is read, or replaced, along with the database. Raises
    TimeoutError when either file stays locked, or cannot be opened, for RESTORE_S."""
    deadline = time.monotonic() + RESTORE_S

    def left(*_: object) -> float:
        if (rest := deadline - time.monotonic()) <= 0:
            raise TimeoutError(f"{target.name} stayed locked for {RESTORE_S:.0f} s")
        return rest

    while True:
        try:
            with contextlib.closing(sqlite3.connect(source, timeout=left())) as src, \
                    contextlib.closing(sqlite3.connect(target, timeout=left())) as dst:
                src.backup(dst, pages=1024, progress=left)  # stops at the deadline, undone
            return
        except sqlite3.OperationalError as error:
            if not getattr(error, "sqlite_errorname", "").startswith(
                    ("SQLITE_BUSY", "SQLITE_LOCKED", "SQLITE_CANTOPEN")):
                raise  # a full disk, say: waiting would not help
            time.sleep(0.25)


def damaged(error: sqlite3.Error) -> bool:
    """SQLite says the file is not a database, or a damaged one: never a full disk or a lock."""
    name = getattr(error, "sqlite_errorname", "")
    return name.startswith(("SQLITE_NOTADB", "SQLITE_CORRUPT")) or any(
        text in str(error) for text in ("file is not a database", "disk image is malformed"))


def backup_of(data: Path, pair: object) -> Path | None:
    """The tutor.db copy this trial made, by the bare file name `next` records."""
    name = pair.get("backup") if isinstance(pair, dict) else None
    if isinstance(name, str) and re.fullmatch(r"tutor-before-[\w.+-]+\.db", name):
        return data / "updates" / name
    return None


def valid(pair: object) -> bool:
    """A `next` the updater or this file wrote: a pair, its tries, its backup's file name."""
    return (isinstance(pair, dict) and isinstance(pair.get("app"), str)
            and isinstance(pair.get("runtime"), str) and type(pair.get("tries", 0)) is int
            and pair.get("tries", 0) >= 0 and (not pair.get("backup") or backup_of(Path(), pair)))


def set_next(pair: dict | None) -> None:
    """Writes `next`, or forgets it, into current.json as it is now, never an older copy."""
    state = read_json(state_path())
    state.pop("next", None)
    write_json(state_path(), {**state, **({"next": pair} if pair else {})})


def bad_apps(data: Path) -> list:
    """The versions that failed their tries here, which are never tried again."""
    path = data / "updates" / "bad.json"
    try:
        apps = read_json(path).get("apps", []) if path.exists() else []
        if not isinstance(apps, list):
            raise BrokenInstall("bad.json lists no versions")
    except BrokenInstall as error:  # a damaged list must not stop updates for good
        log(f"update.bad_list_reset: {error}")
        write_json(path, {"apps": []})
        return []
    return apps


def restore(backup: Path, db: Path, app: str) -> None:
    """Puts tutor.db back from `backup` and checks it; raises when it cannot."""
    try:
        copy_db(backup, db)
    except sqlite3.DatabaseError as error:
        if not damaged(error):
            raise
        log(f"update.failed {app}: tutor.db is damaged ({error}); moved aside")
        for suffix in ("", "-wal", "-shm"):
            if db.with_name(db.name + suffix).exists():
                os.replace(db.with_name(db.name + suffix),
                           db.with_name(f"tutor-damaged-{app}.db{suffix}"))
        shutil.copyfile(backup, db)  # nothing holds the database now
    with contextlib.closing(sqlite3.connect(db, timeout=RESTORE_S)) as check:
        result = check.execute("pragma integrity_check").fetchone()
    if result != ("ok",):
        raise sqlite3.DatabaseError(f"the restored tutor.db fails its check: {result}")


def marker_of(data: Path, app: object) -> Path | None:
    """The file the launcher writes once this version is healthy (AITUTOR_HEALTH_FILE)."""
    if isinstance(app, str) and re.fullmatch(r"app-[\w.+-]+", app):
        return data / "updates" / f"healthy-{app}"
    return None


def keep(backup: Path) -> Path:
    """Renames the copy to tutor-before-<app>-kept.db, which this file never restores or deletes."""
    kept = backup.with_name(re.sub(r"(-\d+)?\.db$", "-kept.db", backup.name))
    if kept.exists():
        kept = kept.with_name(f"{kept.stem}-{os.getpid()}.db")
    with contextlib.suppress(OSError):
        os.replace(backup, kept)
    return kept


def unended(pair: object) -> bool:
    """`next` has a copy of tutor.db: a try is on, or one ended without putting it back."""
    return valid(pair) and bool(pair.get("backup"))


def wait_for_other(data: Path):  # noqa: ANN201 - the trial's lock, or None
    """A double click: waits for the other starter's try. The lock once that starter is gone;
    None when MITRA is open with the try over, so `current` only opens another window.
    Raises Busy otherwise: a try not yet healthy may die while `current` is still loading."""

    def busy() -> bool:
        if not trying(data):
            return False
        if not running(data):
            return True
        try:  # open, but a try not yet healthy may still crash, and be put back
            return unended(read_json(state_path()).get("next"))
        except BrokenInstall:
            return True

    wait_while(busy)
    if handle := lock(data / "updates" / "trial.lock"):
        return handle
    if running(data):
        with contextlib.suppress(BrokenInstall):
            if not unended(read_json(state_path()).get("next")):
                return None
    raise Busy


def end_trial(data: Path, pair: dict, then: str) -> None:
    """Every way a trial ends short of `current`. After a counted try, tutor.db goes back to the
    copy from before the first one, and the copy is deleted: no copy outlives a try into a run of
    `current`. Then `next` is kept for another try ("retry"), forgotten ("forget"), or forgotten
    and listed in bad.json ("give up"). A copy that cannot be put back is kept, and given up.
    A version that was healthy is never restored over: the student used it."""
    app, backup, tries = pair.get("app"), backup_of(data, pair), pair.get("tries", 0)
    marker = marker_of(data, app)
    if marker and marker.exists() and backup and backup.exists():
        log(f"update.failed {app}: it was healthy, so tutor.db stays; the copy from before it "
            f"is {keep(backup).name}")
    elif type(tries) is int and tries >= 1 and backup and backup.exists():
        try:
            restore(backup, data / "data" / "tutor.db", str(app))
        except Exception as error:  # noqa: BLE001 - a full disk, a file held too long
            log(f"update.restore_failed {app}: {type(error).__name__}: {error}; the copy from "
                f"before it is {keep(backup).name}")
            then = "give up"
        else:
            with contextlib.suppress(OSError):
                backup.unlink()
    if marker and then != "retry":
        marker.unlink(missing_ok=True)
    if then == "give up" and isinstance(app, str):
        bad = bad_apps(data)
        if app not in bad:
            write_json(data / "updates" / "bad.json", {"apps": [*bad, app]})
        log(f"update.rolled_back {app}: {APP_NAME} opens its current version")
    again = {key: value for key, value in pair.items() if key != "backup"}
    set_next(again if then == "retry" else None)


def go_back(data: Path, pair: dict, give_up: bool) -> None:
    """After a failed try, `current` opens: another try later, or none after the last."""
    end_trial(data, pair, "give up" if give_up else "retry")


def drop_next(data: Path, error: BaseException) -> None:
    """Whatever went wrong with `next`, `current` still opens."""
    log(f"update.failed: {type(error).__name__}: {error}; {APP_NAME} forgets the new version")
    with contextlib.suppress(Exception):
        pair = read_json(state_path()).get("next")
        end_trial(data, pair if isinstance(pair, dict) else {}, "forget")


def promote(data: Path, pair: dict, marker: Path) -> bool:
    """`next` becomes `current`; False when current.json cannot say so."""
    try:
        state = read_json(state_path())
        new = {key: value for key, value in state.items()  # a newer `next` the updater wrote stays
               if key != "next" or value.get("app") != pair["app"]}
        write_json(state_path(), {**new, "previous": state.get("current"),
                                  "current": {"app": pair["app"], "runtime": pair["runtime"]}})
    except Exception as error:  # noqa: BLE001 - the trial then ends when the version closes
        log(f"update.failed {pair['app']}: cannot become current: {error}")
        return False
    for done in (marker, backup_of(data, pair)):  # the copy is no longer needed
        with contextlib.suppress(OSError, AttributeError):
            done.unlink(missing_ok=True)
    log(f"update.installed {pair['app']} (was {state.get('current', {}).get('app')})")
    return True


def prepare(data: Path, failed: str | None) -> tuple[dict, tuple[Path, Path]] | None:
    """Counts a try of `next`, after backing up tutor.db for its first one; None when `current`
    opens instead: just after a failed try, after the last one, or when `next` is unusable.
    A second click never tries: it ends the other start's try, if that one did not."""
    updates = data / "updates"
    updates.mkdir(parents=True, exist_ok=True)
    first = lock(updates / "trial.lock")
    if not (handle := first or wait_for_other(data)):
        return None
    held.append(handle)
    if running(data):
        return None
    pair = read_json(state_path()).get("next")
    if not first and not unended(pair):  # the other start promoted it, or put tutor.db back
        return None
    if not valid(pair):
        raise BrokenInstall(f"current.json's next is not a version: {pair!r}")
    if marker_of(data, pair["app"]).exists():  # healthy, but current.json could not say so
        if promote(data, pair, marker_of(data, pair["app"])):
            return None
        return pair, version_folders(pair)  # it runs again as it is, never restored over
    give_up = pair["app"] in bad_apps(data) or pair.get("tries", 0) >= TRIES
    if give_up or not first or failed == pair["app"]:
        go_back(data, pair, give_up)
        return None
    version = version_folders(pair)
    if not pair.get("backup"):  # a new trial: no health from before counts
        marker_of(data, pair["app"]).unlink(missing_ok=True)
        pair = {**pair, "backup": f"tutor-before-{pair['app']}-{os.getpid()}.db"}
        if (data / "data" / "tutor.db").exists():
            part = updates / f"{pair['backup']}.part"
            try:
                copy_db(data / "data" / "tutor.db", part)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
            os.replace(part, updates / pair["backup"])
    pair = {**pair, "tries": pair.get("tries", 0) + 1}
    set_next(pair)
    return pair, version


def try_next(data: Path, failed: str | None) -> int | None:
    """Tries `next` and returns its exit code; None when `current` should open instead."""
    try:
        prepared = prepare(data, failed)
    except Busy:
        log("update.waiting: another start is still trying the new version")
        return 0
    except Exception as error:  # noqa: BLE001 - a bad `next` never keeps `current` closed
        drop_next(data, error)
        return None
    if prepared is None:
        return None
    (pair, version), app = prepared, prepared[0]["app"]
    log(f"update.trying {app}: try {pair['tries']} of {TRIES}")
    marker = marker_of(data, app)
    busy = marker.with_name(marker.name + ".busy")
    os.environ[HEALTH] = str(marker)
    stop, healthy = threading.Event(), threading.Event()

    def watch() -> None:
        waited = 0.0
        while not stop.wait(0.25):
            if marker.exists():  # healthy; if current.json cannot say so, tried again later
                if promote(data, pair, marker):
                    healthy.set()
                return
            with contextlib.suppress(OSError):
                if time.time() - busy.stat().st_mtime < 30:
                    continue  # downloading, or waiting for the student
            waited += 0.25
            if waited > HEALTH_WAIT_S:
                log(f"update.failed {app}: not healthy within {HEALTH_WAIT_S:.0f} s")
                restart([], failed=app)
                os._exit(1)  # the job object stops the version's backend and Ollama

    watcher = threading.Thread(target=watch, name="trial-health", daemon=True)
    watcher.start()
    try:
        code = run(version, [])
    except Exception:  # noqa: BLE001 - a version that cannot load is a failed try
        code, why = 1, traceback.format_exc()
    else:
        why = "closed before it was ready" if code == 0 else f"exit code {code}"
    stop.set()
    watcher.join()
    if healthy.is_set() or marker.exists():  # healthy: whatever happens now, never restored over
        if not healthy.is_set():
            promote(data, pair, marker)  # if this fails too, the next start promotes it
        return code
    if code == RESTART:
        return code
    log(f"update.failed {app}: {why}")
    if code != 0:
        restart([], failed=app)
        return code
    try:  # closed by the student (or a double click found MITRA open): counted, nothing reopens
        end_trial(data, pair, "give up" if pair["tries"] >= TRIES else "retry")
    except Exception as error:  # noqa: BLE001 - the next start finds `next` as it was
        log(f"update.failed {app}: {type(error).__name__}: {error}")
    return code


def log(message: str) -> None:
    """Appends to the data folder's logs\\start.log: pythonw.exe has nowhere else to put it."""
    with contextlib.suppress(Exception):  # a log that cannot be written must not hide anything
        logs = data_dir() / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with (logs / "start.log").open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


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
    argv = sys.argv[1:] if argv is None else argv
    os.environ.pop(HEALTH, None)
    failed = os.environ.pop(FAILED, None)
    try:
        state = read_state()
        if os.environ.pop(AFTER, None) and data_dir():  # restarted: let the last process end
            wait_while(lambda: running(data_dir()) or trying(data_dir()))
        code = None
        if state and "next" in state and not argv:  # the shortcut, not Setup or support
            data = data_dir()
            # A click while MITRA runs is not a try, but one during a try waits for its end.
            if data and (not running(data) or unended(state["next"]) and trying(data)):
                code = try_next(data, failed)
                state = read_state()
        if code is None:
            code = run(None if state is None else version_folders(state.get("current")), argv)
        if code == RESTART:
            restart(argv)
            return 0
        return code
    except BrokenInstall as error:
        return fail(str(error))
    except Exception as error:  # noqa: BLE001 - a version that cannot even load says so
        return fail(f"{type(error).__name__}: {error}", traceback.format_exc())


if __name__ == "__main__":
    sys.exit(main())
