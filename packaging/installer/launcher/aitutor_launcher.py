"""Starts MITRA on a student's laptop: its models, then Ollama, then tutor-api, then the
app window.

Interim launcher for test builds, until AITutor.exe (12) replaces it. It runs on the bundled
Python as `pythonw.exe aitutor_launcher.py`, so no console window appears, and uses only the
standard library. What it keeps from 12:

- One instance per machine (a named mutex). A second start only opens another window.
- Every process it starts runs in a Windows Job Object that is closed when the launcher exits,
  however it exits, so Ollama and the backend never outlive it.
- Closing the app window stops everything and gives the memory back (8 GB laptops).

The installer carries no models. The first start downloads them (aitutor_models.py) and shows
how far it got in the app window itself, on a "Getting MITRA ready" page that this
launcher serves until tutor-api takes over the address (aitutor_setup.py), or in a small window
without Chrome or Edge. An interrupted download carries on where it stopped at the next start.
`--download-models` does the same with no window, for a script, or for Setup to run in the
background. `--check` proves an installed copy works without starting it; the installer runs it.

Paths come from where this file is installed (<app>\\launcher\\), and from
<install>\\config\\launcher.json, which Setup writes: the install's name, its data folder, and which
Ollama and model folder to use. The data folder, %LOCALAPPDATA%\\<name> by default, holds the
students' data, the logs and the downloaded models. A lite install points Ollama at the one an
earlier AI Tutor (the POC) installed, with its chat model, instead of its own. For a smoke test
outside Windows, AITUTOR_LAUNCHER_PYTHON, AITUTOR_LAUNCHER_OLLAMA, AITUTOR_LAUNCHER_OLLAMA_MODELS
and AITUTOR_DATA_DIR replace the bundled Python, Ollama, Ollama model folder and data folder.

A Windows install keeps each version in its own folder (#149): this file runs from
<install>\\app-<version>\\launcher\\, started by <install>\\start\\aitutor_start.py, on
<install>\\python\\, with the packages and Ollama of the runtime-<id>\\ folder its
config\\app.json names. Without app.json the install is flat, and <app> is <install>.

The Mac test build (packaging/macos) runs this same file from inside its .app, on the bundled
python/bin/python3, installed for one user in ~/Applications. Its launcher.json, written by the
payload build, names the install, so the data folder is ~/Library/Application Support/AITutor-Test.
macOS has no job objects, so the children are stopped on the way out instead, and
whatever a force quit left running is stopped at the next start.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import logging
import logging.handlers
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO

import aitutor_models as models
import aitutor_setup as setup
import aitutor_update as update

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
APP = Path(__file__).resolve().parents[1]


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a BOM
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def layout(app: Path) -> tuple[Path, Path]:
    """The install folder and the runtime folder (packages, Ollama) of the version in `app`:
    both are `app` itself for a flat install."""
    runtime_id = read_json(app / "config" / "app.json").get("runtime_id")
    if not isinstance(runtime_id, str) or not runtime_id:
        return app, app
    return app.parent, app.parent / f"runtime-{runtime_id}"


INSTALL, RUNTIME = layout(APP)


def local_app_data() -> Path:
    """Per user and never roaming: gigabytes of models must not follow a school profile around."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return Path.home() / "Library" / "Application Support"


def prompt_min_version(settings: dict) -> int | None:
    """The prod prompt version a release installer was built with (#79), or None: a test build
    has none, and anything but a positive number is ignored rather than stopping the app."""
    value = settings.get("prompt_min_version")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


SETTINGS = read_json(INSTALL / "config" / "launcher.json")
# The commit the payload was built from, such as e612ab0. tutor-api adds it to the version the
# UI shows, so a tester can say which build they used.
BUILD_ID = str(read_json(APP / "config" / "build.json").get("commit", ""))
# The backend asks the gateway for at least this prod prompt, so a release's prompt reaches the
# laptops it is installed on, and only those.
PROMPT_MIN_VERSION = prompt_min_version(SETTINGS)
NAME = SETTINGS.get("name", "AITutor")
# What students see. NAME stays: it names the install, data and mutex, which upgrades keep.
APP_NAME = "MITRA"
APP_TITLE = "MITRA: My Interactive Tutor, Runs Anywhere"
DATA = Path(
    os.environ.get("AITUTOR_DATA_DIR") or SETTINGS.get("data_dir") or local_app_data() / NAME
)
LOGS = DATA / "logs"
MODELS = DATA / "models"
# Lite: the chat model is the one in an earlier AI Tutor's Ollama, never downloaded.
EXTERNAL_CHAT_MODEL = SETTINGS.get("chat_model") == "external"

API_PORT = 8756  # 08 §3; not 8000, which development uses
OLLAMA_PORT = 11435  # not 11434, so a separately installed Ollama never collides
APP_URL = f"http://127.0.0.1:{API_PORT}/"
OLLAMA_READY_S = 60
BACKEND_READY_S = 300  # the first start on a slow laptop loads E5 and the speech models
BACKEND_STOP_S = 10  # 12 §4: how long a graceful stop may take before the backend is killed
MUTEX_NAME = f"Global\\{NAME}.Launcher"
CREATE_NO_WINDOW = 0x08000000

log = logging.getLogger("launcher")

# The online model's gateway (supabase/functions), such as
# https://<project-ref>.supabase.co/functions/v1. Public: what a laptop may do there depends on
# the token it gets for itself by registering.
GATEWAY = str(SETTINGS.get("llm_gateway", "")).rstrip("/")
# This laptop's id, computer name and token for the gateway. In the data folder, not the
# install: Setup may run without internet, so the launcher can finish registering on a later start.
ONLINE = DATA / "config" / "online.json"
ENROLL_TIMEOUT_S = 5
# How long the backend's start waits for registering in the background to finish, so that a
# laptop registered just now answers online from this start, not the next.
ENROLL_WAIT_S = 3


class LaunchError(Exception):
    """A problem the student is shown, in one sentence."""


# ---------------------------------------------------------------- paths and environment


def python_exe() -> Path:
    override = os.environ.get("AITUTOR_LAUNCHER_PYTHON")
    if override:
        return Path(override)
    # python.exe, not pythonw.exe: its output is captured into backend.stdio.log.
    return INSTALL / "python" / ("python.exe" if WINDOWS else "bin/python3")


def ollama_exe() -> Path:
    """The runtime's own, unless a lite install's launcher.json names an earlier AI Tutor's."""
    override = os.environ.get("AITUTOR_LAUNCHER_OLLAMA") or SETTINGS.get("ollama_exe")
    if override:
        return Path(override)
    return RUNTIME / "ollama" / ("ollama.exe" if WINDOWS else "ollama")


def python_path() -> dict[str, str]:
    """The version's packages, then its runtime's, for the Python processes it starts: what the
    starter put on this process's path. Nothing for a flat install, whose are in python\\."""
    if RUNTIME == APP:
        return {}
    folders = (APP / "site-packages", RUNTIME / "site-packages")
    return {"PYTHONPATH": os.pathsep.join(map(str, folders))}


def ollama_models() -> Path:
    """Always used with the Ollama that wrote it: a newer Ollama would try to upgrade the
    folder, and a lite install's, an earlier AI Tutor's in Program Files, is read-only."""
    override = os.environ.get("AITUTOR_LAUNCHER_OLLAMA_MODELS") or SETTINGS.get("ollama_models")
    return Path(override) if override else MODELS / "ollama"


def ollama_env() -> dict[str, str]:
    return {
        **os.environ,
        "OLLAMA_HOST": f"127.0.0.1:{OLLAMA_PORT}",
        "OLLAMA_MODELS": str(ollama_models()),
        # Ollama would delete blobs no manifest names yet, and lite's folder is read-only.
        "OLLAMA_NOPRUNE": "1",
        "OLLAMA_MAX_LOADED_MODELS": "1",
        "OLLAMA_NUM_PARALLEL": "1",
    }


def model_groups() -> list[models.Group]:
    """What the first start downloads: everything config/models.json lists, less the chat model
    when it is an earlier AI Tutor's (lite)."""
    return models.load_groups(APP / "config" / "models.json",
                              {"chat_model"} if EXTERNAL_CHAT_MODEL else set())


def backend_env(control_token: str | None = None) -> dict[str, str]:
    """The process settings of 02 §8, and the token for its /internal/ routes (12 §7)."""
    # The online model, once this laptop is enrolled; until then Ollama answers everything.
    token = read_online().get("token")
    return {
        **os.environ,
        **({"AITUTOR_CONTROL_TOKEN": control_token} if control_token else {}),
        **({"AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL": f"{GATEWAY}/tutor-llm",
            "AITUTOR_LLM_API_KEY": token} if GATEWAY and token else {}),
        **({"AITUTOR_BUILD_ID": BUILD_ID} if BUILD_ID else {}),
        **({"AITUTOR__PROMPTS__ONLINE__MIN_VERSION": str(PROMPT_MIN_VERSION)}
           if PROMPT_MIN_VERSION else {}),
        "PACKAGED": "true",
        "AITUTOR_PROFILE": str(APP / "profiles" / "reference-8gb.toml"),
        "AITUTOR_MODELS_DIR": str(MODELS),
        "AITUTOR_EMBEDDING_MODEL_PATH": str(MODELS / "embeddings" / "e5-small"),
        "AI_TUTOR_TTS_MODEL_DIR": str(MODELS / "tts-spicor"),
        "AITUTOR_DB_PATH": str(DATA / "data" / "user-library.db"),
        "AITUTOR_TUTOR_DB_PATH": str(DATA / "data" / "tutor.db"),
        "AITUTOR_LOG_DIR": str(LOGS),
        "WEB_DIR": str(APP / "web"),
        "BIND_HOST": "127.0.0.1",
        "BIND_PORT": str(API_PORT),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HOME": str(DATA / "cache" / "huggingface"),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",  # .pyc files ship prebuilt, matching the manifest
        "PYTHONNOUSERSITE": "1",
        **python_path(),
    }


# ---------------------------------------------------------------- logging


def read_online() -> dict[str, str]:
    """online.json, or {} when it is missing, unreadable or not what the launcher wrote."""
    try:
        online = json.loads(ONLINE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return online if isinstance(online, dict) else {}


def laptop_id() -> str | None:
    """The same id for every Windows user and every reinstall of this laptop: a SHA-256 of
    Windows' MachineGuid, so the gateway never sees an id other software also uses. It changes
    only when Windows itself is reinstalled. None when it cannot be read, as off Windows."""
    if not WINDOWS:
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            guid = str(winreg.QueryValueEx(key, "MachineGuid")[0]).strip().lower()
    except OSError as error:
        log.warning("could not read this laptop's MachineGuid: %s", error)
        return None
    if not guid:
        return None
    return hashlib.sha256(f"aitutor:{guid}".encode()).hexdigest()[:32]


def enroll() -> bool:
    """Registers this laptop for the online model (supabase/functions/tutor-enroll) and keeps
    the token it gets. True when the laptop has one.

    Nobody is asked anything: the laptop registers under its computer name and its laptop_id(),
    so every Windows user of it counts as the same laptop. It registers again when either
    changed, as from an earlier build's random id, and when the token is from another gateway
    (one moved to a new Supabase project, say), which would refuse it. Without internet nothing
    is lost: every start tries again until the laptop is registered.
    """
    online = read_online()
    install_id = laptop_id() or online.get("install_id") or secrets.token_hex(16)
    label = socket.gethostname()[:100] or "laptop"
    if (online.get("install_id") != install_id or online.get("label") != label
            or online.get("gateway") != GATEWAY):
        online = {"install_id": install_id, "label": label, "gateway": GATEWAY}
    if online.get("token") or not GATEWAY:
        return bool(online.get("token"))
    request = urllib.request.Request(
        f"{GATEWAY}/tutor-enroll",
        data=json.dumps({"install_id": online["install_id"], "label": online["label"]}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=ENROLL_TIMEOUT_S) as response:
            reply = json.load(response)
        token = reply.get("token") if isinstance(reply, dict) else None
        if not isinstance(token, str) or not token:
            raise ValueError("the reply holds no token")
        online["token"] = token
        log.info("registered for online answers as %s", online["label"])
    except urllib.error.HTTPError as error:
        log.warning("registering for online answers refused (%s)", error.code)
    except (urllib.error.URLError, OSError, ValueError) as error:
        log.info("could not register for online answers yet: %s", error)
    try:
        write_online(online)
    except OSError as error:
        # The token is lost with it, and the next start registers again.
        log.warning("could not save the online registration: %s", error)
    return "token" in online


def write_online(online: dict[str, str]) -> None:
    # Whole or not at all: check_token() writes while the start may be reading it.
    ONLINE.parent.mkdir(parents=True, exist_ok=True)
    partial = ONLINE.with_suffix(".tmp")
    partial.write_text(json.dumps(online, indent=2), encoding="utf-8")
    os.replace(partial, ONLINE)


def check_token() -> None:
    """Asks the gateway, at most once a day, whether this laptop's token still works, and
    registers again when it does not: after the gateway's database was reset, the token is
    unknown there, and the online model would refuse it forever. The new token is used from the
    next start. A laptop that was turned off on the gateway stays off: it is not registered
    again. In the background, so a slow or missing network never holds up the start."""
    online = read_online()
    token = online.get("token")
    if not GATEWAY or not token:
        return
    today = time.strftime("%Y-%m-%d")
    if online.get("token_checked") == today:
        return
    request = urllib.request.Request(
        f"{GATEWAY}/tutor-enroll", headers={"Authorization": f"Bearer {token}"}, method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=ENROLL_TIMEOUT_S):
            pass
    except urllib.error.HTTPError as error:
        if error.code == 401:
            log.warning("the gateway no longer knows this laptop's token; registering again")
            online.pop("token", None)
            write_online(online)
            enroll()
            online = read_online()
        elif error.code == 403:
            log.warning("this laptop is turned off for online answers on the gateway")
        else:
            log.info("could not check the online token (%s)", error.code)
            return
    except (urllib.error.URLError, OSError) as error:
        log.info("could not check the online token: %s", error)
        return
    online["token_checked"] = today
    write_online(online)


def set_up_online_in_background() -> threading.Thread:
    """Registers this laptop if it is not yet (enroll) and checks its token (check_token), off
    the start: without internet a DNS lookup alone can hang for 10-15 s, beyond any timeout,
    and the splash must not wait for it. Online answers are optional, so nothing that goes wrong
    here stops MITRA: Ollama answers until it works."""
    def set_up() -> None:
        try:
            enroll()
            check_token()
        except Exception:
            log.exception("setting up online answers failed; Ollama answers everything")

    thread = threading.Thread(target=set_up, name="online-setup", daemon=True)
    thread.start()
    return thread


def setup_logging() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler = logging.handlers.RotatingFileHandler(
        LOGS / "launcher.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    # The downloads have a log of their own too, the one to read after --download-models.
    downloads = logging.handlers.RotatingFileHandler(
        LOGS / "models.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    downloads.setFormatter(formatter)
    logging.getLogger("models").addHandler(downloads)


def child_log(name: str) -> BinaryIO:
    """Opens logs\\<name>, keeping the previous run's copy as <name>.1, so it never grows."""
    path = LOGS / name
    if path.exists():
        path.replace(path.with_name(name + ".1"))
    return path.open("wb")


# ---------------------------------------------------------------- Windows plumbing


class JobObject:
    """Every child joins this job; closing the job's last handle, which Windows does when the
    launcher exits for any reason, terminates them all (12 §3)."""

    def __init__(self) -> None:
        self.handle = None
        if not WINDOWS:
            return
        import ctypes
        from ctypes import wintypes

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimits),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32 = kernel32
        self.handle = kernel32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
            self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)  # 9 = ExtendedLimit
        ):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")

    def add(self, process: subprocess.Popen[bytes]) -> None:
        if self.handle is None:
            return
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        handle = self._kernel32.OpenProcess(0x0100 | 0x0001, False, process.pid)
        try:
            if not self._kernel32.AssignProcessToJobObject(self.handle, handle):
                log.warning("could not put pid %s in the job object", process.pid)
        finally:
            self._kernel32.CloseHandle(handle)

    def close(self) -> None:
        if self.handle is not None:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None


def first_instance() -> bool:
    """False when another launcher is already running on this machine."""
    if not WINDOWS:
        import fcntl

        # flock, so the lock goes with the process however it ends, a force quit included.
        DATA.mkdir(parents=True, exist_ok=True)
        handle = (DATA / "launcher.lock").open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        first_instance.lock = handle  # type: ignore[attr-defined]
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    # The handle is deliberately never closed: Windows releases the mutex when we exit.
    first_instance.mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)  # type: ignore[attr-defined]
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def show_error(message: str) -> None:
    log.error(message)
    text = f"{message}\n\nDetails are in {LOGS / 'launcher.log'}"
    if WINDOWS:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, APP_TITLE, 0x10)  # MB_ICONERROR
    else:
        print(text, file=sys.stderr)


# ---------------------------------------------------------------- readiness


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def wait_until_ready(
    url: str, timeout_s: float, process: subprocess.Popen[bytes], what: str
) -> None:
    """Polls with backoff, 100 ms doubling to 2 s (12 §4)."""
    deadline = time.monotonic() + timeout_s
    delay = 0.1
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise LaunchError(f"{what} stopped while starting (exit code {process.returncode}).")
        if answers(url):
            return
        time.sleep(delay)
        delay = min(delay * 2, 2.0)
    raise LaunchError(f"{what} did not start within {timeout_s:.0f} seconds.")


# ---------------------------------------------------------------- the browser window


def find_browser() -> Path | None:
    """Chrome, then Edge (08 §4)."""
    if not WINDOWS:
        for candidate in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ):
            if Path(candidate).is_file():
                return Path(candidate)
        return None
    roots = [os.environ.get(name) for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for relative in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        for root in roots:
            if root and (Path(root) / relative).is_file():
                return Path(root) / relative
    return None


def browser_profile() -> Path:
    return local_app_data() / NAME / "Browser"


def open_window(browser: Path | None) -> subprocess.Popen[bytes] | None:
    """Opens the app window in its own browser profile, so its lifetime is ours to watch. The
    browser stays outside the job: the launcher never kills a student's browser (12 §3)."""
    if browser is None:
        log.warning("neither Chrome nor Edge was found; opening the default browser")
        webbrowser.open(APP_URL)
        return None
    profile = browser_profile()
    profile.mkdir(parents=True, exist_ok=True)
    args = [
        str(browser),
        f"--app={APP_URL}",
        f"--user-data-dir={profile}",
        "--disable-extensions",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    log.info("opening %s", browser.name)
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def browser_still_open(profile: Path) -> bool:
    """The browser may hand our window to a process it already had open for this profile and
    exit at once, so its profile lock, not our child, says whether the window is still open."""
    if WINDOWS:
        lock = profile / "lockfile"  # held open, and deleted on close, by the running browser
        try:
            lock.unlink()
        except FileNotFoundError:
            return False
        except PermissionError:
            return True
        return False
    lock = profile / "SingletonLock"  # a symlink to "<host>-<pid>"
    try:
        pid = int(os.readlink(lock).rsplit("-", 1)[1])
        os.kill(pid, 0)
    except (OSError, ValueError, IndexError):
        return False
    return True


def stop_leftovers() -> None:
    """macOS has no job objects: a launcher that was force quit leaves Ollama, its runner and
    tutor-api running, holding the ports and gigabytes of memory. Only called with the launcher
    lock held, so nothing else running from the app folder can be another launcher's."""
    if not MACOS:
        return
    listed = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True,
                            check=False).stdout
    ours = f"{APP}/"
    leftovers = []
    for line in listed.splitlines():
        pid_text, _, command = line.strip().partition(" ")
        if ours in command and pid_text.isdigit() and int(pid_text) != os.getpid():
            leftovers.append(int(pid_text))
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in leftovers:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, sig)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and any(alive(pid) for pid in leftovers):
            time.sleep(0.5)
    if leftovers:
        log.warning("stopped %d processes an earlier run left behind: %s", len(leftovers), leftovers)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def close_window(profile: Path) -> None:
    """Closes the tutor's own browser window (its profile is ours alone), after a Quit."""
    with contextlib.suppress(OSError, ValueError, IndexError):
        os.kill(int(os.readlink(profile / "SingletonLock").rsplit("-", 1)[1]), signal.SIGTERM)


def watch_window_on_macos(window: subprocess.Popen[bytes]) -> bool:
    """macOS sends Quit, from the Dock, the menu, or at log out, as an Apple event, which only an
    event loop can answer: without one the app ignores Quit, and a force quit leaves Ollama and
    tutor-api running. So a hidden Tk window runs that loop while the browser window is watched;
    Quit stops the tutor as closing the window does, and closes the window too. Clicking the
    Dock icon opens the window again. False when Tk cannot start."""
    try:
        import tkinter as tk
    except ImportError:
        return False
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.withdraw()
    quit_asked: list[bool] = []

    def quit_app() -> None:
        quit_asked.append(True)
        root.destroy()

    def watch() -> None:
        if window.poll() is None or browser_still_open(browser_profile()):
            root.after(2000, watch)
        else:
            root.destroy()

    root.createcommand("::tk::mac::Quit", quit_app)
    root.createcommand("::tk::mac::ReopenApplication", lambda: open_window(find_browser()))
    root.after(2000, watch)
    root.mainloop()
    if quit_asked:
        log.info("quit from the Dock or the menu")
        close_window(browser_profile())
    return True


def control_window() -> bool:
    """On a Mac without Chrome or Edge the tutor opens in Safari, which cannot be watched, so a
    small window keeps it running: it reopens the tutor, and closing it or quitting the app from
    the Dock stops everything. False when Tk cannot show a window."""
    try:
        import tkinter as tk
    except ImportError:
        return False
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.title(APP_TITLE)
    root.resizable(False, False)
    frame = tk.Frame(root, padx=24, pady=18)
    frame.pack(fill="both", expand=True)
    tk.Label(frame, text=f"{APP_NAME} is running", font=("Helvetica", 15, "bold")).pack(anchor="w")
    tk.Label(frame, text="It opened in your browser. Close this window to stop it.").pack(
        anchor="w", pady=(4, 12))
    buttons = tk.Frame(frame)
    buttons.pack(anchor="e")
    tk.Button(buttons, text=f"Open {APP_NAME}", command=lambda: webbrowser.open(APP_URL)).pack(
        side="left", padx=(0, 8))
    tk.Button(buttons, text="Stop", command=root.destroy).pack(side="left")
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.createcommand("::tk::mac::Quit", root.destroy)  # Quit from the Dock or the menu
    root.createcommand("::tk::mac::ReopenApplication", lambda: webbrowser.open(APP_URL))
    root.mainloop()
    return True


def wait_for_window_to_close(window: subprocess.Popen[bytes] | None) -> None:
    if window is None:
        if MACOS and control_window():
            return
        # The default browser cannot be watched; stay up until signed out, killed or updated.
        UPDATING.wait()
        return
    if MACOS and watch_window_on_macos(window):
        return
    while window.poll() is None and not UPDATING.wait(1):  # Update now wakes it up
        pass
    while browser_still_open(browser_profile()) and not UPDATING.wait(2):
        pass


# ---------------------------------------------------------------- updates (#149)

UPDATING = threading.Event()  # Update now: run() closes the window and returns update.RESTART


def updater() -> update.Updater | None:
    """On a Windows install with version folders and a release feed; None anywhere else, so a
    Mac, a flat install and a development run do nothing new."""
    endpoint = str(SETTINGS.get("update_endpoint") or "").strip()
    if not WINDOWS or RUNTIME == APP or not endpoint:
        return None
    # Setup writes dev or prod, as CI decided from the tag's commit; an install from before
    # channels has none and stays on prod, where it always was.
    channel = str(SETTINGS.get("update_channel") or "prod").strip()
    return update.Updater(
        install=INSTALL, app=APP, runtime=RUNTIME, data=DATA, endpoint=endpoint,
        channel=channel if channel in ("dev", "prod") else "prod",
        variant="lite" if EXTERNAL_CHAT_MODEL else "online",
        install_id=laptop_id() or update.stable_id(DATA / "updates"),
        token=lambda: read_online().get("token"), models_dir=MODELS,
        skip_groups=frozenset({"chat_model"} if EXTERNAL_CHAT_MODEL else ()))


def start_updates(window: subprocess.Popen[bytes] | None) -> update.UpdateWorker | None:
    """Started once the window is open, so the models are in place: the first check is now.
    Whatever goes wrong here leaves updates off for this run, and MITRA running."""
    try:
        found = updater()
        if found is None:
            return None
        worker = update.UpdateWorker(found, ready=lambda: True,
                                     downloading=lambda: models.download_running(MODELS),
                                     on_apply=UPDATING.set)
        worker.start()
        return worker
    except Exception:
        log.exception("update.failed: updates are off for this run")
        return None


def close_for_update(window: subprocess.Popen[bytes] | None) -> None:
    """Closes the app window, which may live in a browser process that had our profile open
    already, so every process started with our profile is stopped (but not this PowerShell,
    whose own command line names the profile too). Run, and finished, before run() returns."""
    if window is not None and window.poll() is None:
        window.terminate()
    if not WINDOWS:
        close_window(browser_profile())
        return
    profile = str(browser_profile()).replace("'", "''")
    script = ("Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and "
              f"$_.CommandLine -and $_.CommandLine.Contains('--user-data-dir={profile}') }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, timeout=30, check=False, creationflags=CREATE_NO_WINDOW)


# ---------------------------------------------------------------- the stack


class Stack:
    def __init__(self) -> None:
        self.job = JobObject()
        self.running: dict[str, subprocess.Popen[bytes]] = {}
        self.stopping = threading.Event()
        # Only the backend learns it, through its environment, so no web page can stop it.
        self.control_token = secrets.token_urlsafe(32)
        # Registering for online answers, in the background (set_up_online_in_background).
        self.online_setup: threading.Thread | None = None

    def spawn(self, args: list[str], env: dict[str, str], log_name: str) -> subprocess.Popen[bytes]:
        if self.stopping.is_set():  # a child started now would miss the closed job object
            raise LaunchError(f"{APP_NAME} is closing.")
        output = child_log(log_name)
        process = subprocess.Popen(
            args,
            env=env,
            cwd=DATA,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW if WINDOWS else 0,
        )
        output.close()
        self.job.add(process)
        log.info("started %s (pid %s)", Path(args[0]).name, process.pid)
        return process

    def start_ollama(self) -> None:
        process = self.spawn([str(ollama_exe()), "serve"], ollama_env(), "ollama.log")
        self.running["ollama"] = process
        wait_until_ready(
            f"http://127.0.0.1:{OLLAMA_PORT}/api/version", OLLAMA_READY_S, process, "The tutor model"
        )

    def start_backend(self) -> None:
        if self.online_setup is not None:
            # The backend reads the token once, as it starts: give a registration under way a
            # moment to finish. Past it, the token is used from the next start.
            self.online_setup.join(ENROLL_WAIT_S)
        process = self.spawn(
            [str(python_exe()), "-m", "ai_tutor.api.serve"], backend_env(self.control_token),
            "backend.stdio.log",
        )
        self.running["backend"] = process
        wait_until_ready(f"{APP_URL}health", BACKEND_READY_S, process, APP_NAME)

    def start(self, status: Callable[[str], None]) -> None:
        for port in (OLLAMA_PORT, API_PORT):
            if port_in_use(port):
                raise LaunchError(
                    f"Another program is using port {port}. If another {APP_NAME} is open, close "
                    "it; otherwise restart the laptop. Then try again."
                )
        status("Starting the tutor model…")
        self.start_ollama()
        status("Loading your textbooks and voice…")
        self.start_backend()
        threading.Thread(target=self.supervise, name="supervise", daemon=True).start()

    def supervise(self) -> None:
        """Restarts a child that exits on its own, once each (12 §4). A second crash is left
        alone: the window shows the tutor is unavailable, and the logs say why."""
        restarted: set[str] = set()
        while not self.stopping.wait(2):
            for name, process in list(self.running.items()):
                if process.poll() is None or self.stopping.is_set():
                    continue
                log.error("%s exited unexpectedly (code %s)", name, process.returncode)
                del self.running[name]
                if name in restarted:
                    log.error("%s stopped twice; not restarting it again", name)
                    continue
                restarted.add(name)
                try:
                    self.start_ollama() if name == "ollama" else self.start_backend()
                    log.info("%s restarted", name)
                except LaunchError as error:
                    log.error("restarting %s failed: %s", name, error)

    def stop(self) -> None:
        self.stopping.set()
        backend = self.running.get("backend")
        if backend is not None and backend.poll() is None:
            self.stop_backend(backend)
        children = list(self.running.values())
        for process in reversed(children):
            if process.poll() is None:
                process.terminate()
        for process in children:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        self.job.close()  # whatever is left, such as Ollama's model runners, ends here
        log.info("stopped")

    def stop_backend(self, process: subprocess.Popen[bytes]) -> None:
        """Asks tutor-api to stop, so it closes its databases (12 §4). terminate() is
        TerminateProcess on Windows: the databases stay open and their -wal files stay behind,
        and SQLite reads a library copied in later through that stale log, as an empty one."""
        request = urllib.request.Request(
            f"{APP_URL}internal/shutdown", data=b"", method="POST",
            headers={"Authorization": f"Bearer {self.control_token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=5):
                pass
        except (urllib.error.URLError, OSError) as error:
            log.warning("tutor-api did not take the stop request (%s); stopping it by force", error)
            return
        try:
            process.wait(timeout=BACKEND_STOP_S)
        except subprocess.TimeoutExpired:
            log.warning("tutor-api did not stop within %s s; stopping it by force", BACKEND_STOP_S)
            return
        log.info("tutor-api stopped cleanly")


# ---------------------------------------------------------------- start-up window

# What the window says when a download stops, by aitutor_models' trouble. A full disk's own
# message says how much room is needed.
TROUBLE = {
    "network": "The download stopped: the internet connection dropped, or is too slow.",
    "busy": "The download server is busy.",
    "blocked": "This network refused the download, or answered with a page of its own. If the "
               "Wi-Fi needs a sign-in page, sign in in the browser first. Otherwise a school "
               "filter may block it: ask IT to allow huggingface.co, registry.ollama.ai and "
               "github.com, or use another network.",
    "broken": "A downloaded file was not the one expected, so it was deleted. If the Wi-Fi "
              "needs a sign-in page, sign in in the browser first.",
}
RETRYING = {"network": "The connection dropped.", "busy": "The server is busy."}


def explain(error: models.DownloadError) -> str:
    said = str(error) if error.trouble == "disk" else TROUBLE[error.trouble]
    return f"{said} What has arrived is kept, and Try again carries on from there."


def size(count: int) -> str:
    return f"{count / 1024**3:.1f} GB" if count >= 1024**3 else f"{count / 1024**2:.0f} MB"


def estimate_left(since: tuple[float, int] | None, report: models.Progress,
                  now: float) -> float | None:
    """Seconds still to go at the rate since `since`, a (time, bytes done) pair; None until
    five seconds of it."""
    started, done_then = since or (now, report.done)
    if now - started >= 5 and report.done > done_then:
        return (report.total - report.done) * (now - started) / (report.done - done_then)
    return None


def time_left(seconds: float) -> str:
    if seconds < 60:
        return "less than a minute left"
    if seconds < 3600:
        return f"about {seconds // 60:.0f} min left"
    return f"about {seconds // 3600:.0f} h {seconds % 3600 // 60:.0f} min left"


class Quiet:
    """The start-up window for a start without one: it only logs, or prints too for
    --download-models. Nothing cancels it, and a failed download is not retried."""

    def __init__(self, echo: bool = False) -> None:
        self.cancelled = threading.Event()
        self.echo = echo and sys.stdout is not None  # pythonw.exe has no stdout
        self.shown: tuple[int, str, int] = (-1, "", 0)

    def say(self, text: str) -> None:
        log.info("%s", text)
        if self.echo:
            print(text, flush=True)

    def status(self, text: str) -> None:
        self.say(text)

    def progress(self, report: models.Progress) -> None:
        """Prints every 5 % and every retry; aitutor_models logs each file itself."""
        step = report.done * 20 // report.total if report.total else 0
        if not self.echo or (step, report.label, report.attempt) == self.shown:
            return
        self.shown = (step, report.label, report.attempt)
        if report.checking:
            print(f"Checking {report.label}, already on this laptop", flush=True)
            return
        retry = (f" (attempt {report.attempt}: {RETRYING.get(report.trouble or '', '')})"
                 if report.trouble else "")
        print(f"{size(report.done)} of {size(report.total)} ({step * 5} %), now "
              f"{report.label}{retry}", flush=True)

    def ask_retry(self, message: str) -> bool:
        return False


class Window(Quiet):
    """The small window shown while MITRA gets ready. Just starting, it is a borderless
    box with a moving bar. When there is something to download it is an ordinary window, which
    the student can move aside or close: the bar shows how much has arrived, and Cancel, or
    closing it, keeps that for the next start. Its methods are called from the work thread and
    hand every change to Tk's."""

    WIDTH = 380

    def __init__(self, tk: object, ttk: object, root: object, downloading: bool) -> None:
        super().__init__()
        self.tk, self.root = tk, root
        self.answer: list[bool] = []
        self.answered = threading.Event()
        self.since: tuple[float, int] | None = None
        root.title(APP_TITLE)
        if downloading:
            root.protocol("WM_DELETE_WINDOW", self.cancel)
            with contextlib.suppress(tk.TclError):  # Windows only
                root.iconbitmap(str(APP / "launcher" / "aitutor.ico"))
        else:
            root.overrideredirect(True)
            root.attributes("-topmost", True)
        frame = tk.Frame(root, bg="white", padx=28, pady=22, highlightbackground="#d0d7de",
                         highlightthickness=0 if downloading else 1)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=APP_NAME, bg="white", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        self.message = tk.StringVar(value="Starting…")
        tk.Label(frame, textvariable=self.message, bg="white", font=("Segoe UI", 10),
                 wraplength=self.WIDTH, justify="left").pack(anchor="w", pady=(6, 12))
        self.bar = ttk.Progressbar(frame, mode="indeterminate", length=self.WIDTH, maximum=1000)
        self.bar.pack()
        self.bar.start(12)
        self.detail = tk.StringVar(value="")
        tk.Label(frame, textvariable=self.detail, bg="white", fg="#57606a", font=("Segoe UI", 9),
                 wraplength=self.WIDTH, justify="left").pack(anchor="w", pady=(8, 0))
        buttons = tk.Frame(frame, bg="white")
        buttons.pack(anchor="e", pady=(14, 0))
        self.retry_button = ttk.Button(buttons, text="Try again",
                                       command=lambda: self.answer_with(True))
        self.close_button = ttk.Button(buttons, text="Cancel", command=self.cancel)
        if downloading:
            self.close_button.pack(side="right")
        root.update_idletasks()
        width, height = root.winfo_reqwidth(), root.winfo_reqheight()
        root.geometry(f"+{(root.winfo_screenwidth() - width) // 2}"
                      f"+{(root.winfo_screenheight() - height) // 2}")

    def later(self, change: Callable[[], object]) -> None:
        """Runs `change` on Tk's thread. The student may have closed the window already."""
        with contextlib.suppress(RuntimeError, self.tk.TclError):
            self.root.after(0, change)

    def status(self, text: str) -> None:
        super().status(text)

        def change() -> None:
            # The download is done and the rest starts by itself: closing would only leave it
            # half started, so the window stays until the app window opens.
            self.root.protocol("WM_DELETE_WINDOW", lambda: None)
            self.close_button.pack_forget()
            self.retry_button.pack_forget()
            self.message.set(text)
            self.detail.set("")
            self.bar.configure(mode="indeterminate")
            self.bar.start(12)

        self.later(change)

    def progress(self, report: models.Progress) -> None:
        now = time.monotonic()
        if self.since is None or report.checking:
            self.since = (now, report.done)
        detail = self.describe(report, now)

        def change() -> None:
            self.message.set(f"Getting {APP_NAME} ready. The first start downloads what it "
                             "needs, once; after that it works without internet.")
            self.bar.stop()
            self.bar.configure(mode="determinate",
                               value=1000 * report.done // report.total if report.total else 0)
            self.detail.set(detail)

        self.later(change)

    def describe(self, report: models.Progress, now: float) -> str:
        if report.checking:
            return f"Checking {report.label}, already on this laptop…"
        line = f"{size(report.done)} of {size(report.total)}"
        left = estimate_left(self.since, report, now)
        if left is not None:
            line += f", {time_left(left)}"
        line += f". Now downloading {report.label}."
        if report.trouble:
            line += (f"\n{RETRYING.get(report.trouble, '')} Trying again "
                     f"({report.attempt} of {models.ATTEMPTS})…")
        return line

    def ask_retry(self, message: str) -> bool:
        self.answer.clear()
        self.answered.clear()

        def change() -> None:
            self.message.set(message)
            self.bar.stop()
            self.close_button.pack_forget()
            self.close_button.configure(text="Close")
            self.close_button.pack(side="right")
            self.retry_button.pack(side="right", padx=(0, 8))

        self.later(change)
        self.answered.wait()
        self.since = None  # the time left is measured again from the new attempt
        return bool(self.answer and self.answer[0])

    def answer_with(self, retry: bool) -> None:
        self.retry_button.pack_forget()
        self.close_button.configure(text="Cancel")
        self.answer.append(retry)
        self.answered.set()

    def cancel(self) -> None:
        self.cancelled.set()
        self.answered.set()
        self.root.destroy()


class Page(Quiet):
    """The start-up window as a page in the app's own window (aitutor_setup): what the small
    window shows, handed to the page as JSON. Try again on the page answers ask_retry; closing
    the app window cancels, as closing the small window does."""

    def __init__(self, state: setup.SetupState) -> None:
        super().__init__()
        self.state = state
        self.since: tuple[float, int] | None = None

    def status(self, text: str) -> None:
        super().status(text)
        self.state.update(state="starting", message=text, trouble=None, seconds_left=None)

    def progress(self, report: models.Progress) -> None:
        now = time.monotonic()
        if self.since is None or report.checking:
            self.since = (now, report.done)
        state = "checking" if report.checking else "retrying" if report.trouble else "downloading"
        self.state.update(
            state=state, done_bytes=report.done, total_bytes=report.total, item=report.label,
            attempt=report.attempt, attempts=models.ATTEMPTS, trouble=report.trouble,
            seconds_left=estimate_left(self.since, report, now), message=None,
        )

    def ask_retry(self, message: str) -> bool:
        self.state.retry_asked.clear()
        self.state.update(state="stopped", message=message, seconds_left=None)
        while not self.state.retry_asked.wait(0.5):
            if self.cancelled.is_set():
                return False
        self.since = None  # the time left is measured again from the new attempt
        self.state.update(state="downloading", message=None, trouble=None)
        return True


def with_splash(work: Callable[[Quiet], None], downloading: bool) -> None:
    """Runs `work` behind the start-up window, so a slow first start never looks like nothing
    happened. Without Tk, it runs `work` with a window that only logs. Raises
    aitutor_models.Cancelled when the student closed the window first."""
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError:
        work(Quiet())
        return
    try:
        root = tk.Tk()
    except tk.TclError:  # no display, as in a test run
        work(Quiet())
        return
    window = Window(tk, ttk, root, downloading)
    failure: list[BaseException] = []

    def run() -> None:
        try:
            work(window)
        except BaseException as error:  # noqa: BLE001 (reported on the main thread)
            failure.append(error)
        finally:
            window.later(root.destroy)

    threading.Thread(target=run, daemon=True).start()
    root.mainloop()
    if window.cancelled.is_set():
        raise models.Cancelled()
    if failure:
        raise failure[0]


# ---------------------------------------------------------------- the models


def get_models(ui: Quiet) -> None:
    """Downloads whatever the models folder still lacks, before anything starts: everything on
    the first start, later only a file a newer build pins differently. A download Setup started
    in the background is followed, not repeated."""
    groups = model_groups()
    with busy():
        get_models_now(ui, groups)


def get_models_now(ui: Quiet, groups: list[models.Group]) -> None:
    while True:
        try:
            models.ensure(MODELS, groups, progress=ui.progress, cancel=ui.cancelled)
            return
        except models.AlreadyRunning:
            follow_download(ui)
        except models.DownloadError as error:
            log.error("the model download stopped (%s): %s", error.trouble, error)
            if ui.ask_retry(explain(error)):
                continue
            if ui.cancelled.is_set():
                raise models.Cancelled() from error
            raise LaunchError(explain(error)) from error


def follow_download(ui: Quiet) -> None:
    """Shows how far another process's download got, such as the one Setup starts after a
    silent install, until it ends. get_models then checks what it left."""
    log.info("another process is downloading the models; following it")
    while models.download_running(MODELS):
        status = models.read_status(MODELS)
        ui.progress(models.Progress(
            done=int(status.get("done_bytes") or 0), total=int(status.get("total_bytes") or 0),
            label=str(status.get("item") or "the models"), attempt=int(status.get("attempt") or 1),
            trouble=status.get("trouble") or None,  # type: ignore[arg-type]
            checking=status.get("state") == "checking",
        ))
        if ui.cancelled.wait(1):
            raise models.Cancelled()


def get_ready(stack: Stack, ui: Quiet) -> None:
    get_models(ui)
    stack.start(ui.status)


def setup_server(state: setup.SetupState) -> setup.SetupServer | None:
    try:
        return setup.SetupServer(state, APP / "web", API_PORT)
    except OSError as error:
        log.warning("cannot serve the setup page on port %s (%s); using the small window",
                    API_PORT, error)
        return None


def get_ready_in_window(stack: Stack, browser: Path, state: setup.SetupState,
                        server: setup.SetupServer) -> subprocess.Popen[bytes] | None:
    """The first start, in the app window: it opens at once on the page that shows the download,
    and becomes the app when the tutor has started, so the student never sees a second window.
    Closing it cancels the download, as closing the small window does; what arrived is kept."""
    page = Page(state)
    server.start()
    window = open_window(browser)
    failure: list[BaseException] = []

    def work() -> None:
        try:
            get_models(page)
            page.status(f"Starting {APP_NAME}…")
            server.stop()  # tutor-api takes the address; the page waits for its /health
            stack.start(page.status)
        except BaseException as error:  # noqa: BLE001 (raised again on the main thread)
            failure.append(error)

    worker = threading.Thread(target=work, name="get-ready", daemon=True)
    worker.start()
    profile = browser_profile()
    while worker.is_alive():
        worker.join(1)
        if (not page.cancelled.is_set() and window is not None and window.poll() is not None
                and not browser_still_open(profile)):
            log.info("the window closed before the AI Tutor was ready")
            page.cancelled.set()
    server.stop()
    if page.cancelled.is_set():
        raise models.Cancelled()
    if failure:
        raise failure[0]
    return window


# ---------------------------------------------------------------- commands


def run(no_browser: bool) -> int:
    setup_logging()
    log.info("launcher starting from %s", APP)
    browser = find_browser()
    first = first_instance()
    if first:
        stop_leftovers()
    if not first or answers(f"{APP_URL}health"):
        log.info("already running; opening another window")
        if not no_browser:
            open_window(browser)
        return 0
    stack, worker = Stack(), None
    # Registers the laptop if it is not yet, and checks its token once a day, while the splash
    # shows: a network with no internet must not hold up the start.
    stack.online_setup = set_up_online_in_background()
    # Ctrl+C or a polite kill still stops the children; on Windows the job object covers the rest.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        if no_browser:
            get_ready(stack, Quiet())
            log.info("ready at %s; --no-browser, so running until stopped", APP_URL)
            report_healthy()
            threading.Event().wait()
        downloading = bool(models.pending(MODELS, model_groups()))
        state = setup.SetupState()
        server = setup_server(state) if downloading and browser is not None else None
        if server is not None:
            window = get_ready_in_window(stack, browser, state, server)
        else:
            with_splash(lambda ui: get_ready(stack, ui), downloading)
            window = open_window(browser)
        report_healthy()
        worker = start_updates(window)
        wait_for_window_to_close(window)
        if UPDATING.is_set():
            close_for_update(window)
            log.info("window closed for the new version; the starter opens it")
            return update.RESTART
        log.info("window closed")
        return 0
    except models.Cancelled:
        log.info("closed before the AI Tutor was ready; what downloaded is kept for next time")
        return 0
    except LaunchError as error:
        show_error(str(error))
        return 1
    except Exception as error:
        log.exception("launcher failed")
        show_error(f"{APP_NAME} could not start ({type(error).__name__}).")
        return 1
    finally:
        if worker is not None:
            worker.stop()
        stack.stop()


@contextlib.contextmanager
def busy() -> Iterator[None]:
    """While the models download, or a failed download waits for Try again: a starter trying
    this version (#149) does not count the time against its wait for the version's health."""
    marker = os.environ.get("AITUTOR_HEALTH_FILE")
    done = threading.Event()

    def beat() -> None:
        while True:
            with contextlib.suppress(OSError):
                Path(f"{marker}.busy").touch()
            if done.wait(10):  # the starter counts a beat as fresh for 30 s
                return

    if marker:
        threading.Thread(target=beat, name="busy", daemon=True).start()
    try:
        yield
    finally:
        done.set()


def report_healthy() -> None:
    """Tells the starter this version works, once its backend answers and the window is open:
    a version it is trying (#149) then becomes the one it opens."""
    marker = os.environ.get("AITUTOR_HEALTH_FILE")
    if marker:
        try:
            Path(marker).write_text(time.strftime("%Y-%m-%d %H:%M:%S\n"), encoding="utf-8")
        except OSError as error:
            log.warning("could not tell the starter this version is healthy: %s", error)


def download_models() -> int:
    """`--download-models`: fetches and checks every model now, with no window, for a script,
    or for Setup to run in the background after a silent install. Safe to run again: whatever
    is in place is kept. The exit code says how it went (aitutor_models.EXIT_CODES)."""
    setup_logging()
    console = Quiet(echo=True)
    try:
        fetched = models.ensure(MODELS, model_groups(), progress=console.progress)
    except models.AlreadyRunning:
        console.say("Another download into this models folder is running; it will finish it.")
        return models.EXIT_ALREADY_RUNNING
    except models.DownloadError as error:
        log.error("the model download stopped (%s): %s", error.trouble, error)
        console.say(f"{explain(error)}\n({error})")
        return models.EXIT_CODES[error.trouble]
    except KeyboardInterrupt:
        console.say("Stopped. What has arrived is kept, and the next run carries on from there.")
        return 130
    downloaded = f", {size(fetched)} downloaded" if fetched else ""
    console.say(f"Every model is in place and verified in {MODELS}{downloaded}.")
    return 0


CHECK_IMPORTS = """
import sqlite3, sqlite_vec
connection = sqlite3.connect(":memory:")
connection.enable_load_extension(True)
sqlite_vec.load(connection)
print("sqlite-vec", connection.execute("select vec_version()").fetchone()[0])
import tokenizers, sherpa_onnx, onnxruntime, piper, pymupdf, fastapi, uvicorn
print("tokenizers", tokenizers.__version__, "onnxruntime", onnxruntime.__version__)
import ai_tutor.api.main, ai_tutor.api.serve
print("ai_tutor imports")
"""


def check(with_models: bool) -> int:
    """Proves an installed copy can run, without starting it, so a broken install never gets a
    shortcut that fails in front of a student. The models are not part of it, since they
    download on the first start; `--models` checks them too."""
    setup_logging()
    problems: list[str] = []
    expected = json.loads((APP / "config" / "expected-files.json").read_text(encoding="utf-8"))
    for relative in expected:  # relative to the install
        if not (INSTALL / relative).is_file():
            problems.append(f"missing {relative}")
    done = subprocess.run(
        [str(python_exe()), "-c", CHECK_IMPORTS], env=backend_env(), capture_output=True,
        text=True, timeout=600, check=False, creationflags=CREATE_NO_WINDOW if WINDOWS else 0,
    )
    log.info("check imports: %s %s", done.stdout.strip(), done.stderr.strip()[-2000:])
    if done.returncode != 0:
        problems.append("the bundled Python cannot load its libraries: "
                        + (done.stderr.strip().splitlines() or ["no output"])[-1])
    # Lite's chat model is an earlier AI Tutor's, so it must be there at install already.
    problems += check_ollama(with_chat_model=with_models or EXTERNAL_CHAT_MODEL)
    if with_models:
        missing = models.pending(MODELS, model_groups())
        if missing:
            problems.append(f"{len(missing)} model files are not in place, such as {missing[0]}; "
                            "run --download-models")
    for problem in problems:
        log.error("check failed: %s", problem)
    print("\n".join(problems) or "ok")
    return 1 if problems else 0


def check_ollama(with_chat_model: bool) -> list[str]:
    """The Ollama this install uses runs, and its model folder holds the profile's chat model."""
    executable = ollama_exe()
    if not executable.is_file():
        return [f"Ollama is missing: {executable}"]
    version = subprocess.run(
        [str(executable), "--version"], env=ollama_env(), capture_output=True, text=True,
        timeout=60, check=False, creationflags=CREATE_NO_WINDOW if WINDOWS else 0,
    )
    log.info("check ollama %s: %s", executable, (version.stdout + version.stderr).strip())
    if version.returncode != 0:
        return [f"Ollama does not run: {executable}"]
    if not with_chat_model:
        return []
    profile = tomllib.loads((APP / "profiles" / "reference-8gb.toml").read_text(encoding="utf-8"))
    chat_model = profile["chat_model"]
    name, _, tag = chat_model.get("fallback", chat_model)["model"].partition(":")
    store = ollama_models()
    manifests = (store / "manifests" / "registry.ollama.ai" / "library" / name / (tag or "latest"),
                 store / "manifests-v2" / "ollama.com" / "library" / name / (tag or "latest"))
    if not any(path.exists() for path in manifests):
        return [f"the chat model {name}:{tag} is not in {store}"]
    log.info("check ollama: %s:%s found in %s", name, tag, store)
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=f"Starts {APP_NAME}.")
    parser.add_argument("--check", action="store_true", help="verify the install and exit")
    parser.add_argument("--models", action="store_true",
                        help="with --check, also verify that the downloaded models are in place")
    parser.add_argument("--download-models", action="store_true",
                        help="download and verify the models now, without a window, and exit; "
                             "the exit code says how it went")
    parser.add_argument("--no-browser", action="store_true",
                        help="start the tutor without a window or splash, for support and tests")
    parser.add_argument("--enroll", action="store_true",
                        help="register this laptop for the online model, then exit")
    args = parser.parse_args()
    if args.enroll:
        setup_logging()
        try:
            enroll()
        except Exception:
            log.exception("registering for online answers failed")
        return 0  # without internet now, the launcher registers on a later start
    if args.download_models:
        return download_models()
    return check(args.models) if args.check else run(args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
