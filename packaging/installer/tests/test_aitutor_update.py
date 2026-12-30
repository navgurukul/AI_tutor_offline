"""The updater client (#149 step 3, launcher/aitutor_update.py), against a local HTTP server that
serves the release feed, a signed app package and its model, with a throwaway signing key."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import logging
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_models as models
import aitutor_update as update

KEY = Ed25519PrivateKey.generate()
MODEL = b"the new version's voice model" * 1000
OLD = {"app": "app-1.0.0", "runtime": "runtime-aaa111"}
NEXT = {"app": "app-1.1.0", "runtime": "runtime-aaa111", "tries": 0}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Feed:
    """What the server answers, and what it was asked."""

    def __init__(self) -> None:
        self.status = 200
        self.contract = 1
        self.release: dict = {}
        self.signed_text: str | None = None  # signs other text than it sends: a bad signature
        self.package = b""
        self.zip_path = "/app.zip"  # where the feed says the package is
        self.requests: list[tuple[str, dict, dict]] = []  # path, query, headers
        self.ranges: list[str | None] = []


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        feed: Feed = self.server.feed  # type: ignore[attr-defined]
        path, _, query = self.path.partition("?")
        feed.requests.append((path, dict(urllib.parse.parse_qsl(query, keep_blank_values=True)),
                              dict(self.headers)))
        if path == "/feed":
            if feed.status == 204:
                self.send_response(204)
                self.end_headers()
                return
            text = json.dumps(feed.release)
            body = json.dumps({
                "manifest_contract": feed.contract, "release_json": text,
                "signature": base64.b64encode(
                    KEY.sign((feed.signed_text or text).encode())).decode(),
                "url": f"http://127.0.0.1:{self.server.server_address[1]}{feed.zip_path}",
            }).encode()
            self.send(200, body, "application/json")
        elif path in ("/moved-feed", "/moved.zip"):
            self.send_response(302)
            self.send_header("Location", "/feed" if path == "/moved-feed" else "/app.zip")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/app.zip":
            requested = self.headers.get("Range")
            feed.ranges.append(requested)
            start = int(requested.removeprefix("bytes=").split("-")[0]) if requested else 0
            if start:
                self.send_response(206)
                self.send_header("Content-Range",
                                 f"bytes {start}-{len(feed.package) - 1}/{len(feed.package)}")
                self.send_header("Content-Length", str(len(feed.package) - start))
                self.end_headers()
                self.wfile.write(feed.package[start:])
            else:
                self.send(200, feed.package, "application/zip")
        elif path == "/model.bin":
            self.send(200, MODEL, "application/octet-stream")
        else:
            self.send(404, b"", "text/plain")

    def send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


def package(base: str, version: str = "1.1.0", runtime_id: str = "aaa111",
            extra: dict[str, bytes] | None = None, unlisted: dict[str, bytes] | None = None,
            missing: tuple[str, ...] = (), link: str | None = None) -> bytes:
    """The app zip CI makes: its files, and manifest.json listing each with its SHA-256."""
    models_json = {"groups": [{"id": "tts", "label": "the voice", "writes": [], "files": [{
        "url": f"{base}/model.bin", "dest": "tts/new.onnx", "size": len(MODEL),
        "sha256": sha(MODEL)}]}]}
    files = {
        "config/app.json": json.dumps({"version": version, "runtime_id": runtime_id}).encode(),
        "config/models.json": json.dumps(models_json).encode(),
        "launcher/aitutor_launcher.py": b"print('the new launcher')\n",
        "web/index.html": b"<html></html>",
        **(extra or {}),
    }
    listed = {name: sha(data) for name, data in files.items()}
    listed.update({name: "0" * 64 for name in missing})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"files": listed}))
        for name, data in {**files, **(unlisted or {})}.items():
            archive.writestr(name, data)
        if link:
            info = zipfile.ZipInfo(link)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "/etc/passwd")
    return out.getvalue()


def release_for(data: bytes, **changes: object) -> dict:
    return {"version": "1.1.0", "platform": "windows", "variant": "online",
            "runtime_id": "aaa111", "sha256": sha(data), "size_bytes": len(data),
            "min_supported_version": "1.0.0", **changes}


def tree(folder: Path) -> dict[str, str]:
    return {str(path.relative_to(folder)): sha(path.read_bytes())
            for path in sorted(folder.rglob("*")) if path.is_file()}


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(models, "BACKOFF_S", (0, 0, 0, 0))
    monkeypatch.setattr(models, "OPENER", models.build_opener(urllib.request.ProxyHandler({})))
    monkeypatch.setattr(update, "FEED_OPENER",
                        update.feed_opener(urllib.request.ProxyHandler({})))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.feed = feed = Feed()  # type: ignore[attr-defined]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    feed.package = package(base)
    feed.release = release_for(feed.package)

    install, data = tmp_path / "install", tmp_path / "data"
    app = install / "app-1.0.0"
    (app / "config").mkdir(parents=True)
    (app / "config" / "app.json").write_text('{"version": "1.0.0", "runtime_id": "aaa111"}')
    raw = KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    (app / "config" / "release_key.json").write_text(
        json.dumps({"ed25519_public_key": base64.b64encode(raw).decode()}))
    (app / "launcher").mkdir()
    (app / "launcher" / "aitutor_launcher.py").write_text("print('the running launcher')\n")
    (install / "runtime-aaa111" / "site-packages").mkdir(parents=True)
    (install / "current.json").write_text(json.dumps({"current": OLD}))
    (data / "updates").mkdir(parents=True)
    updater = update.Updater(
        install=install, app=app, runtime=install / "runtime-aaa111", data=data,
        endpoint=f"{base}/feed", variant="online", install_id="laptop-1",
        token=lambda: "gateway-token", models_dir=data / "models")
    yield updater, feed, base
    httpd.shutdown()
    httpd.server_close()


def current(updater: update.Updater) -> dict:
    return json.loads((updater.install / "current.json").read_text())


def status(updater: update.Updater) -> dict:
    return json.loads((updater.updates / "status.json").read_text())


def test_a_newer_signed_version_is_downloaded_unpacked_and_staged(site, caplog) -> None:
    updater, feed, base = site
    (updater.updates / "bad.json").write_text('{"apps": ["app-0.9.0"]}')
    running = tree(updater.app)
    caplog.set_level(logging.INFO, logger="launcher")

    assert updater.check() == "staged"

    new = updater.install / "app-1.1.0"
    assert (new / "launcher" / "aitutor_launcher.py").read_bytes() == b"print('the new launcher')\n"
    assert (updater.data / "models" / "tts" / "new.onnx").read_bytes() == MODEL
    assert current(updater) == {"current": OLD, "next": NEXT}
    assert status(updater)["state"] == "ready" and status(updater)["version"] == "1.1.0"
    assert tree(updater.app) == running  # the running version is never touched
    assert not (updater.install / "app-1.1.0.partial").exists()
    assert not (updater.updates / "download").exists()
    path, query, headers = feed.requests[0]
    assert path == "/feed" and query == {
        "install_id": "laptop-1", "version": "1.0.0", "platform": "windows",
        "variant": "online", "channel": "prod", "runtimes": "aaa111", "skip": "0.9.0"}
    assert headers["Authorization"] == "Bearer gateway-token"
    for event in ("update.available 1.1.0", "update.downloaded 1.1.0", "update.staged app-1.1.0"):
        assert event in caplog.text


def damage(updater: update.Updater, feed: Feed, base: str, case: str) -> None:
    if case == "bad signature":
        feed.signed_text = json.dumps({**feed.release, "sha256": "f" * 64})
    elif case == "no key file":
        (updater.app / "config" / "release_key.json").unlink()
    elif case == "wrong sha256":
        feed.release["sha256"] = sha(b"another zip")
    elif case in ("..", "absolute path", "link", "missing file", "extra file"):
        feed.package = package(base, **{
            "..": {"unlisted": {"../outside.txt": b"x"}},
            "absolute path": {"unlisted": {"/outside.txt": b"x"}},
            "link": {"link": "config/key-link"},
            "missing file": {"missing": ("web/app.js",)},
            "extra file": {"unlisted": {"web/extra.js": b"x"}}}[case])
        feed.release = release_for(feed.package)
    elif case == "unknown contract":
        feed.contract = 2
    elif case == "below min_supported":
        feed.release["min_supported_version"] = "1.0.5"
    elif case == "in bad.json":
        (updater.updates / "bad.json").write_text('{"apps": ["app-1.1.0"]}')
    elif case == "runtime not installed":
        feed.release["runtime_id"] = "bbb222"
    elif case == "no update":
        feed.status = 204
    elif case == "another variant":
        feed.release["variant"] = "lite"


@pytest.mark.parametrize(("case", "outcome", "logged"), [
    ("bad signature", "failed", "signature is not valid"),
    ("no key file", "refused", "updates are refused"),
    ("another variant", "refused", "the release is for windows lite"),
    ("wrong sha256", "failed", "SHA-256"),
    ("..", "failed", "unsafe path"),
    ("absolute path", "failed", "unsafe path"),
    ("link", "failed", "a link"),
    ("missing file", "failed", "missing ['web/app.js']"),
    ("extra file", "failed", "extra ['web/extra.js']"),
    ("unknown contract", "skip", "update.unknown_contract"),
    ("below min_supported", "skip", "below 1.0.5"),
    ("in bad.json", "skip", "failed here before"),
    ("runtime not installed", "skip", "update.needs_runtime"),
    ("no update", "skip", "no update for this laptop"),
])
def test_nothing_is_unpacked_or_staged_unless_every_check_holds(
        site, caplog, case: str, outcome: str, logged: str) -> None:
    updater, feed, base = site
    damage(updater, feed, base, case)
    caplog.set_level(logging.INFO, logger="launcher")
    now = [1000.0]
    worker = update.UpdateWorker(updater, ready=lambda: True, downloading=lambda: False,
                                 on_apply=lambda: pytest.fail("applied"), clock=lambda: now[0])

    assert worker.step() is False

    assert logged in caplog.text
    assert worker.due - now[0] == (update.AFTER_FAILURE_S if outcome == "failed"
                                   else update.EVERY_S)
    assert status(updater)["state"] == ("idle" if outcome == "skip" else "failed")
    assert current(updater) == {"current": OLD}
    assert sorted(path.name for path in updater.install.iterdir()) == [
        "app-1.0.0", "current.json", "runtime-aaa111"]
    assert not (updater.install.parent / "outside.txt").exists()
    assert not (updater.data / "models").exists()


def test_an_interrupted_download_resumes(site) -> None:
    updater, feed, _ = site
    half = len(feed.package) // 2
    (updater.updates / "download").mkdir()
    (updater.updates / "download" / "app-1.1.0.zip.part").write_bytes(feed.package[:half])

    assert updater.check() == "staged"

    assert feed.ranges == [f"bytes={half}-"]
    assert current(updater)["next"] == NEXT


def test_a_staged_version_is_not_checked_again_and_stays_ready(site) -> None:
    updater, feed, _ = site
    assert updater.check() == "staged"
    assert updater.check() == "skip"
    assert len([request for request in feed.requests if request[0] == "/feed"]) == 1
    assert status(updater)["state"] == "ready"  # the banner stays


def test_a_file_that_fails_its_manifest_hash_leaves_no_partial_folder(site) -> None:
    updater, feed, base = site
    zipped = io.BytesIO(package(base))
    with zipfile.ZipFile(zipped) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    files["web/index.html"] = b"<html>changed after the manifest</html>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    feed.package = out.getvalue()
    feed.release = release_for(feed.package)

    assert updater.check() == "failed"

    assert "web/index.html does not match" in status(updater)["error"]
    assert sorted(path.name for path in updater.install.iterdir()) == [
        "app-1.0.0", "current.json", "runtime-aaa111"]


def test_a_version_on_trial_does_not_check(site) -> None:
    updater, feed, _ = site
    (updater.install / "current.json").write_text(json.dumps({
        "current": {"app": "app-0.9.0", "runtime": "runtime-aaa111"},
        "next": {**OLD, "tries": 1}}))
    assert updater.check() == "skip"
    assert not feed.requests


@pytest.mark.parametrize("ready", [True, False])
def test_update_now_applies_only_a_ready_version(site, ready: bool) -> None:
    updater, _, _ = site
    updater.status("ready" if ready else "failed", "1.1.0")
    (updater.updates / "apply.json").write_text('{"requested_at": "2026-12-30T10:00:00Z"}')
    applied = []
    worker = update.UpdateWorker(updater, ready=lambda: False, downloading=lambda: False,
                                 on_apply=lambda: applied.append(True))

    assert worker.step() is ready

    assert applied == ([True] if ready else [])
    assert not (updater.updates / "apply.json").exists()


def test_the_schedule_waits_for_the_window_and_any_model_download(site, monkeypatch) -> None:
    updater, _, _ = site
    now, ready, downloading, outcomes = [0.0], [False], [False], ["skip", "failed", "staged"]
    checks: list[float] = []

    def check() -> str:
        checks.append(now[0])
        return outcomes.pop(0)

    monkeypatch.setattr(updater, "check", check)
    worker = update.UpdateWorker(updater, ready=lambda: ready[0],
                                 downloading=lambda: downloading[0], on_apply=lambda: None,
                                 clock=lambda: now[0])

    def at(seconds: float) -> None:
        now[0] = seconds
        worker.step()

    at(100)  # the window is not open yet
    ready[0], downloading[0] = True, True
    at(200)  # open, but a model download runs
    downloading[0] = False
    at(300)  # the first check
    at(300 + update.EVERY_S - 1)
    at(300 + update.EVERY_S)  # 3 h later; it fails
    at(300 + update.EVERY_S + update.AFTER_FAILURE_S)  # 15 min after the failure

    assert checks == [300, 300 + update.EVERY_S, 300 + update.EVERY_S + update.AFTER_FAILURE_S]


def test_the_worker_stops_cleanly(site, monkeypatch) -> None:
    updater, _, _ = site
    monkeypatch.setattr(updater, "check", lambda: "skip")
    worker = update.UpdateWorker(updater, ready=lambda: True, downloading=lambda: False,
                                 on_apply=lambda: None, tick=0.01)
    worker.start()
    worker.stop()
    assert not worker.thread.is_alive() and updater.cancel.is_set()


def test_housekeeping_keeps_exactly_current_previous_next_and_the_running_pair(site) -> None:
    updater, _, _ = site
    for name in ("app-0.8.0", "app-0.9.0", "app-1.1.0", "app-1.2.0.partial", "runtime-old",
                 "runtime-bbb", "runtime-zzz", "app-0.7.0"):
        (updater.install / name / "x").mkdir(parents=True)
    (updater.install / "current.json").write_text(json.dumps({
        "current": OLD, "previous": {"app": "app-0.9.0", "runtime": "runtime-old"},
        "next": {"app": "app-1.1.0", "runtime": "runtime-bbb", "tries": 0}}))
    updater.app = updater.install / "app-0.7.0"  # running, say, from an older pin

    updater.housekeeping()

    assert sorted(path.name for path in updater.install.iterdir()) == [
        "app-0.7.0", "app-0.9.0", "app-1.0.0", "app-1.1.0", "current.json", "runtime-aaa111",
        "runtime-bbb", "runtime-old"]


@pytest.mark.parametrize(("version", "reset"), [("1.0.0", True), ("0.9.0", True),
                                                (None, True), ("1.1.0", False)])
def test_a_stale_status_is_reset_at_start(site, version: str | None, reset: bool) -> None:
    updater, _, _ = site
    updater.status("ready", version)
    updater.reset_status()
    assert status(updater)["state"] == ("idle" if reset else "ready")


@pytest.mark.parametrize(("left", "right", "expected"), [
    ("1.0.0", "1.0.0", 0), ("1.0.1", "1.0.0", 1), ("1.0.10", "1.0.9", 1), ("1.10.0", "1.9.9", 1),
    ("2.0.0", "10.0.0", -1), ("1.0.0-alpha", "1.0.0", -1), ("1.0.0", "1.0.0-alpha", 1),
    ("1.0.0-alpha.1", "1.0.0-alpha", 1), ("1.0.0-alpha.10", "1.0.0-alpha.2", 1),
    ("1.0.0-beta", "1.0.0-alpha", 1), ("1.0.0+build.2", "1.0.0+build.1", 0),
])
def test_semver_precedence(left: str, right: str, expected: int) -> None:
    assert update.compare_semver(left, right) == expected


@pytest.mark.parametrize("value", ["", "1", "1.0", "01.0.0", "1.0.0-", "1.0.0-alpha.01", None])
def test_semver_rejects_invalid_versions(value: object) -> None:
    with pytest.raises(update.Failed):
        update.parse_semver(value)


@pytest.mark.parametrize("url", [
    "https://user:password@example.com/package", "https://example.com/package#fragment",
    "https://bad host.example/package", "https://example.com/\npackage",
    "http://example.com/package", "ftp://example.com/package", "",
])
def test_addresses_must_be_https(url: str) -> None:
    with pytest.raises(update.Failed):
        update.checked_url(url, "url")


def test_plain_http_is_allowed_only_to_this_laptop() -> None:
    assert update.checked_url("http://127.0.0.1:8000/feed", "url")
    assert update.checked_url("https://releases.example.org/app.zip", "url")


@pytest.mark.parametrize("text", [b"\xff", b"[]", b'{"version":"1","version":"2"}',
                                  b'{"size_bytes":NaN}', b'{"version": ["1.1.0"]}'])
def test_release_json_is_read_strictly(text: bytes) -> None:
    with pytest.raises(update.Failed):
        update.parse_release(text.decode("utf-8", "replace"))


def launcher(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    import aitutor_launcher

    monkeypatch.setattr(aitutor_launcher, "UPDATING", threading.Event())
    return aitutor_launcher


def test_mac_flat_and_development_runs_have_no_updater(monkeypatch) -> None:
    launch = launcher(monkeypatch)
    monkeypatch.setattr(launch, "SETTINGS", {"update_endpoint": "https://feed.example.org"})
    monkeypatch.setattr(launch, "WINDOWS", False)
    assert launch.updater() is None  # a Mac
    monkeypatch.setattr(launch, "WINDOWS", True)
    assert launch.updater() is None  # this checkout: flat, as a development run
    monkeypatch.setattr(launch, "RUNTIME", launch.APP.parent / "runtime-aaa111")
    monkeypatch.setattr(launch, "laptop_id", lambda: "laptop-1")
    assert launch.updater().variant == "online"
    assert launch.updater().channel == "prod"  # installed before channels: prod
    for written, channel in (("dev", "dev"), ("prod", "prod"), ("beta", "prod")):
        monkeypatch.setattr(launch, "SETTINGS", {"update_endpoint": "https://feed.example.org",
                                                 "update_channel": written})
        assert launch.updater().channel == channel
    monkeypatch.setattr(launch, "SETTINGS", {"update_endpoint": ""})
    assert launch.updater() is None  # updates off


def test_update_now_closes_the_window_stops_the_stack_and_exits_75(monkeypatch) -> None:
    launch = launcher(monkeypatch)
    stopped = []

    class Stack:
        online_setup = None

        def stop(self) -> None:
            stopped.append("stack")

    class Worker:
        def stop(self) -> None:
            stopped.append("worker")

    class Window:  # stays open: only Update now ends the wait
        def poll(self) -> None:
            return None

        def terminate(self) -> None:
            stopped.append("window")

    def start_updates(window):  # noqa: ANN001, ANN202 - Update now, from the worker's thread
        threading.Timer(0.3, launch.UPDATING.set).start()
        return Worker()

    for name, value in [
        ("setup_logging", lambda: None), ("find_browser", lambda: None),
        ("first_instance", lambda: True), ("stop_leftovers", lambda: None),
        ("answers", lambda url: False), ("Stack", Stack),
        ("set_up_online_in_background", lambda: None), ("with_splash", lambda work, d: None),
        ("open_window", lambda browser: Window()), ("report_healthy", lambda: None),
        ("start_updates", start_updates), ("close_window", lambda profile: None),
        ("browser_still_open", lambda profile: True),
        ("MACOS", False), ("WINDOWS", False),  # no Tk window, no PowerShell
    ]:
        monkeypatch.setattr(launch, name, value)
    monkeypatch.setattr(launch.models, "pending", lambda root, groups: [])
    monkeypatch.setattr(launch, "model_groups", lambda: [])
    monkeypatch.setattr(launch.signal, "signal", lambda *args: None)

    assert launch.run(no_browser=False) == update.RESTART == 75
    assert stopped == ["window", "worker", "stack"]  # closed on this thread, before it returns


# ---------------------------------------------------------------- with the real starter

START = Path(__file__).resolve().parents[1] / "start"
# As the real launcher does: Update now exits 75 once; a version on trial writes its health file.
STARTED = """
import json, os, sys
from pathlib import Path
app = Path(__file__).resolve().parents[1]
with open(os.environ["RUNS"], "a") as runs:
    runs.write(app.name + "\\n")
health = os.environ.get("AITUTOR_HEALTH_FILE")
if health:
    Path(health).write_text("ok")
    import time; time.sleep(0.6)
elif not (app / "asked").exists():
    (app / "asked").write_text("")
    sys.exit(75)
"""


def test_the_real_starter_tries_the_staged_version(site) -> None:
    updater, feed, base = site
    feed.package = package(base, extra={"launcher/aitutor_launcher.py": STARTED.encode()})
    feed.release = release_for(feed.package)
    (updater.app / "launcher" / "aitutor_launcher.py").write_text(STARTED)
    shutil.copytree(START, updater.install / "start",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for junk in ("app-0.5.0", "runtime-junk", "app-9.9.9.partial"):
        (updater.install / junk).mkdir()
    assert updater.check() == "staged"
    assert sorted(path.name for path in updater.install.iterdir()) == [
        "app-1.0.0", "app-1.1.0", "current.json", "runtime-aaa111", "start"]
    runs = updater.install.parent / "runs"
    env = {**os.environ, "RUNS": str(runs), "AITUTOR_DATA_DIR": str(updater.data)}

    subprocess.run([sys.executable, str(updater.install / "start" / "aitutor_start.py")],
                   env=env, timeout=60, check=True)

    deadline = time.monotonic() + 20
    while current(updater)["current"]["app"] != "app-1.1.0" and time.monotonic() < deadline:
        time.sleep(0.1)
    assert runs.read_text().split() == ["app-1.1.0"]
    assert current(updater) == {
        "current": {"app": "app-1.1.0", "runtime": "runtime-aaa111"}, "previous": OLD}


def test_exit_75_from_the_running_version_leads_the_starter_to_the_trial(site) -> None:
    """The real order: MITRA is running N, the version is staged meanwhile, Update now exits 75."""
    updater, feed, base = site
    feed.package = package(base, extra={"launcher/aitutor_launcher.py": STARTED.encode()})
    feed.release = release_for(feed.package)
    shutil.copytree(START, updater.install / "start",
                    ignore=shutil.ignore_patterns("__pycache__"))
    assert updater.check() == "staged"
    staged = current(updater)
    go = updater.install.parent / "go"
    # N's launcher: stages `next` while it runs (the starter did not see it at start), exits 75.
    (updater.app / "launcher" / "aitutor_launcher.py").write_text(STARTED.replace(
        "    sys.exit(75)",
        f"    Path({str(updater.install / 'current.json')!r}).write_text(Path({str(go)!r})"
        ".read_text())\n    sys.exit(75)"))
    go.write_text(json.dumps(staged))
    (updater.install / "current.json").write_text(json.dumps({"current": OLD}))
    runs = updater.install.parent / "runs"
    env = {**os.environ, "RUNS": str(runs), "AITUTOR_DATA_DIR": str(updater.data)}

    subprocess.run([sys.executable, str(updater.install / "start" / "aitutor_start.py")],
                   env=env, timeout=60, check=True)

    deadline = time.monotonic() + 30
    while current(updater)["current"]["app"] != "app-1.1.0" and time.monotonic() < deadline:
        time.sleep(0.1)
    assert runs.read_text().split() == ["app-1.0.0", "app-1.1.0"]
    assert current(updater)["previous"] == OLD


# ---------------------------------------------------------------- hostile input


def add_entry(data: bytes, name: str) -> bytes:
    out = io.BytesIO(data)
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr(name, b"x")
    return out.getvalue()


def declare_size(data: bytes, name: str, size: int) -> bytes:
    """Rewrites the uncompressed size the zip's central directory declares for `name`."""
    patched = bytearray(data)
    at = patched.find(b"PK\x01\x02")
    while patched[at + 46:at + 46 + len(name)] != name.encode():
        at = patched.find(b"PK\x01\x02", at + 1)
    patched[at + 24:at + 28] = size.to_bytes(4, "little")
    return bytes(patched)


@pytest.mark.parametrize(("case", "logged"), [
    ("C:\\x", "unsafe path"), ("C:/x", "unsafe path"), ("web\\..\\..\\x", "unsafe path"),
    ("\\\\server\\share\\x", "unsafe path"), ("web/file:stream", "unsafe path"),
    ("WEB/INDEX.HTML", "twice"), ("Manifest.JSON", "twice"),
    ("huge", "not enough free disk"), ("understated", "CRC"),
])
def test_a_hostile_zip_stages_nothing(site, case: str, logged: str) -> None:
    updater, feed, base = site
    if case == "huge":
        feed.package = declare_size(package(base), "web/index.html", 0xFFFFFFF0)
    elif case == "understated":
        feed.package = declare_size(package(base), "web/index.html", 3)
    else:
        feed.package = add_entry(package(base), case)
    feed.release = release_for(feed.package)
    if case == "huge":
        real = shutil.disk_usage
        room = lambda path: real(path)._replace(free=3 * 1024**3)  # noqa: E731
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(update.shutil, "disk_usage", room)
            assert updater.check() == "failed"
    else:
        assert updater.check() == "failed"

    assert logged in status(updater)["error"]
    assert current(updater) == {"current": OLD}
    assert sorted(path.name for path in updater.install.iterdir()) == [
        "app-1.0.0", "current.json", "runtime-aaa111"]


@pytest.mark.parametrize("change", [
    {"version": "../../evil"}, {"version": "1.1.0/../../evil"}, {"version": "1.1.0+../x"},
    {"runtime_id": "../../evil"}, {"runtime_id": "aaa111/.."},
])
def test_a_signed_name_cannot_leave_the_install_folder(site, change: dict) -> None:
    updater, feed, _ = site
    feed.release.update(change)
    assert updater.check() == "failed"
    assert feed.ranges == []  # nothing was even downloaded
    assert current(updater) == {"current": OLD}
    assert sorted(path.name for path in updater.install.parent.iterdir()) == ["data", "install"]


# ---------------------------------------------------------------- a bad network


def test_a_download_cut_off_midway_is_resumed_by_the_next_attempt(site, monkeypatch) -> None:
    updater, feed, _ = site
    half, send, cuts = len(feed.package) // 2, Handler.send, [True]

    def cut(self, code: int, body: bytes, kind: str) -> None:  # noqa: ANN001
        if self.path != "/app.zip" or not cuts:
            return send(self, code, body, kind)
        cuts.pop()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[:half])
        self.close_connection = True

    monkeypatch.setattr(Handler, "send", cut)

    assert updater.check() == "staged"
    assert feed.ranges == [None, f"bytes={half}-"]


def test_no_internet_fails_the_check_and_leaves_the_install(site) -> None:
    updater, _, _ = site
    updater.endpoint = "http://127.0.0.1:9/feed"
    assert updater.check() == "failed"
    assert "cannot be reached" in status(updater)["error"]
    assert current(updater) == {"current": OLD}


@pytest.fixture
def slow_feed():
    """Accepts, then says nothing (`silent`) or one byte every 0.1 s (`trickle`), for 8 s."""
    release = threading.Event()
    listener = socket.create_server(("127.0.0.1", 0))
    mode = ["silent"]

    def serve() -> None:
        connection, _ = listener.accept()
        with connection, contextlib.suppress(OSError):
            connection.recv(65536)
            if mode[0] == "headers":  # a status line, then a header that never ends
                connection.sendall(b"HTTP/1.1 200 OK\r\nX: ")
                for _ in range(80):
                    if release.wait(0.1):
                        return
                    connection.sendall(b"x")
            if mode[0] == "trickle":
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                                   b"Content-Length: 100000\r\n\r\n")
                for _ in range(80):
                    if release.wait(0.1):
                        return
                    connection.sendall(b" ")
            release.wait(8)

    threading.Thread(target=serve, daemon=True).start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}/feed", mode
    release.set()
    listener.close()


def test_a_silent_feed_times_out(site, slow_feed, monkeypatch) -> None:
    updater, _, _ = site
    updater.endpoint = slow_feed[0]
    monkeypatch.setattr(update, "FEED_TIMEOUT_S", 0.5)
    started = time.monotonic()
    assert updater.check() == "failed"
    assert time.monotonic() - started < 5


def test_a_trickling_feed_times_out(site, slow_feed, monkeypatch) -> None:
    updater, _, _ = site
    updater.endpoint, slow_feed[1][0] = slow_feed[0], "trickle"
    monkeypatch.setattr(update, "FEED_TIMEOUT_S", 0.5)
    started = time.monotonic()
    updater.check()
    assert time.monotonic() - started < 5


# ---------------------------------------------------------------- bugs


def test_a_full_disk_does_not_break_the_start_of_the_worker(site, monkeypatch) -> None:
    """launcher.run() calls worker.start() inside its try: what it raises shows "could not start"
    and stops the backend."""
    updater, _, _ = site
    updater.status("idle")
    monkeypatch.setattr(updater, "check", lambda: "skip")

    def full(path: Path, value: dict) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(update, "write_json", full)
    worker = update.UpdateWorker(updater, ready=lambda: False, downloading=lambda: False,
                                 on_apply=lambda: None)
    try:
        worker.start()
    finally:
        worker.stop()


@pytest.mark.parametrize("held", ["the downloaded zip", "status.json, once"])
def test_a_staged_version_stays_ready_when_a_file_is_held(site, monkeypatch, held: str) -> None:
    updater, _, _ = site
    remove, replace, once = update.remove, os.replace, [True]

    def locked_remove(path: Path) -> None:
        if path == updater.updates / "download":
            raise PermissionError("held by an antivirus scanner")
        remove(path)

    def locked_replace(source, target) -> None:  # noqa: ANN001
        if Path(target).name == "status.json" and '"ready"' in Path(source).read_text() and once:
            once.pop()
            raise PermissionError("the backend is reading it")
        replace(source, target)

    if held == "the downloaded zip":
        monkeypatch.setattr(update, "remove", locked_remove)
    else:
        monkeypatch.setattr(update.os, "replace", locked_replace)

    updater.check()

    assert current(updater)["next"] == NEXT
    assert status(updater)["state"] == "ready"


def test_staging_a_changed_model_leaves_the_running_versions_model(site, caplog) -> None:
    """A release that pins a new voice at the same dest: N, which the starter goes back to,
    would have to download its own again, and cannot offline. Phase 1 skips that release."""
    updater, feed, base = site
    old = updater.data / "models" / "tts" / "new.onnx"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"the voice version 1.0.0 pins")
    (updater.app / "config" / "models.json").write_text(json.dumps({"groups": [{
        "id": "tts", "label": "the voice", "writes": [], "files": [{
            "url": f"{base}/old.bin", "dest": "tts/new.onnx", "size": 28,
            "sha256": sha(b"the voice version 1.0.0 pins")}]}]}))
    caplog.set_level(logging.INFO, logger="launcher")

    assert updater.check() == "skip"

    assert old.read_bytes() == b"the voice version 1.0.0 pins"
    assert "update.needs_model_change 1.1.0" in caplog.text
    assert current(updater) == {"current": OLD}
    assert json.loads((updater.updates / "skip.json").read_text()) == {"versions": ["1.1.0"]}
    assert sorted(path.name for path in updater.install.iterdir()) == [
        "app-1.0.0", "current.json", "runtime-aaa111"]
    assert not (updater.updates / "download").exists()
    (updater.updates / "bad.json").write_text('{"apps": ["app-0.9.0"]}')

    assert updater.check() == "skip"  # skipped by this laptop too, without a download

    assert feed.requests[-1][1]["skip"] == "0.9.0,1.1.0"
    assert feed.ranges == [None]


def test_new_model_files_are_downloaded_and_unchanged_ones_kept(site) -> None:
    updater, feed, base = site
    (updater.app / "config" / "models.json").write_text(json.dumps({"groups": [{
        "id": "tts", "label": "the voice", "writes": [], "files": [{
            "url": f"{base}/model.bin", "dest": "tts/new.onnx", "size": len(MODEL),
            "sha256": sha(MODEL)}]}]}))  # the same pin as the new version's
    assert updater.check() == "staged"


def test_the_feed_never_follows_a_redirect(site, caplog) -> None:
    """A redirect would carry the gateway token wherever it points."""
    updater, feed, base = site
    updater.endpoint = f"{base}/moved-feed"
    caplog.set_level(logging.INFO, logger="launcher")

    assert updater.check() == "failed"

    assert "the feed answered 302" in caplog.text
    assert [request[0] for request in feed.requests] == ["/moved-feed"]


def test_the_package_may_be_redirected_and_never_gets_the_token(site) -> None:
    updater, feed, _ = site
    feed.zip_path = "/moved.zip"

    assert updater.check() == "staged"

    zips = [request for request in feed.requests if request[0] in ("/moved.zip", "/app.zip")]
    assert [request[0] for request in zips] == ["/moved.zip", "/app.zip"]
    assert not any("Authorization" in request[2] for request in zips)
    assert feed.requests[0][2]["Authorization"] == "Bearer gateway-token"


def test_status_says_ready_again_while_a_version_is_staged(site) -> None:
    updater, _, _ = site
    assert updater.check() == "staged"
    updater.status("idle")  # say, a ready write that an antivirus scanner held
    worker = update.UpdateWorker(updater, ready=lambda: False, downloading=lambda: False,
                                 on_apply=lambda: None)
    worker.step()
    assert status(updater)["state"] == "ready" and status(updater)["version"] == "1.1.0"


def test_a_worker_that_cannot_start_leaves_mitra_running(monkeypatch) -> None:
    launch = launcher(monkeypatch)

    def broken() -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(launch, "updater", broken)
    assert launch.start_updates(None) is None


def test_a_random_install_id_is_saved_once(tmp_path: Path) -> None:
    first = update.stable_id(tmp_path / "updates")
    assert update.stable_id(tmp_path / "updates") == first
    assert (tmp_path / "updates" / "install_id").read_text() == first


def test_folder_names_that_differ_only_in_case_are_the_same_folder(site) -> None:
    updater, _, _ = site
    (updater.install / "app-1.1.0-rc.1").mkdir()
    updater.app = updater.install / "app-1.1.0-RC.1"  # NTFS: the same folder, as it runs
    updater.housekeeping()
    assert (updater.install / "app-1.1.0-rc.1").is_dir()


@pytest.mark.parametrize("change", [{"version": "1.1.0-RC.1"}, {"runtime_id": "AAA111"}])
def test_signed_names_must_be_lowercase(site, change: dict) -> None:
    updater, feed, _ = site
    feed.release.update(change)
    assert updater.check() == "failed"
    assert "lowercase" in status(updater)["error"]


def test_the_window_closing_script_does_not_stop_itself(monkeypatch) -> None:
    launch = launcher(monkeypatch)
    ran: list[list[str]] = []
    monkeypatch.setattr(launch, "WINDOWS", True)
    monkeypatch.setattr(launch, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(launch.subprocess, "run", lambda args, **_: ran.append(args))
    launch.close_for_update(None)
    assert "$PID" in ran[0][-1]


def test_a_feed_that_trickles_its_headers_times_out(site, slow_feed, monkeypatch) -> None:
    updater, _, _ = site
    updater.endpoint, slow_feed[1][0] = slow_feed[0], "headers"
    monkeypatch.setattr(update, "FEED_TIMEOUT_S", 0.5)
    started = time.monotonic()

    assert updater.check() == "failed"

    assert time.monotonic() - started < 5
    assert "took too long" in status(updater)["error"]


def test_a_re_pinned_ollama_tag_is_not_rewritten_in_place(site, caplog) -> None:
    """Same tag, new blobs: only the tag's manifest, a generated file, shows the change."""
    updater, feed, base = site
    old_manifest = '{"layers": ["sha256-old"]}'
    new_manifest = '{"layers": ["sha256-new"]}'
    tag = "ollama/manifests/registry.ollama.ai/library/qwen/2b"

    def models_json(text: str) -> bytes:
        return json.dumps({"groups": [{"id": "chat_model", "label": "the tutor model",
                                       "files": [], "writes": [
                                           {"dest": tag, "text": text, "sha256": sha(
                                               text.encode())}]}]}).encode()

    (updater.app / "config" / "models.json").write_bytes(models_json(old_manifest))
    feed.package = package(base, extra={"config/models.json": models_json(new_manifest)})
    feed.release = release_for(feed.package)
    (updater.data / "models" / tag).parent.mkdir(parents=True)
    (updater.data / "models" / tag).write_text(old_manifest)
    caplog.set_level(logging.INFO, logger="launcher")

    assert updater.check() == "skip"

    assert (updater.data / "models" / tag).read_text() == old_manifest
    assert f"update.needs_model_change 1.1.0 changes ['{tag}']" in caplog.text
    assert json.loads((updater.updates / "skip.json").read_text()) == {"versions": ["1.1.0"]}
    assert current(updater) == {"current": OLD}
