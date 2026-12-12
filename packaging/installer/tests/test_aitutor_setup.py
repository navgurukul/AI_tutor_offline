"""The first start's setup page: the launcher's server for it, and what the page is told."""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_launcher as launcher
import aitutor_models as models
import aitutor_setup as setup


@pytest.fixture
def server(tmp_path: Path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text(f"<!doctype html><title>{launcher.APP_TITLE}</title>")
    (web / "assets" / "index-abc.js").write_text("export {}")
    (tmp_path / "secret.txt").write_text("not for the page")
    state = setup.SetupState()
    running = setup.SetupServer(state, web, 0)  # any free port
    running.start()
    yield running, state
    running.stop()


def get(running: setup.SetupServer, path: str) -> tuple[int, str, bytes]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{running.port}{path}", timeout=5) as reply:
            return reply.status, reply.headers["Content-Type"], reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers["Content-Type"], error.read()


def test_the_page_polls_what_the_download_has_reached(server) -> None:
    running, state = server
    state.update(state="downloading", done_bytes=31_000_000, total_bytes=2_300_000_000)

    code, kind, body = get(running, setup.STATUS_PATH)

    assert (code, kind) == (200, "application/json")
    status = json.loads(body)
    assert (status["state"], status["done_bytes"], status["total_bytes"]) == (
        "downloading", 31_000_000, 2_300_000_000)


def test_the_built_ui_is_served_with_types_a_browser_runs(server) -> None:
    running, _ = server

    assert get(running, "/")[:2] == (200, "text/html; charset=utf-8")
    assert get(running, "/assets/index-abc.js")[:2] == (200, "text/javascript; charset=utf-8")


def test_nothing_outside_the_ui_folder_is_served(server) -> None:
    running, _ = server

    code, kind, body = get(running, "/../secret.txt")

    assert code == 200 and b"MITRA" in body  # index.html, not the file


def test_tutor_apis_routes_answer_404_until_it_starts(server) -> None:
    running, _ = server

    assert get(running, "/health")[0] == 404
    assert get(running, "/api/v2/profiles")[0] == 404


def test_try_again_on_the_page_reaches_the_launcher(server) -> None:
    running, state = server
    request = urllib.request.Request(f"http://127.0.0.1:{running.port}{setup.RETRY_PATH}",
                                     data=b"", method="POST")
    with urllib.request.urlopen(request, timeout=5) as reply:
        assert reply.status == 204
    assert state.retry_asked.is_set()


def test_stop_frees_the_port_for_tutor_api(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("ok")
    first = setup.SetupServer(setup.SetupState(), tmp_path, 0)
    first.start()
    port = first.port
    first.stop()

    second = setup.SetupServer(setup.SetupState(), tmp_path, port)
    second.start()
    second.stop()


def test_a_taken_port_raises_so_the_launcher_falls_back(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("ok")
    first = setup.SetupServer(setup.SetupState(), tmp_path, 0)
    first.start()
    try:
        with pytest.raises(OSError):
            setup.SetupServer(setup.SetupState(), tmp_path, first.port)
    finally:
        first.stop()


def test_the_page_is_told_each_stage_of_the_download() -> None:
    state = setup.SetupState()
    page = launcher.Page(state)

    page.progress(models.Progress(done=0, total=100, label="E5", checking=True))
    assert state.snapshot()["state"] == "checking"
    page.progress(models.Progress(done=10, total=100, label="E5"))
    assert state.snapshot()["state"] == "downloading"
    page.progress(models.Progress(done=10, total=100, label="E5", attempt=2, trouble="network"))
    snapshot = state.snapshot()
    assert (snapshot["state"], snapshot["trouble"], snapshot["attempt"]) == ("retrying", "network", 2)
    page.status(f"Starting {launcher.APP_NAME}…")
    assert state.snapshot()["state"] == "starting"


def test_a_stopped_download_waits_for_try_again_on_the_page() -> None:
    state = setup.SetupState()
    page = launcher.Page(state)
    answer: list[bool] = []
    asking = threading.Thread(target=lambda: answer.append(page.ask_retry("No connection.")))
    asking.start()
    while state.snapshot()["state"] != "stopped":
        threading.Event().wait(0.05)
    assert state.snapshot()["message"] == "No connection."

    state.retry_asked.set()
    asking.join(5)

    assert answer == [True]
    assert state.snapshot()["state"] == "downloading"


def test_closing_the_window_while_stopped_cancels() -> None:
    page = launcher.Page(setup.SetupState())
    answer: list[bool] = []
    asking = threading.Thread(target=lambda: answer.append(page.ask_retry("No connection.")))
    asking.start()
    page.cancelled.set()
    asking.join(5)

    assert answer == [False]


class FakeWindow:
    """The app window's browser process: running, or gone because the student closed it."""

    def __init__(self, closed: bool) -> None:
        self.closed = closed

    def poll(self) -> int | None:
        return 0 if self.closed else None


def port_is_free(port: int) -> bool:
    import socket

    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def test_the_first_start_frees_the_address_before_tutor_api_starts(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("ok")
    state = setup.SetupState()
    server = setup.SetupServer(state, tmp_path, 0)
    port = server.port
    happened: list[object] = []

    class Stack:
        def start(self, status) -> None:
            happened.append(("tutor-api starts, port free:", port_is_free(port)))

    monkeypatch.setattr(launcher, "open_window", lambda browser: FakeWindow(closed=False))
    monkeypatch.setattr(launcher, "get_models", lambda ui: happened.append("models in place"))

    window = launcher.get_ready_in_window(Stack(), Path("chrome"), state, server)

    assert isinstance(window, FakeWindow)
    assert happened == ["models in place", ("tutor-api starts, port free:", True)]
    assert state.snapshot()["state"] == "starting"


def test_closing_the_window_cancels_the_download(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("ok")
    state = setup.SetupState()
    server = setup.SetupServer(state, tmp_path, 0)

    def downloading(ui) -> None:  # runs until the launcher cancels it, as ensure() does
        if not ui.cancelled.wait(10):
            raise AssertionError("the download was never cancelled")
        raise models.Cancelled()

    class Stack:
        def start(self, status) -> None:
            raise AssertionError("tutor-api must not start after a cancel")

    monkeypatch.setattr(launcher, "open_window", lambda browser: FakeWindow(closed=True))
    monkeypatch.setattr(launcher, "browser_still_open", lambda profile: False)
    monkeypatch.setattr(launcher, "get_models", downloading)

    with pytest.raises(models.Cancelled):
        launcher.get_ready_in_window(Stack(), Path("chrome"), state, server)
    assert port_is_free(server.port)
