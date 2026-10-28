"""The first-start model download (launcher/aitutor_models.py), against a local HTTP server that
can drop the connection, ignore ranges, refuse or answer with something else.

    uv run --project backend pytest packaging/installer/tests
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import urllib.request
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import aitutor_models as models

CONTENT = os.urandom(3 * 1024 * 1024 + 123)  # several reads of models.CHUNK, and a ragged end


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Behaviour:
    def __init__(self, content: bytes = CONTENT) -> None:
        self.content = content
        self.honour_range = True
        self.cut_after: list[int] = []  # per request: send this many body bytes, then hang up
        self.statuses: list[int] = []  # per request: answer this status instead
        self.ranges: list[str | None] = []  # the Range header of every request


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        behaviour: Behaviour = self.server.behaviour  # type: ignore[attr-defined]
        requested = self.headers.get("Range")
        behaviour.ranges.append(requested)
        if behaviour.statuses:
            self.send_response(behaviour.statuses.pop(0))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        content, start = behaviour.content, 0
        if requested and behaviour.honour_range:
            start = int(requested.removeprefix("bytes=").split("-")[0])
            if start >= len(content):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(content)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(content) - 1}/{len(content)}")
        else:
            self.send_response(200)
        body = content[start:]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if behaviour.cut_after:
            self.wfile.write(body[:behaviour.cut_after.pop(0)])
            self.close_connection = True
            return
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(models, "BACKOFF_S", (0, 0, 0, 0))
    # Straight to the local server, whatever proxy this machine is set up with.
    monkeypatch.setattr(models, "OPENER", models.build_opener(urllib.request.ProxyHandler({})))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.behaviour = Behaviour()  # type: ignore[attr-defined]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/model.bin", httpd.behaviour  # type: ignore[attr-defined]
    httpd.shutdown()
    httpd.server_close()


def one(url: str, content: bytes = CONTENT,
        writes: tuple[models.Written, ...] = ()) -> list[models.Group]:
    file = models.ModelFile(url=url, dest="tts/model.onnx", size=len(content), sha256=sha(content))
    return [models.Group(id="tts", label="the voice", files=(file,), writes=writes)]


def model_path(root: Path) -> Path:
    return root / "tts" / "model.onnx"


def part_path(root: Path) -> Path:
    return root / "tts" / "model.onnx.part"


def test_downloads_verifies_and_records(server, tmp_path: Path) -> None:
    url, behaviour = server
    assert models.pending(tmp_path, one(url)) == ["tts/model.onnx"]

    assert models.ensure(tmp_path, one(url)) == len(CONTENT)

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert not part_path(tmp_path).exists()
    assert models.read_state(tmp_path) == {"tts/model.onnx": sha(CONTENT)}
    assert models.pending(tmp_path, one(url)) == []
    assert models.read_status(tmp_path)["state"] == "done"
    assert behaviour.ranges == [None]


def test_a_dropped_connection_resumes_where_it_stopped(server, tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.cut_after = [1_500_000]
    reports: list[models.Progress] = []

    models.ensure(tmp_path, one(url), progress=reports.append)

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert behaviour.ranges == [None, "bytes=1500000-"]
    assert any(report.attempt == 2 and report.trouble == "network" for report in reports)
    assert reports[-1].done == reports[-1].total == len(CONTENT)


def test_a_partial_file_from_an_earlier_start_is_resumed(server, tmp_path: Path) -> None:
    url, behaviour = server
    part_path(tmp_path).parent.mkdir(parents=True)
    part_path(tmp_path).write_bytes(CONTENT[:1000])
    reports: list[models.Progress] = []

    assert models.ensure(tmp_path, one(url), progress=reports.append) == len(CONTENT) - 1000

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert behaviour.ranges == ["bytes=1000-"]
    assert reports[0].done == 1000  # the bar starts where the last start left off


def test_a_server_that_ignores_the_range_starts_the_file_over(server, tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.honour_range = False
    part_path(tmp_path).parent.mkdir(parents=True)
    part_path(tmp_path).write_bytes(b"x" * 1000)  # would corrupt the file if appended to

    models.ensure(tmp_path, one(url))

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert behaviour.ranges == ["bytes=1000-"]


def test_a_whole_partial_file_is_checked_not_fetched_again(server, tmp_path: Path) -> None:
    url, behaviour = server
    part_path(tmp_path).parent.mkdir(parents=True)
    part_path(tmp_path).write_bytes(CONTENT)  # finished, but closed before it was moved

    assert models.ensure(tmp_path, one(url)) == 0

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert behaviour.ranges == [f"bytes={len(CONTENT)}-"]  # answered 416, no body


def test_a_corrupt_file_is_deleted_not_resumed_forever(server, tmp_path: Path) -> None:
    url, behaviour = server
    part_path(tmp_path).parent.mkdir(parents=True)
    part_path(tmp_path).write_bytes(b"x" * len(CONTENT))

    with pytest.raises(models.DownloadError) as failure:
        models.ensure(tmp_path, one(url))

    assert failure.value.trouble == "broken"
    assert not part_path(tmp_path).exists()
    assert not model_path(tmp_path).exists()
    assert len(behaviour.ranges) == 1  # a checksum failure is not retried


def test_a_file_that_is_not_the_pinned_one_fails_its_check(server, tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.content = b"y" * len(CONTENT)

    with pytest.raises(models.DownloadError) as failure:
        models.ensure(tmp_path, one(url))

    assert failure.value.trouble == "broken"
    assert not part_path(tmp_path).exists()


def test_a_sign_in_page_is_blocked_and_keeps_what_arrived(server, tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.content = b"<html>Sign in to the school Wi-Fi</html>"
    behaviour.honour_range = False
    part_path(tmp_path).parent.mkdir(parents=True)
    part_path(tmp_path).write_bytes(CONTENT[:1000])

    with pytest.raises(models.DownloadError) as failure:
        models.ensure(tmp_path, one(url, CONTENT))

    assert failure.value.trouble == "blocked"
    assert part_path(tmp_path).read_bytes() == CONTENT[:1000]
    assert models.read_status(tmp_path)["trouble"] == "blocked"


def test_a_refusal_is_not_retried(server, tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.statuses = [403]

    with pytest.raises(models.DownloadError) as failure:
        models.ensure(tmp_path, one(url))

    assert failure.value.trouble == "blocked"
    assert len(behaviour.ranges) == 1
    assert models.EXIT_CODES[failure.value.trouble] == 11


def test_a_busy_server_is_tried_again(server, tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.statuses = [503, 429]

    models.ensure(tmp_path, one(url))

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert len(behaviour.ranges) == 3


def test_a_connection_that_keeps_dropping_gives_up_and_keeps_the_partial(server,
                                                                          tmp_path: Path) -> None:
    url, behaviour = server
    behaviour.cut_after = [100_000] * models.ATTEMPTS

    with pytest.raises(models.DownloadError) as failure:
        models.ensure(tmp_path, one(url))

    assert failure.value.trouble == "network"
    assert len(behaviour.ranges) == models.ATTEMPTS
    assert part_path(tmp_path).stat().st_size == 100_000 * models.ATTEMPTS
    assert models.EXIT_CODES[failure.value.trouble] == 10

    models.ensure(tmp_path, one(url))  # the next start carries on from there
    assert model_path(tmp_path).read_bytes() == CONTENT
    assert behaviour.ranges[-1] == f"bytes={100_000 * models.ATTEMPTS}-"


def test_a_file_already_in_place_is_verified_once_and_kept(server, tmp_path: Path) -> None:
    url, behaviour = server
    model_path(tmp_path).parent.mkdir(parents=True)
    model_path(tmp_path).write_bytes(CONTENT)  # copied in by hand, or by the lite installer

    assert models.pending(tmp_path, one(url)) == ["tts/model.onnx"]
    assert models.ensure(tmp_path, one(url)) == 0

    assert behaviour.ranges == []
    assert models.read_state(tmp_path) == {"tts/model.onnx": sha(CONTENT)}
    assert models.pending(tmp_path, one(url)) == []


def test_a_new_pin_fetches_the_new_file(server, tmp_path: Path) -> None:
    url, _ = server
    old = b"z" * len(CONTENT)
    model_path(tmp_path).parent.mkdir(parents=True)
    model_path(tmp_path).write_bytes(old)
    models.write_state(tmp_path, {"tts/model.onnx": sha(old)})

    assert models.pending(tmp_path, one(url)) == ["tts/model.onnx"]
    models.ensure(tmp_path, one(url))

    assert model_path(tmp_path).read_bytes() == CONTENT
    assert models.read_state(tmp_path) == {"tts/model.onnx": sha(CONTENT)}


def test_generated_files_are_written_only_after_their_group_is_whole(server,
                                                                      tmp_path: Path) -> None:
    url, behaviour = server
    text = '{"schemaVersion":2}'
    writes = (models.Written(dest="tts/manifest.json", text=text, sha256=sha(text.encode())),)
    behaviour.statuses = [403]

    with pytest.raises(models.DownloadError):
        models.ensure(tmp_path, one(url, writes=writes))
    assert not (tmp_path / "tts" / "manifest.json").exists()

    models.ensure(tmp_path, one(url, writes=writes))
    assert (tmp_path / "tts" / "manifest.json").read_bytes() == text.encode()
    assert models.pending(tmp_path, one(url, writes=writes)) == []


def test_closing_the_window_keeps_what_arrived(server, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    url, behaviour = server
    monkeypatch.setattr(models, "REPORT_EVERY_S", 0)  # a report after every read
    cancel = threading.Event()

    def close_after_some(report: models.Progress) -> None:
        if report.done > 0:
            cancel.set()

    with pytest.raises(models.Cancelled):
        models.ensure(tmp_path, one(url), progress=close_after_some, cancel=cancel)
    kept = part_path(tmp_path).stat().st_size
    assert 0 < kept < len(CONTENT)
    assert models.read_status(tmp_path)["state"] == "cancelled"

    models.ensure(tmp_path, one(url))
    assert model_path(tmp_path).read_bytes() == CONTENT
    assert behaviour.ranges[-1] == f"bytes={kept}-"


def test_only_one_download_at_a_time(server, tmp_path: Path) -> None:
    url, behaviour = server
    with models.download_lock(tmp_path):
        assert models.download_running(tmp_path)
        with pytest.raises(models.AlreadyRunning):
            models.ensure(tmp_path, one(url))
    assert not models.download_running(tmp_path)
    assert behaviour.ranges == []


def test_too_little_disk_stops_before_downloading(server, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    url, behaviour = server
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(models.shutil, "disk_usage", lambda _: usage(10**9, 10**9, 10**6))

    with pytest.raises(models.DownloadError) as failure:
        models.ensure(tmp_path, one(url))

    assert failure.value.trouble == "disk"
    assert behaviour.ranges == []


def test_load_groups_reads_the_build_list_and_leaves_out_skipped_groups(tmp_path: Path) -> None:
    text = '{"layers": []}'
    listed = {"groups": [
        {"id": "tts", "label": "the voice", "files": [
            {"url": "https://example.org/a", "dest": "tts/a", "size": 1, "sha256": "0" * 64}]},
        {"id": "chat_model", "label": "the tutor model", "files": [],
         "writes": [{"dest": "ollama/m", "text": text, "sha256": sha(text.encode())}]},
    ]}
    (tmp_path / "models.json").write_text(json.dumps(listed), encoding="utf-8")

    groups = models.load_groups(tmp_path / "models.json")
    assert [group.id for group in groups] == ["tts", "chat_model"]
    assert groups[1].writes[0].text == text
    assert models.total_bytes(groups) == 1
    assert [g.id for g in models.load_groups(tmp_path / "models.json", {"chat_model"})] == ["tts"]

    listed["groups"][1]["writes"][0]["text"] = "tampered"
    (tmp_path / "models.json").write_text(json.dumps(listed), encoding="utf-8")
    with pytest.raises(ValueError):
        models.load_groups(tmp_path / "models.json")


def test_an_unreachable_address_costs_the_connect_deadline_not_the_stall_one(
        monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[float | None] = []

    class Connection:
        def settimeout(self, timeout: float | None) -> None:
            calls.append(timeout)

    def create_connection(address, timeout, source_address=None):
        calls.append(timeout)
        return Connection()

    monkeypatch.setattr(models.socket, "create_connection", create_connection)
    connection = models._HTTPSConnection("example.org", timeout=models.STALLED_AFTER_S)
    connection._create_connection(("example.org", 443), connection.timeout, None)

    assert calls == [models.CONNECT_TIMEOUT_S, models.STALLED_AFTER_S]
