import http.client
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from ai_tutor.api.telemetry.viewer import LogServer, default_log_dir, find_viewer


@pytest.fixture
def logs(tmp_path: Path) -> Path:
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "backend.log").write_text('{"msg": "started"}\n', encoding="utf-8")
    (logs / "turns-backend.csv").write_text("ts_utc,turn_id\n", encoding="utf-8")
    (logs / ".hidden").write_text("not served", encoding="utf-8")
    (logs / "old").mkdir()
    (logs / "old" / "backend.log").write_text("not served", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the log directory", encoding="utf-8")
    return logs


@pytest.fixture
def server(logs: Path, tmp_path: Path) -> Iterator[LogServer]:
    viewer = tmp_path / "log-viewer.html"
    viewer.write_text("<!doctype html><title>viewer</title>", encoding="utf-8")
    server = LogServer(("127.0.0.1", 0), logs, viewer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def get(server: LogServer, path: str, host: str | None = None) -> tuple[int, str, str]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request("GET", path, headers={"Host": host or f"127.0.0.1:{server.server_port}"})
    response = connection.getresponse()
    body = response.read().decode()
    connection.close()
    return response.status, response.getheader("Content-Type") or "", body


def test_serves_the_viewer_and_the_log_files(server: LogServer) -> None:
    status, kind, body = get(server, "/log-viewer.html")
    assert (status, kind) == (200, "text/html; charset=utf-8")
    assert "<title>viewer</title>" in body

    status, _, body = get(server, "/logs/backend.log")
    assert (status, body) == (200, '{"msg": "started"}\n')


def test_lists_only_the_files_directly_in_the_log_directory(server: LogServer, logs: Path) -> None:
    status, kind, body = get(server, "/logs/index.json")
    index = json.loads(body)
    assert (status, kind) == (200, "application/json; charset=utf-8")
    assert index["path"] == str(logs)
    assert index["exists"] is True
    assert [f["name"] for f in index["files"]] == ["backend.log", "turns-backend.csv"]
    assert index["files"][0]["size"] == len('{"msg": "started"}\n')


@pytest.mark.parametrize(
    "path",
    [
        "/logs/.hidden",
        "/logs/old/backend.log",
        "/logs/..%2Fsecret.txt",
        "/logs/../secret.txt",
        "/logs/",
        "/secret.txt",
    ],
)
def test_serves_nothing_else(server: LogServer, path: str) -> None:
    assert get(server, path)[0] == 404


def test_refuses_a_page_on_another_host(server: LogServer) -> None:
    # A website that points its own name at 127.0.0.1 (DNS rebinding) sends its name as Host.
    assert get(server, "/logs/backend.log", host=f"example.com:{server.server_port}")[0] == 421


def test_a_missing_log_directory_lists_no_files(server: LogServer, tmp_path: Path) -> None:
    server.log_dir = tmp_path / "not-yet"
    index = json.loads(get(server, "/logs/index.json")[2])
    assert (index["exists"], index["files"]) == (False, [])


def test_the_log_directory_is_tutor_apis() -> None:
    assert default_log_dir({"AITUTOR_LOG_DIR": "/somewhere/logs"}) == Path("/somewhere/logs")
    # In a checkout, as tutor-api uses when no directory is named.
    assert default_log_dir({}) == Path(__file__).resolve().parents[4] / "logs"


def test_finds_the_viewer_in_a_checkout_and_in_an_installed_web_folder(tmp_path: Path) -> None:
    viewer = find_viewer()
    assert viewer is not None and viewer.parts[-3:] == ("frontend", "public", "log-viewer.html")

    module = tmp_path / "app" / "1.4.2" / "python" / "ai_tutor" / "api" / "telemetry" / "viewer.py"
    (tmp_path / "app" / "1.4.2" / "web").mkdir(parents=True)
    (tmp_path / "app" / "1.4.2" / "web" / "log-viewer.html").write_text("", encoding="utf-8")
    assert find_viewer(module) == tmp_path / "app" / "1.4.2" / "web" / "log-viewer.html"
