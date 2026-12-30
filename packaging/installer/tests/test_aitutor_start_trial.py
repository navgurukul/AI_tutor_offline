"""The starter's safety net (#149 step 2): it tries a new version, keeps it once healthy, and
goes back after two failed tries. Each test runs the real starter, in its own processes, on fake
version folders whose launchers succeed, crash, fail to import, hang, or ask for a restart."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

START = Path(__file__).resolve().parents[1] / "start"
sys.path.insert(0, str(START))
import aitutor_start as starter

# Appends "<app> <pid>" to $RUNS, then does what the folder's behaviour.txt says.
FAKE_LAUNCHER = """
import os, sqlite3, sys, time
from pathlib import Path
app = Path(__file__).resolve().parents[1]
behaviour = (app / "behaviour.txt").read_text().strip()
with open(os.environ["RUNS"], "a") as runs:
    runs.write(f"{app.name} {os.getpid()}\\n")
db = Path(os.environ["AITUTOR_DATA_DIR"]) / "data" / "tutor.db"
with sqlite3.connect(db) as connection:
    connection.execute("insert into chats values (?)", (app.name,))
if behaviour == "import error":
    raise ImportError("broken on purpose")
if behaviour == "crash":
    sys.exit(3)
if behaviour == "hang":
    time.sleep(60)
if behaviour == "restart once" and not (app / "restarted").exists():
    (app / "restarted").write_text("")
    sys.exit(75)
if behaviour == "busy, then healthy":  # downloads models for longer than the health wait
    for _ in range(15):
        Path(os.environ["AITUTOR_HEALTH_FILE"] + ".busy").touch()
        time.sleep(0.2)
    behaviour = "healthy"
if behaviour == "slow, then healthy":
    time.sleep(1.5)
    behaviour = "healthy"
if behaviour == "healthy, then crash" and os.environ.get("AITUTOR_HEALTH_FILE"):
    Path(os.environ["AITUTOR_HEALTH_FILE"]).write_text("ok")
    time.sleep(0.5)
    sys.exit(3)
if behaviour == "healthy" and os.environ.get("AITUTOR_HEALTH_FILE"):
    Path(os.environ["AITUTOR_HEALTH_FILE"]).write_text("ok")
    time.sleep(0.5)  # the window stays open a moment
"""
OLD = {"app": "app-1.0.0", "runtime": "runtime-aaa111"}
NEW = {"app": "app-1.1.0", "runtime": "runtime-aaa111"}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "install"
    shutil.copytree(START, root / "start", ignore=shutil.ignore_patterns("__pycache__"))
    (root / "runtime-aaa111" / "site-packages").mkdir(parents=True)
    version(root, "app-1.0.0", "plain")
    (tmp_path / "data" / "data").mkdir(parents=True)
    with contextlib.closing(sqlite3.connect(tmp_path / "data" / "data" / "tutor.db")) as db:
        db.execute("create table chats (text)")
        db.execute("insert into chats values ('before')")
        db.commit()
    return root


def version(root: Path, app: str, behaviour: str) -> None:
    (root / app / "launcher").mkdir(parents=True, exist_ok=True)
    (root / app / "launcher" / "aitutor_launcher.py").write_text(FAKE_LAUNCHER)
    (root / app / "config").mkdir(exist_ok=True)
    (root / app / "config" / "app.json").write_text('{"runtime_id": "aaa111"}')
    (root / app / "behaviour.txt").write_text(behaviour)


def write_state(root: Path, state: dict) -> None:
    (root / "current.json").write_text(json.dumps(state))


def state(root: Path) -> dict:
    return json.loads((root / "current.json").read_text())


def start_env(root: Path, wait_s: str = "1.5") -> dict:
    data = root.parent / "data"
    env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    return env | {"AITUTOR_DATA_DIR": str(data), "RUNS": str(data / "runs.txt"),
                  "AITUTOR_HEALTH_WAIT_S": wait_s, "PYTHONDONTWRITEBYTECODE": "1"}


def start(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / "start" / "aitutor_start.py"), *args],
                          env=start_env(root), capture_output=True, encoding="utf-8", timeout=60,
                          check=False)


def runs(root: Path) -> list[str]:
    path = root.parent / "data" / "runs.txt"
    return [line.split()[0] for line in path.read_text().splitlines()] if path.exists() else []


def wait_for(check, timeout: float = 30) -> None:
    """Failed tries go on in fresh, detached processes: waits for the last one."""
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "the starter's processes did not finish in time"
        time.sleep(0.1)


def chats(root: Path) -> list[str]:
    with contextlib.closing(sqlite3.connect(root.parent / "data" / "data" / "tutor.db")) as db:
        return [row[0] for row in db.execute("select text from chats")]


def backups(root: Path) -> list[Path]:
    return list((root.parent / "data" / "updates").glob("tutor-before-*"))


@contextlib.contextmanager
def launcher_running(data: Path):  # noqa: ANN201
    """Holds what a running launcher holds: its Windows mutex, or its flock elsewhere."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        mutex = kernel32.CreateMutexW(None, False, "Global\\AITutor.Launcher")
        try:
            yield
        finally:
            kernel32.CloseHandle(mutex)
        return
    handle = starter.lock(data / "launcher.lock")
    try:
        yield
    finally:
        handle.close()


def start_log(root: Path) -> str:
    return (root.parent / "data" / "logs" / "start.log").read_text(encoding="utf-8")


def test_a_healthy_trial_is_backed_up_tried_and_kept(root: Path) -> None:
    version(root, "app-1.1.0", "healthy")
    write_state(root, {"current": OLD, "next": NEW})

    assert start(root).returncode == 0

    assert runs(root) == ["app-1.1.0"]
    assert state(root) == {"current": NEW, "previous": OLD}
    assert chats(root) == ["before", "app-1.1.0"]  # kept: the new version works
    assert not backups(root)  # good only until the trial ends
    assert "update.installed app-1.1.0 (was app-1.0.0)" in start_log(root)
    assert not list((root.parent / "data" / "updates").glob("healthy-*"))


@pytest.mark.parametrize("behaviour", ["crash", "import error", "hang"])
def test_after_two_failed_tries_it_goes_back_and_never_tries_again(
        root: Path, behaviour: str) -> None:
    version(root, "app-1.1.0", behaviour)
    write_state(root, {"current": OLD, "next": NEW})

    # A failed try: the student gets the current version at once, as tutor.db was before.
    start(root)
    wait_for(lambda: len(runs(root)) == 2)
    assert runs(root) == ["app-1.1.0", "app-1.0.0"]
    assert state(root) == {"current": OLD, "next": {**NEW, "tries": 1}}
    assert chats(root) == ["before", "app-1.0.0"]
    assert not backups(root)  # the current version's chats are newer than any copy

    # The next start tries again; a second failed try puts the version aside for good.
    start(root)
    wait_for(lambda: len(runs(root)) == 4)
    assert runs(root)[2:] == ["app-1.1.0", "app-1.0.0"]
    assert state(root) == {"current": OLD}
    bad = json.loads((root.parent / "data" / "updates" / "bad.json").read_text())
    assert bad == {"apps": ["app-1.1.0"]}
    assert chats(root) == ["before", "app-1.0.0", "app-1.0.0"]  # no chat of a failed try
    assert not backups(root)
    written = start_log(root)
    assert written.count("update.failed app-1.1.0") == 2
    assert "update.rolled_back app-1.1.0" in written

    # The updater offers it again: it is not tried.
    write_state(root, {"current": OLD, "next": NEW})
    assert start(root).returncode == 0
    assert runs(root)[4:] == ["app-1.0.0"]
    assert state(root) == {"current": OLD}


def test_a_click_while_mitra_runs_is_not_a_try(root: Path) -> None:
    version(root, "app-1.1.0", "crash")
    write_state(root, {"current": OLD, "next": NEW})
    data = root.parent / "data"
    with launcher_running(data):
        assert start(root).returncode == 0

    assert runs(root) == ["app-1.0.0"]  # which only opens another window
    assert state(root) == {"current": OLD, "next": NEW}
    assert not (data / "updates").exists()


def test_closing_a_trial_before_it_is_ready_counts_as_a_try(root: Path) -> None:
    version(root, "app-1.1.0", "plain")  # exits 0 without ever being healthy
    write_state(root, {"current": OLD, "next": NEW})

    assert start(root).returncode == 0
    time.sleep(1)  # nothing reopens: the student closed it

    assert runs(root) == ["app-1.1.0"]
    assert state(root) == {"current": OLD, "next": {**NEW, "tries": 1}}
    assert chats(root) == ["before"]  # put back, as after any try that ends short of current
    assert not backups(root)  # the current version may run next: its chats come after the copy


def test_setup_and_support_commands_never_start_a_trial(root: Path) -> None:
    version(root, "app-1.1.0", "healthy")
    write_state(root, {"current": OLD, "next": NEW})

    assert start(root, "--check").returncode == 0

    assert runs(root) == ["app-1.0.0"]
    assert state(root) == {"current": OLD, "next": NEW}


def test_the_restart_code_starts_a_fresh_starter(root: Path) -> None:
    version(root, "app-1.0.0", "restart once")
    write_state(root, {"current": OLD})

    assert start(root).returncode == 0
    wait_for(lambda: len(runs(root)) == 2)

    lines = (root.parent / "data" / "runs.txt").read_text().splitlines()
    pids = [line.split()[1] for line in lines]
    assert runs(root) == ["app-1.0.0", "app-1.0.0"] and pids[0] != pids[1]


def test_without_next_nothing_more_happens(root: Path, monkeypatch) -> None:
    """No lock check, no data folder reads beyond the log's: the start is as before."""
    monkeypatch.setattr(starter, "INSTALL", root)
    monkeypatch.setattr(starter, "running", lambda data: pytest.fail("checked for MITRA"))
    monkeypatch.setattr(starter, "try_next", lambda *args: pytest.fail("tried a version"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(root.parent / "data"))
    monkeypatch.setenv("RUNS", str(root.parent / "data" / "runs.txt"))
    write_state(root, {"current": OLD, "previous": NEW})

    assert starter.main([]) == 0

    assert runs(root) == ["app-1.0.0"]
    assert not (root.parent / "data" / "updates").exists()


def test_a_write_cut_short_leaves_current_json_as_it_was(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "current.json"
    path.write_text(json.dumps({"current": OLD}))

    def power_cut(value, out, **kwargs) -> None:
        out.write(json.dumps(value)[:20])
        raise OSError("the power went off")

    monkeypatch.setattr(starter.json, "dump", power_cut)
    with pytest.raises(OSError):
        starter.write_json(path, {"current": NEW, "previous": OLD})

    assert json.loads(path.read_text()) == {"current": OLD}  # the old file, whole
    monkeypatch.undo()
    starter.write_json(path, {"current": NEW, "previous": OLD})  # the next write still works
    assert json.loads(path.read_text()) == {"current": NEW, "previous": OLD}


@pytest.mark.parametrize("handle", [0, 0x7FFF_FFFF_1234])  # none, or a handle past 32 bits
def test_on_windows_mitra_runs_while_its_launchers_mutex_exists(
        handle: int, tmp_path: Path, monkeypatch) -> None:
    import ctypes
    from types import SimpleNamespace

    asked, closed = [], []

    def open_mutex(access, inherit, name):
        asked.append(name)
        return handle

    def close_handle(value):
        closed.append(value)

    kernel32 = SimpleNamespace(OpenMutexW=open_mutex, CloseHandle=close_handle)
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: kernel32, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(starter, "settings", lambda: {"name": "AITutor-Test"})

    assert starter.running(tmp_path) is bool(handle)
    assert asked == ["Global\\AITutor-Test.Launcher"]
    assert closed == ([handle] if handle else [])


def test_the_launcher_reports_health_only_to_a_starter_that_asked(tmp_path, monkeypatch) -> None:
    sys.path.insert(0, str(START.parent / "launcher"))
    import aitutor_launcher as launcher

    monkeypatch.delenv("AITUTOR_HEALTH_FILE", raising=False)
    launcher.report_healthy()  # nothing asked: nothing written, nothing raised
    marker = tmp_path / "healthy-app-1.1.0"
    monkeypatch.setenv("AITUTOR_HEALTH_FILE", str(marker))
    launcher.report_healthy()
    assert marker.is_file()


def tutor_db(root: Path) -> Path:
    return root.parent / "data" / "data" / "tutor.db"


# A version that migrates tutor.db and then dies with its connection open, leaving a -wal file.
DIES_MID_WRITE = """
import os, sqlite3
from pathlib import Path
app = Path(__file__).resolve().parents[1]
with open(os.environ["RUNS"], "a") as runs:
    runs.write(f"{app.name} {os.getpid()}\\n")
db = sqlite3.connect(Path(os.environ["AITUTOR_DATA_DIR"]) / "data" / "tutor.db")
db.execute("pragma wal_autocheckpoint=0")
db.execute("delete from chats")
db.execute("create table if not exists added_by_the_new_version (x)")
db.commit()
os._exit(9)
"""


def test_backup_and_restore_keep_every_chat_of_a_wal_database(root: Path) -> None:
    """The chats still in the -wal file are backed up and restored; a killed version's
    leftover -wal does not come back. A hard kill starts nothing: the next click counts on."""
    version(root, "app-1.1.0", "plain")
    (root / "app-1.1.0" / "launcher" / "aitutor_launcher.py").write_text(DIES_MID_WRITE)
    write_state(root, {"current": OLD, "next": NEW})

    with contextlib.closing(sqlite3.connect(tutor_db(root))) as held:
        held.execute("pragma journal_mode=wal")
        held.execute("pragma wal_autocheckpoint=0")
        held.executemany("insert into chats values (?)", [(f"chat {n}",) for n in range(500)])
        held.commit()
        assert tutor_db(root).with_name("tutor.db-wal").stat().st_size > 0
        start(root)  # try 1, with the connection still open
    start(root)  # try 2
    assert state(root)["next"]["tries"] == 2
    assert start(root).returncode == 0  # gives up, restores, opens the old one

    assert runs(root) == ["app-1.1.0", "app-1.1.0", "app-1.0.0"]
    assert chats(root) == ["before", *[f"chat {n}" for n in range(500)], "app-1.0.0"]
    with contextlib.closing(sqlite3.connect(tutor_db(root))) as db:
        assert db.execute("pragma integrity_check").fetchone() == ("ok",)
        tables = [row[0] for row in db.execute("select name from sqlite_master")]
    assert tables == ["chats"]


@pytest.mark.parametrize(("damage", "opens"), [
    ("corrupt current.json", False), ("corrupt bad.json", True), ("bad.json is a list", True),
    ("bad.json apps is null", True), ("next folder missing", True), ("next is empty", True),
    ("next tries is text", True),
])
def test_damaged_update_files_never_loop(root: Path, damage: str, opens: bool) -> None:
    version(root, "app-1.1.0", "crash")
    write_state(root, {"current": OLD, "next": NEW})
    updates = root.parent / "data" / "updates"
    updates.mkdir()
    if damage == "corrupt current.json":
        (root / "current.json").write_text('{"current": {')
    elif damage.startswith("corrupt bad"):
        (updates / "bad.json").write_text('{"apps": [')
    elif damage == "bad.json is a list":
        (updates / "bad.json").write_text("[]")
    elif damage == "bad.json apps is null":
        (updates / "bad.json").write_text('{"apps": null}')
    elif damage == "next folder missing":
        shutil.rmtree(root / "app-1.1.0")
    else:
        pair = {} if damage == "next is empty" else {**NEW, "tries": "many"}
        write_state(root, {"current": OLD, "next": pair})

    # A damaged bad.json counts as empty, so the version is still tried, twice, and listed.
    tried = damage.startswith(("corrupt bad", "bad.json"))
    for count in ((2, 4, 5) if tried else (0, 0, 0) if not opens else (1, 2, 3)):
        result = start(root)
        assert result.returncode == (3 if tried and count < 5 else 0 if opens else 1)
        wait_for(lambda count=count: len(runs(root)) == count)
    time.sleep(1)  # any process a start left behind would have run by now

    if tried:
        assert runs(root) == ["app-1.1.0", "app-1.0.0"] * 2 + ["app-1.0.0"]
        assert "update.bad_list_reset" in start_log(root)
        assert json.loads((updates / "bad.json").read_text()) == {"apps": ["app-1.1.0"]}
    else:
        assert runs(root) == (["app-1.0.0"] * 3 if opens else [])
    if not opens:
        assert "could not start" in result.stderr


def test_a_next_that_is_not_an_object_still_opens_current(root: Path) -> None:
    write_state(root, {"current": OLD, "next": "app-1.1.0"})

    assert start(root).returncode == 0
    assert runs(root) == ["app-1.0.0"]


def test_a_next_never_tried_does_not_restore_an_old_backup(root: Path) -> None:
    updates = root.parent / "data" / "updates"
    updates.mkdir()
    # Left by an earlier trial of the same version, before the student's latest chats.
    shutil.copy2(tutor_db(root), updates / "tutor-before-app-1.1.0.db")
    with contextlib.closing(sqlite3.connect(tutor_db(root))) as db:
        db.execute("insert into chats values ('since then')")
        db.commit()
    write_state(root, {"current": OLD, "next": NEW})  # its folder was never unpacked

    assert start(root).returncode == 0

    assert chats(root) == ["before", "since then", "app-1.0.0"]


def test_the_backup_stays_the_one_from_before_the_first_try(root: Path) -> None:
    version(root, "app-1.1.0", "plain")  # writes to tutor.db, then is closed before ready
    write_state(root, {"current": OLD, "next": NEW})
    start(root)
    (root / "app-1.1.0" / "behaviour.txt").write_text("crash")

    start(root)
    wait_for(lambda: runs(root)[-1:] == ["app-1.0.0"])

    assert chats(root) == ["before", "app-1.0.0"]


def test_a_database_the_new_version_damaged_is_restored(root: Path) -> None:
    version(root, "app-1.1.0", "plain")
    (root / "app-1.1.0" / "launcher" / "aitutor_launcher.py").write_text(
        "import os, sys\nfrom pathlib import Path\n"
        "data = Path(os.environ['AITUTOR_DATA_DIR']) / 'data'\n"
        "(data / 'tutor.db').write_bytes(b'garbage' * 1000)\nsys.exit(3)\n")
    (root / "app-1.0.0" / "launcher" / "aitutor_launcher.py").write_text(
        "import os\nopen(os.environ['RUNS'], 'a').write(f'app-1.0.0 {os.getpid()}\\n')\n")
    write_state(root, {"current": OLD, "next": NEW})

    start(root)
    wait_for(lambda: runs(root)[-1:] == ["app-1.0.0"])

    assert chats(root) == ["before"]


def test_a_double_click_counts_one_try_and_takes_one_backup(root: Path) -> None:
    version(root, "app-1.1.0", "slow, then healthy")
    write_state(root, {"current": OLD, "next": NEW})
    command = [sys.executable, str(root / "start" / "aitutor_start.py")]
    first = subprocess.Popen(command, env=start_env(root, "10"))
    try:
        wait_for(lambda: runs(root) == ["app-1.1.0"])  # the first click is trying it
        second = subprocess.run(command, env=start_env(root, "10"), timeout=60, check=False)
    finally:
        assert first.wait(timeout=60) == 0
    assert second.returncode == 0

    assert state(root) == {"current": NEW, "previous": OLD}
    assert start_log(root).count("update.trying") == 1
    assert runs(root) == ["app-1.1.0", "app-1.1.0"]  # the second opened the new version
    assert not backups(root)


def test_time_spent_downloading_models_is_not_held_against_the_version(root: Path) -> None:
    version(root, "app-1.1.0", "busy, then healthy")  # 3 s busy; the wait is 1.5 s
    write_state(root, {"current": OLD, "next": NEW})

    assert start(root).returncode == 0

    assert runs(root) == ["app-1.1.0"]
    assert state(root) == {"current": NEW, "previous": OLD}
    assert "update.failed" not in start_log(root)


def test_the_launcher_keeps_its_busy_marker_fresh_while_it_downloads(tmp_path, monkeypatch) -> None:
    sys.path.insert(0, str(START.parent / "launcher"))
    import aitutor_launcher as launcher

    marker = tmp_path / "healthy-app-1.1.0"
    monkeypatch.setenv("AITUTOR_HEALTH_FILE", str(marker))
    with launcher.busy():
        wait_for(lambda: Path(f"{marker}.busy").exists(), timeout=5)
    monkeypatch.delenv("AITUTOR_HEALTH_FILE")
    with launcher.busy():  # no starter asked: nothing is written
        pass


def half_tried(root: Path) -> Path:
    """A trial whose first try was killed after it changed tutor.db; returns its backup."""
    updates = root.parent / "data" / "updates"
    updates.mkdir()
    backup = updates / "tutor-before-app-1.1.0-1.db"
    shutil.copy2(tutor_db(root), backup)
    with contextlib.closing(sqlite3.connect(tutor_db(root))) as db:
        db.execute("delete from chats")
        db.commit()
    write_state(root, {"current": OLD, "next": {**NEW, "tries": 1, "backup": backup.name}})
    return backup


def test_a_restore_that_fails_keeps_the_backup(root: Path, monkeypatch) -> None:
    backup = half_tried(root)
    monkeypatch.setattr(starter, "INSTALL", root)
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(root.parent / "data"))

    def disk_full(*args) -> None:
        raise OSError("no space left on device")

    monkeypatch.setattr(starter, "restore", disk_full)
    starter.go_back(root.parent / "data", state(root)["next"], False)

    kept = backup.with_name("tutor-before-app-1.1.0-kept.db")  # never restored or deleted
    assert kept.exists() and not backup.exists()


def test_a_new_version_gone_after_a_killed_try_still_restores(root: Path) -> None:
    half_tried(root)  # its folder is then gone, such as to antivirus

    assert start(root).returncode == 0

    assert chats(root) == ["before", "app-1.0.0"]
    assert state(root) == {"current": OLD}
    assert not backups(root)


def test_chats_from_current_between_two_tries_survive_the_second(root: Path) -> None:
    version(root, "app-1.1.0", "plain")
    write_state(root, {"current": OLD, "next": NEW})
    start(root)  # try 1, closed before it was ready
    start(root, "--check")  # then the current version runs: Setup's check here
    assert chats(root) == ["before", "app-1.0.0"]
    (root / "app-1.1.0" / "behaviour.txt").write_text("crash")

    start(root)  # try 2 fails, the last
    wait_for(lambda: len(runs(root)) == 4)

    assert runs(root) == ["app-1.1.0", "app-1.0.0", "app-1.1.0", "app-1.0.0"]
    assert chats(root) == ["before", "app-1.0.0", "app-1.0.0"]
    assert state(root) == {"current": OLD}
    assert not backups(root)


def given_up(root: Path) -> None:
    """A restore that failed: `next` is forgotten for good and the copy is kept, not restored."""
    data = root.parent / "data"
    assert state(root) == {"current": OLD}
    assert json.loads((data / "updates" / "bad.json").read_text()) == {"apps": ["app-1.1.0"]}
    assert [path.name for path in backups(root)] == ["tutor-before-app-1.1.0-kept.db"]
    assert "update.restore_failed app-1.1.0" in start_log(root)
    with contextlib.closing(sqlite3.connect(backups(root)[0])) as db:
        assert [row[0] for row in db.execute("select text from chats")] == ["before"]


@pytest.mark.parametrize(("error", "moved_aside"), [
    ("database or disk is full", False), ("database is locked", False),
    ("file is not a database", True), ("database disk image is malformed", True),
])
def test_only_a_damaged_database_is_moved_aside(
        root: Path, monkeypatch, error: str, moved_aside: bool) -> None:
    half_tried(root)
    data = root.parent / "data"
    monkeypatch.setattr(starter, "INSTALL", root)
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(data))

    def copy_fails(source, target) -> None:
        raise (sqlite3.DatabaseError if moved_aside else sqlite3.OperationalError)(error)

    monkeypatch.setattr(starter, "copy_db", copy_fails)
    starter.go_back(data, state(root)["next"], False)

    assert (data / "data" / "tutor-damaged-app-1.1.0.db").exists() is moved_aside
    if moved_aside:  # the copy goes back as a plain file, checked, then deleted
        assert chats(root) == ["before"]
        assert state(root) == {"current": OLD, "next": {**NEW, "tries": 1}}
        assert not backups(root)
    else:  # the student's file stays where it is, as the failed version left it
        assert chats(root) == []
        given_up(root)


def test_a_database_held_for_good_does_not_hold_up_the_start(root: Path, monkeypatch) -> None:
    half_tried(root)
    data = root.parent / "data"
    monkeypatch.setattr(starter, "INSTALL", root)
    monkeypatch.setattr(starter, "RESTORE_S", 1.0)
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(data))

    with contextlib.closing(sqlite3.connect(tutor_db(root))) as holder:
        holder.execute("begin exclusive")  # a stray process that never lets go
        began = time.monotonic()
        starter.go_back(data, state(root)["next"], False)
        assert time.monotonic() - began < 10
        holder.rollback()

    assert chats(root) == []
    assert "stayed locked" in start_log(root)
    given_up(root)


def test_the_restore_waits_for_a_killed_backend_to_let_go(root: Path) -> None:
    half_tried(root)
    data = root.parent / "data"
    holder = subprocess.Popen(  # holds tutor.db for 2 s, as a backend the job object is stopping
        [sys.executable, "-c", "import sqlite3, sys, time\n"
         "db = sqlite3.connect(sys.argv[1]); db.execute('begin exclusive')\n"
         "print('held', flush=True); time.sleep(2)", str(tutor_db(root))],
        stdout=subprocess.PIPE, encoding="utf-8")
    try:
        assert holder.stdout.readline() == "held\n"
        assert start(root).returncode == 0
    finally:
        holder.wait(timeout=30)

    assert chats(root) == ["before", "app-1.0.0"]
    assert not backups(root)
    assert "restore_failed" not in start_log(root)



@pytest.mark.parametrize(("behaviour", "code"), [("healthy", 0), ("healthy, then crash", 3)])
def test_a_version_that_was_healthy_is_never_restored_over(
        root: Path, monkeypatch, behaviour: str, code: int) -> None:
    data = root.parent / "data"
    version(root, "app-1.1.0", behaviour)
    write_state(root, {"current": OLD, "next": NEW})
    write_json = starter.write_json

    def current_json_held(path: Path, value: dict) -> None:  # antivirus holds current.json
        if value.get("current") == NEW:
            raise PermissionError("current.json is in use")
        write_json(path, value)

    for name, value in [("INSTALL", root), ("write_json", current_json_held), ("held", []),
                        ("restart", lambda *args, **kwargs: pytest.fail("restarted"))]:
        monkeypatch.setattr(starter, name, value)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    monkeypatch.delenv("AITUTOR_HEALTH_FILE", raising=False)
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(data))
    monkeypatch.setenv("RUNS", str(data / "runs.txt"))
    try:
        assert starter.main([]) == code  # cannot become current, at health or at the end
    finally:
        for handle in starter.held:
            handle.close()

    assert chats(root) == ["before", "app-1.1.0"]  # what the student did in it stays
    assert state(root)["next"]["tries"] == 1
    assert (data / "updates" / "healthy-app-1.1.0").exists()
    monkeypatch.undo()

    assert start(root).returncode == 0  # current.json can be written again: it is promoted

    assert state(root) == {"current": NEW, "previous": OLD}
    assert runs(root) == ["app-1.1.0", "app-1.1.0"]
    assert chats(root) == ["before", "app-1.1.0", "app-1.1.0"]
    assert not backups(root) and not list((data / "updates").glob("healthy-*"))


def test_no_ending_restores_over_a_version_that_was_healthy(root: Path, monkeypatch) -> None:
    backup = half_tried(root)
    data = root.parent / "data"
    (data / "updates" / "healthy-app-1.1.0").write_text("ok")
    monkeypatch.setattr(starter, "INSTALL", root)
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(data))

    starter.go_back(data, state(root)["next"], True)

    assert chats(root) == []  # as the healthy version left it
    assert backup.with_name("tutor-before-app-1.1.0-kept.db").exists()
    assert state(root) == {"current": OLD}


# A launcher that takes the MITRA lock as the real one does: a second one only opens a window.
TAKES_THE_LOCK = """
import os, sqlite3, sys, time
from pathlib import Path
app = Path(__file__).resolve().parents[1]
data = Path(os.environ["AITUTOR_DATA_DIR"])

def first_instance():
    global held
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        held = kernel32.CreateMutexW(None, False, "Global\\\\AITutor.Launcher")
        return ctypes.get_last_error() != 183
    import fcntl
    held = (data / "launcher.lock").open("a")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True

def record():
    with open(os.environ["RUNS"], "a") as runs:
        runs.write(f"{app.name} {os.getpid()}\\n")
"""
# The working version: a second to import, then a lesson, and the window stays open a while.
LESSON = TAKES_THE_LOCK + """
time.sleep(1)
if first_instance():
    with sqlite3.connect(data / "data" / "tutor.db") as db:
        db.execute("insert into chats values ('lesson')")
    record()
    time.sleep(8)
else:
    record()
"""


def patch_starter(root: Path, old: str, new: str) -> None:
    """Changes this install's copy of the starter, to force an order of events."""
    path = root / "start" / "aitutor_start.py"
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")


def idle(data: Path) -> bool:
    return not starter.running(data) and not starter.trying(data)


@pytest.mark.parametrize("takes_the_lock", [False, True])
def test_a_double_click_on_a_crashing_version_never_loses_the_lesson(
        root: Path, takes_the_lock: bool) -> None:
    version(root, "app-1.1.0", "plain")
    crash = "first_instance()\n" if takes_the_lock else ""
    (root / "app-1.1.0" / "launcher" / "aitutor_launcher.py").write_text(
        TAKES_THE_LOCK + crash + "record()\ntime.sleep(0.8)\nsys.exit(3)\n")
    (root / "app-1.0.0" / "launcher" / "aitutor_launcher.py").write_text(LESSON)
    # The fresh starter after the failed try is slow, so the second click is there first, and it
    # gives up waiting for an open MITRA before the lesson ends (3 s here, 60 s for real).
    patch_starter(root, "seconds: float = 60", "seconds: float = 3")
    patch_starter(root, "            wait_while(lambda: running(data_dir())",
                  "            time.sleep(2)\n            wait_while(lambda: running(data_dir())")
    write_state(root, {"current": OLD, "next": NEW})
    data = root.parent / "data"
    command = [sys.executable, str(root / "start" / "aitutor_start.py")]

    first = subprocess.Popen(command, env=start_env(root, "10"))
    try:
        wait_for(lambda: runs(root) == ["app-1.1.0"])
        subprocess.run(command, env=start_env(root, "10"), timeout=60, check=False)
    finally:
        first.wait(timeout=60)
    wait_for(lambda: len(runs(root)) == 3 and idle(data))

    start(root)  # the second try fails too
    wait_for(lambda: len(runs(root)) == 5 and idle(data))

    assert chats(root) == ["before", "lesson", "lesson"]
    assert state(root) == {"current": OLD}
    assert not backups(root)


def test_a_second_click_opens_nothing_while_the_new_version_is_still_starting(root: Path) -> None:
    """Opening `current` then would take the MITRA lock from the trial, and put a lesson on top
    of the backup."""
    version(root, "app-1.1.0", "slow, then healthy")
    patch_starter(root, "seconds: float = 60", "seconds: float = 0.3")
    write_state(root, {"current": OLD, "next": NEW})
    command = [sys.executable, str(root / "start" / "aitutor_start.py")]

    first = subprocess.Popen(command, env=start_env(root, "10"))
    try:
        wait_for(lambda: runs(root) == ["app-1.1.0"])
        second = subprocess.run(command, env=start_env(root, "10"), timeout=60, check=False)
    finally:
        assert first.wait(timeout=60) == 0

    assert second.returncode == 0
    assert runs(root) == ["app-1.1.0"]
    assert state(root) == {"current": NEW, "previous": OLD}


def test_a_second_click_that_gives_up_waiting_never_opens_current_over_the_backup(
        root: Path) -> None:
    """The new version is open but not healthy for longer than the second click waits, then dies
    while a `current` opened by that click would still be importing."""
    version(root, "app-1.1.0", "plain")
    (root / "app-1.1.0" / "launcher" / "aitutor_launcher.py").write_text(
        TAKES_THE_LOCK + "first_instance()\nrecord()\ntime.sleep(4)\nsys.exit(3)\n")
    (root / "app-1.0.0" / "launcher" / "aitutor_launcher.py").write_text(
        LESSON.replace("time.sleep(1)", "time.sleep(2)"))
    patch_starter(root, "seconds: float = 60", "seconds: float = 3")
    patch_starter(root, "            wait_while(lambda: running(data_dir())",
                  "            time.sleep(2.5)\n            wait_while(lambda: running(data_dir())")
    write_state(root, {"current": OLD, "next": NEW})
    data = root.parent / "data"
    command = [sys.executable, str(root / "start" / "aitutor_start.py")]

    first = subprocess.Popen(command, env=start_env(root, "10"))
    try:
        wait_for(lambda: runs(root) == ["app-1.1.0"])
        second = subprocess.run(command, env=start_env(root, "10"), timeout=60, check=False)
        opened_by_then = runs(root)
    finally:
        first.wait(timeout=60)
    wait_for(lambda: len(runs(root)) >= 2 and idle(data))
    so_far = len(runs(root))

    start(root)  # the second try fails too
    wait_for(lambda: len(runs(root)) >= so_far + 2 and idle(data))

    assert chats(root) == ["before", "lesson", "lesson"]
    assert state(root) == {"current": OLD}
    assert not backups(root)
    assert second.returncode == 0
    assert opened_by_then == ["app-1.1.0"]
