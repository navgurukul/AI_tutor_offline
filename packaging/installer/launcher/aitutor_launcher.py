"""Starts the AI Tutor on a student's laptop: Ollama, then tutor-api, then the app window.

Interim launcher for test builds, until AITutor.exe (12) replaces it. It runs on the bundled
Python as `pythonw.exe aitutor_launcher.py`, so no console window appears, and uses only the
standard library. What it keeps from 12:

- One instance per machine (a named mutex). A second start only opens another window.
- Every process it starts runs in a Windows Job Object that is closed when the launcher exits,
  however it exits, so Ollama and the backend never outlive it.
- Closing the app window stops everything and gives the memory back (8 GB laptops).

`--check` proves an installed copy works without starting it; the installer runs it.

Paths come from where this file is installed (<app>\\launcher\\), and from
<app>\\config\\launcher.json, which Setup writes: the install's name, its data folder, and which
Ollama and model folder to use. A lite install points those at the Ollama and models an earlier
AI Tutor (the POC) installed, instead of its own copies. For a smoke test outside Windows,
AITUTOR_LAUNCHER_PYTHON, AITUTOR_LAUNCHER_OLLAMA, AITUTOR_LAUNCHER_OLLAMA_MODELS and
AITUTOR_DATA_DIR replace the bundled Python, Ollama, model folder and data folder.
"""

from __future__ import annotations

import argparse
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
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

WINDOWS = sys.platform == "win32"
APP = Path(__file__).resolve().parents[1]


def read_config(name: str) -> dict[str, str]:
    try:
        return json.loads((APP / "config" / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


SETTINGS = read_config("launcher.json")
# The commit the payload was built from, such as e612ab0. tutor-api adds it to the version the
# UI shows, so a tester can say which build they used.
BUILD_ID = str(read_config("build.json").get("commit", ""))
NAME = SETTINGS.get("name", "AITutor")
DATA = Path(
    os.environ.get("AITUTOR_DATA_DIR")
    or SETTINGS.get("data_dir")
    or Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "AITutor"
)
LOGS = DATA / "logs"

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
# This laptop's id, name and token for the gateway. In the data folder, not the install: Setup
# may run without internet, so the launcher can finish registering on a later start.
ONLINE = DATA / "config" / "online.json"
ENROLL_TIMEOUT_S = 5


class LaunchError(Exception):
    """A problem the student is shown, in one sentence."""


# ---------------------------------------------------------------- paths and environment


def python_exe() -> Path:
    override = os.environ.get("AITUTOR_LAUNCHER_PYTHON")
    if override:
        return Path(override)
    # python.exe, not pythonw.exe: its output is captured into backend.stdio.log.
    return APP / "python" / ("python.exe" if WINDOWS else "bin/python3")


def ollama_exe() -> Path:
    override = os.environ.get("AITUTOR_LAUNCHER_OLLAMA") or SETTINGS.get("ollama_exe")
    if override:
        return Path(override)
    return APP / "ollama" / ("ollama.exe" if WINDOWS else "ollama")


def ollama_models() -> Path:
    """Always used with the Ollama that wrote it: a newer Ollama would try to upgrade the
    folder, and it is read-only in Program Files."""
    override = os.environ.get("AITUTOR_LAUNCHER_OLLAMA_MODELS") or SETTINGS.get("ollama_models")
    return Path(override) if override else APP / "models" / "ollama"


def ollama_env() -> dict[str, str]:
    return {
        **os.environ,
        "OLLAMA_HOST": f"127.0.0.1:{OLLAMA_PORT}",
        "OLLAMA_MODELS": str(ollama_models()),
        "OLLAMA_NOPRUNE": "1",  # the models folder is read-only to students
        "OLLAMA_MAX_LOADED_MODELS": "1",
        "OLLAMA_NUM_PARALLEL": "1",
    }


def backend_env(control_token: str | None = None) -> dict[str, str]:
    """The process settings of 02 §8, and the token for its /internal/ routes (12 §7)."""
    models = APP / "models"
    # The online model, once this laptop is enrolled; until then Ollama answers everything.
    token = read_online().get("token")
    return {
        **os.environ,
        **({"AITUTOR_CONTROL_TOKEN": control_token} if control_token else {}),
        **({"AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL": f"{GATEWAY}/tutor-llm",
            "AITUTOR_LLM_API_KEY": token} if GATEWAY and token else {}),
        **({"AITUTOR_BUILD_ID": BUILD_ID} if BUILD_ID else {}),
        "PACKAGED": "true",
        "AITUTOR_PROFILE": str(APP / "profiles" / "reference-8gb.toml"),
        "AITUTOR_MODELS_DIR": str(models),
        "AITUTOR_EMBEDDING_MODEL_PATH": str(models / "embeddings" / "e5-small"),
        "AI_TUTOR_TTS_MODEL_DIR": str(models / "tts"),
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
        "PYTHONDONTWRITEBYTECODE": "1",  # the app folder is read-only; .pyc files ship prebuilt
        "PYTHONNOUSERSITE": "1",
    }


# ---------------------------------------------------------------- logging


def read_online() -> dict[str, str]:
    try:
        return json.loads(ONLINE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def enroll(laptop_name: str | None = None) -> bool:
    """Registers this laptop for the online model (supabase/functions/tutor-enroll) and keeps
    the token it gets. True when the laptop has one.

    Setup passes the name typed for the laptop, which replaces any earlier token; the computer's
    name stands in for it. Without internet nothing is lost: every start tries again until the
    laptop is registered.
    """
    online = read_online()
    if laptop_name:
        online = {**online, "label": laptop_name}
        online.pop("token", None)
    if online.get("token") or not GATEWAY:
        return bool(online.get("token"))
    online.setdefault("install_id", secrets.token_hex(16))
    online.setdefault("label", socket.gethostname()[:100])
    request = urllib.request.Request(
        f"{GATEWAY}/tutor-enroll",
        data=json.dumps({"install_id": online["install_id"], "label": online["label"]}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=ENROLL_TIMEOUT_S) as response:
            online["token"] = json.load(response)["token"]
        log.info("registered for online answers as %s", online["label"])
    except urllib.error.HTTPError as error:
        log.warning("registering for online answers refused (%s)", error.code)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
        log.info("could not register for online answers yet: %s", error)
    ONLINE.parent.mkdir(parents=True, exist_ok=True)
    ONLINE.write_text(json.dumps(online, indent=2), encoding="utf-8")
    return "token" in online


def setup_logging() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        LOGS / "launcher.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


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

        ctypes.windll.user32.MessageBoxW(None, text, "AI Tutor", 0x10)  # MB_ICONERROR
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
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / "Library" / "Application Support"
    return base / NAME / "Browser"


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


def wait_for_window_to_close(window: subprocess.Popen[bytes] | None) -> None:
    if window is None:
        # The default browser cannot be watched; stay up until signed out or killed.
        threading.Event().wait()
    window.wait()
    while browser_still_open(browser_profile()):
        time.sleep(2)


# ---------------------------------------------------------------- the stack


class Stack:
    def __init__(self) -> None:
        self.job = JobObject()
        self.running: dict[str, subprocess.Popen[bytes]] = {}
        self.stopping = threading.Event()
        # Only the backend learns it, through its environment, so no web page can stop it.
        self.control_token = secrets.token_urlsafe(32)

    def spawn(self, args: list[str], env: dict[str, str], log_name: str) -> subprocess.Popen[bytes]:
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
        process = self.spawn(
            [str(python_exe()), "-m", "ai_tutor.api.serve"], backend_env(self.control_token),
            "backend.stdio.log",
        )
        self.running["backend"] = process
        wait_until_ready(f"{APP_URL}health", BACKEND_READY_S, process, "The AI Tutor")

    def start(self, status: Callable[[str], None]) -> None:
        for port in (OLLAMA_PORT, API_PORT):
            if port_in_use(port):
                raise LaunchError(
                    f"Another program is using port {port}. If another AI Tutor is open, close "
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


def with_splash(work: Callable[[Callable[[str], None]], None]) -> None:
    """Runs `work` behind a small "Starting…" window, so a slow first start never looks like
    nothing happened. Without Tk it simply runs `work`."""
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError:
        work(lambda text: log.info("status: %s", text))
        return
    try:
        root = tk.Tk()
    except tk.TclError:  # no display, as in a test run
        work(lambda text: log.info("status: %s", text))
        return
    root.title("AI Tutor")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    frame = tk.Frame(root, bg="white", padx=28, pady=22, highlightthickness=1,
                     highlightbackground="#d0d7de")
    frame.pack(fill="both", expand=True)
    tk.Label(frame, text="AI Tutor", bg="white", font=("Segoe UI", 16, "bold")).pack(anchor="w")
    message = tk.StringVar(value="Starting…")
    tk.Label(frame, textvariable=message, bg="white", font=("Segoe UI", 10)).pack(
        anchor="w", pady=(6, 12))
    bar = ttk.Progressbar(frame, mode="indeterminate", length=320)
    bar.pack()
    bar.start(12)
    root.update_idletasks()
    width, height = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - width) // 2}"
                  f"+{(root.winfo_screenheight() - height) // 2}")

    failure: list[BaseException] = []

    def run() -> None:
        try:
            work(lambda text: root.after(0, message.set, text))
        except BaseException as error:  # noqa: BLE001 (reported on the main thread)
            failure.append(error)
        finally:
            root.after(0, root.destroy)

    threading.Thread(target=run, daemon=True).start()
    root.mainloop()
    if failure:
        raise failure[0]


# ---------------------------------------------------------------- commands


def run(no_browser: bool) -> int:
    setup_logging()
    log.info("launcher starting from %s", APP)
    browser = find_browser()
    if not first_instance() or answers(f"{APP_URL}health"):
        log.info("already running; opening another window")
        if not no_browser:
            open_window(browser)
        return 0
    enroll()  # only calls the gateway while the laptop is not yet registered
    stack = Stack()
    # Ctrl+C or a polite kill still stops the children; on Windows the job object covers the rest.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        if no_browser:
            stack.start(lambda text: log.info("status: %s", text))
            log.info("ready at %s; --no-browser, so running until stopped", APP_URL)
            threading.Event().wait()
        with_splash(stack.start)
        window = open_window(browser)
        wait_for_window_to_close(window)
        log.info("window closed")
        return 0
    except LaunchError as error:
        show_error(str(error))
        return 1
    except Exception as error:
        log.exception("launcher failed")
        show_error(f"The AI Tutor could not start ({type(error).__name__}).")
        return 1
    finally:
        stack.stop()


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


def check() -> int:
    """Proves an installed copy can run, without starting it. The installer stops on failure,
    so a broken install never gets a shortcut that fails in front of a student."""
    setup_logging()
    problems: list[str] = []
    expected = json.loads((APP / "config" / "expected-files.json").read_text(encoding="utf-8"))
    for relative in expected:
        if not (APP / relative).is_file():
            problems.append(f"missing {relative}")
    done = subprocess.run(
        [str(python_exe()), "-c", CHECK_IMPORTS], env=backend_env(), capture_output=True,
        text=True, timeout=600, check=False, creationflags=CREATE_NO_WINDOW if WINDOWS else 0,
    )
    log.info("check imports: %s %s", done.stdout.strip(), done.stderr.strip()[-2000:])
    if done.returncode != 0:
        problems.append("the bundled Python cannot load its libraries: "
                        + (done.stderr.strip().splitlines() or ["no output"])[-1])
    problems += check_ollama()
    for problem in problems:
        log.error("check failed: %s", problem)
    print("\n".join(problems) or "ok")
    return 1 if problems else 0


def check_ollama() -> list[str]:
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
    profile = tomllib.loads((APP / "profiles" / "reference-8gb.toml").read_text(encoding="utf-8"))
    chat_model = profile["chat_model"]
    name, _, tag = chat_model.get("fallback", chat_model)["model"].partition(":")
    models = ollama_models()
    manifests = (models / "manifests" / "registry.ollama.ai" / "library" / name / (tag or "latest"),
                 models / "manifests-v2" / "ollama.com" / "library" / name / (tag or "latest"))
    if not any(path.exists() for path in manifests):
        return [f"the chat model {name}:{tag} is not in {models}"]
    log.info("check ollama: %s:%s found in %s", name, tag, models)
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Starts the AI Tutor.")
    parser.add_argument("--check", action="store_true", help="verify the install and exit")
    parser.add_argument("--no-browser", action="store_true",
                        help="start the tutor without a window or splash, for support and tests")
    parser.add_argument("--enroll", metavar="LAPTOP_NAME",
                        help="register this laptop for the online model, then exit")
    args = parser.parse_args()
    if args.enroll:
        setup_logging()
        enroll(args.enroll.strip())
        return 0  # without internet now, the launcher registers on a later start
    return check() if args.check else run(args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
