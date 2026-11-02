"""Downloads the models the AI Tutor needs, the first time it starts.

The installer carries the program and the textbook library. The models, about 2.9 GB, come from
where they are published, at the revisions packaging/pins/ fixes. The payload build lists them in
<app>\\config\\models.json, and every file is checked against its size and SHA-256 before anything
uses it.

School connections drop, so a download is never thrown away. Each file is written to
<file>.part and resumed from where it stopped with an HTTP range request, by the next attempt or
the next start. Only a whole, verified file is moved into place, and .models-state.json records
it. So a later build that pins a different file fetches that file again, and a file copied in by
hand (from a USB stick, or the lite installer's E5) is verified once and kept.

Standard library only, like the launcher, which runs it before anything else. One download runs
at a time per models folder (.download.lock), and download-status.json says how far it got, for a
window or a script watching a download it did not start.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import logging
import os
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

WINDOWS = sys.platform == "win32"
STATE_FILE = ".models-state.json"
STATUS_FILE = "download-status.json"
LOCK_FILE = ".download.lock"

# Hugging Face rate-limits by address, and a school puts every laptop behind one, so a transfer
# is retried with a widening pause before it is called a failure.
ATTEMPTS = 5
BACKOFF_S = (5, 10, 20, 40)
# Without a deadline on each read, a connection that stays open but stops sending (a captive
# portal, a proxy that gave up) blocks the download for good. It bounds every read, not the
# whole transfer, so a slow link that keeps moving is never cut off.
STALLED_AFTER_S = 60
# A CDN can list an address this network cannot reach, and Python tries a host's addresses one
# after another, each for the whole timeout. Measured on a school-like network: one of GitHub's
# four release-asset addresses timed out, and a 0.6 MB file took 61 s. So connecting gets its own,
# shorter deadline, and the next address is tried after it.
CONNECT_TIMEOUT_S = 10
DISK_MARGIN = 1024**3  # left free for students' books, chats and logs
CHUNK = 1024 * 1024
REPORT_EVERY_S = 0.5
USER_AGENT = "ai-tutor-launcher/1"

# The exit codes of `aitutor_launcher.py --download-models`, by what stopped the download.
EXIT_CODES = {"network": 10, "busy": 10, "blocked": 11, "disk": 12, "broken": 13}
EXIT_ALREADY_RUNNING = 14

log = logging.getLogger("models")


@dataclass(frozen=True)
class ModelFile:
    url: str
    dest: str  # relative to the models folder, with forward slashes
    size: int
    sha256: str


@dataclass(frozen=True)
class Written:
    """A small file the build generated, written once its group's files are all in place: the
    Ollama manifest, so Ollama never sees a model whose blobs are missing, and the STT
    model-manifest.json the speech provider checks."""

    dest: str
    text: str
    sha256: str


@dataclass(frozen=True)
class Group:
    id: str
    label: str  # what the window calls it, such as "the tutor model"
    files: tuple[ModelFile, ...]
    writes: tuple[Written, ...]


@dataclass(frozen=True)
class Progress:
    done: int  # bytes of this run's work on disk, partial files included
    total: int
    label: str
    attempt: int = 1
    trouble: str | None = None  # on a retry, what went wrong with the attempt before
    checking: bool = False  # hashing files already on the laptop, not downloading


class DownloadError(Exception):
    """A download that gave up. `trouble` is what the window and the exit code go by:
    network (failed, dropped or stalled), busy (408, 429, 5xx), blocked (refused, or answered
    with something else: a school filter or a sign-in page), disk (no room) or broken (the file
    arrived but is not the pinned one)."""

    def __init__(self, trouble: str, message: str) -> None:
        super().__init__(message)
        self.trouble = trouble


class AlreadyRunning(Exception):
    """Another process is downloading into the same models folder."""


class Cancelled(Exception):
    """The student closed the window. What arrived is kept for next time."""


# ---------------------------------------------------------------- connections


def _connect(address: tuple[str, int], timeout: float | None = None,
             source_address: tuple[str, int] | None = None) -> socket.socket:
    """socket.create_connection, with CONNECT_TIMEOUT_S for each address it tries, then the
    connection's own timeout (the stall deadline) for everything after."""
    connection = socket.create_connection(address, CONNECT_TIMEOUT_S, source_address)
    connection.settimeout(timeout)
    return connection


class _HTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._create_connection = _connect


class _HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._create_connection = _connect


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_HTTPSConnection, req, context=self._context)


def build_opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
    """urllib's opener, with its proxy handling (Windows' settings, or HTTPS_PROXY), and the
    connections above."""
    return urllib.request.build_opener(*handlers, _HTTPHandler, _HTTPSHandler)


OPENER = build_opener()


# ---------------------------------------------------------------- the list


def load_groups(models_json: Path, skip: set[str] | frozenset[str] = frozenset()) -> list[Group]:
    """The groups in config/models.json, less `skip` (lite leaves out the chat model, which an
    earlier AI Tutor's Ollama already has)."""
    listed = json.loads(models_json.read_text(encoding="utf-8"))
    groups = []
    for group in listed["groups"]:
        if group["id"] in skip:
            continue
        writes = tuple(Written(**write) for write in group.get("writes", ()))
        for write in writes:
            if _digest(write.text.encode("utf-8")) != write.sha256:
                raise ValueError(f"{models_json}: {write.dest} does not match its SHA-256.")
        groups.append(Group(
            id=group["id"], label=group["label"],
            files=tuple(ModelFile(**file) for file in group["files"]), writes=writes,
        ))
    return groups


def total_bytes(groups: list[Group]) -> int:
    return sum(file.size for group in groups for file in group.files)


def pending(root: Path, groups: list[Group]) -> list[str]:
    """What `ensure` still has to do, without reading any large file: each file that is missing,
    the wrong size, or not recorded as verified, and each generated file that differs."""
    state = read_state(root)
    return [
        *(file.dest for group in groups for file in group.files
          if not _settled(root, file, state)),
        *(write.dest for group in groups for write in group.writes
          if not _written(root, write)),
    ]


def _settled(root: Path, file: ModelFile, state: dict[str, str]) -> bool:
    path = root / file.dest
    return (state.get(file.dest) == file.sha256 and path.is_file()
            and path.stat().st_size == file.size)


def _written(root: Path, write: Written) -> bool:
    try:
        return _digest((root / write.dest).read_bytes()) == write.sha256
    except OSError:
        return False


# ---------------------------------------------------------------- the download


def ensure(
    root: Path,
    groups: list[Group],
    progress: Callable[[Progress], None] | None = None,
    cancel: threading.Event | None = None,
) -> int:
    """Makes every file in `groups` present and verified under `root`, downloading what is not.
    Returns the bytes this call downloaded. Raises AlreadyRunning, Cancelled or DownloadError;
    whatever arrived before an error stays on disk for the next attempt."""
    root.mkdir(parents=True, exist_ok=True)
    with download_lock(root):
        state = read_state(root)
        tracker = _Tracker(root, progress)
        try:
            work = _unverified(root, groups, state, tracker, cancel)
            _check_room(root, work)
            tracker.begin_run(work)
            for group in groups:
                for file in group.files:
                    if file in work:
                        _fetch_with_retries(root, file, group.label, tracker, cancel)
                        state[file.dest] = file.sha256
                        write_state(root, state)
                for write in group.writes:
                    if not _written(root, write):
                        _write_atomically(root / write.dest, write.text.encode("utf-8"))
        except Cancelled:
            tracker.finish("cancelled", "Closed before the download finished.")
            raise
        except DownloadError as error:
            tracker.finish("failed", str(error), error.trouble)
            raise
        tracker.finish("done", "Every model is present and verified.")
        if tracker.received:
            log.info("downloaded %.0f MB; every model is present and verified",
                     tracker.received / 1e6)
        return tracker.received


def _unverified(
    root: Path, groups: list[Group], state: dict[str, str], tracker: _Tracker,
    cancel: threading.Event | None,
) -> list[ModelFile]:
    """The files to download. One already in place at the right size but not recorded, as when
    it was copied in by hand, is hashed once and kept if it is the pinned file."""
    work = []
    for group in groups:
        for file in group.files:
            if _settled(root, file, state):
                continue
            path = root / file.dest
            if path.is_file() and path.stat().st_size == file.size:
                tracker.checking(group.label)
                if _sha256_of(path, cancel) == file.sha256:
                    log.info("%s was already here and is the pinned file", file.dest)
                    state[file.dest] = file.sha256
                    write_state(root, state)
                    continue
            work.append(file)
    return work


def _check_room(root: Path, work: list[ModelFile]) -> None:
    needed = sum(file.size - _partial_size(root, file) for file in work)
    if not needed:
        return
    free = shutil.disk_usage(root).free
    if free < needed + DISK_MARGIN:
        raise DownloadError("disk", (
            f"The AI Tutor needs {_gb(needed + DISK_MARGIN)} free on {root.anchor or root} to "
            f"download its models, and there is {_gb(free)}. Free some space, then try again."))


def _fetch_with_retries(
    root: Path, file: ModelFile, label: str, tracker: _Tracker, cancel: threading.Event | None
) -> None:
    trouble = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            _fetch(root, file, label, tracker, cancel, attempt, trouble)
            return
        except Cancelled:
            raise
        except Exception as error:  # classified below, and re-raised if unexpected
            failure = _classify(error)
            if failure is None:
                raise
            if failure.trouble not in ("network", "busy") or attempt == ATTEMPTS:
                raise failure from error
            pause = BACKOFF_S[min(attempt, len(BACKOFF_S)) - 1]
            log.warning("%s: attempt %s failed (%s); trying again in %s s, from %.0f MB",
                        file.dest, attempt, failure, pause, _partial_size(root, file) / 1e6)
            trouble = failure.trouble
            # Said before the pause, so the window owns up to the dropped connection at once.
            tracker.begin_file(file, label, _partial_size(root, file), attempt + 1, trouble)
            if cancel is not None:
                if cancel.wait(pause):
                    raise Cancelled() from error
            else:
                time.sleep(pause)


def _fetch(
    root: Path, file: ModelFile, label: str, tracker: _Tracker, cancel: threading.Event | None,
    attempt: int, trouble: str | None,
) -> None:
    destination = root / file.dest
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = _partial_path(root, file)
    have = _partial_size(root, file)
    if have > file.size:  # not this file: a pin changed under it
        partial.unlink()
        have = 0
    tracker.begin_file(file, label, have, attempt, trouble)

    # Each attempt asks the published address again: the registry and Hugging Face redirect to
    # signed CDN addresses that expire, so a redirect is never kept.
    request = urllib.request.Request(file.url, headers={"User-Agent": USER_AGENT})
    if have:
        request.add_header("Range", f"bytes={have}-")
    try:
        response = OPENER.open(request, timeout=STALLED_AFTER_S)
    except urllib.error.HTTPError as error:
        if error.code != 416 or not have:
            raise
        # The partial file already reaches the end: a transfer that finished but was never
        # checked and moved, because the launcher closed in between. Check it rather than ask
        # for a range that can never be served.
        length = _range_total(error.headers.get("Content-Range"))
        error.close()
        if length == have == file.size:
            _finish(partial, destination, file, _sha256_of(partial, cancel))
            tracker.end_file(file)
            return
        partial.unlink()
        raise DownloadError("network", f"{file.dest}: the server refused to resume; starting "
                                       "it again") from error

    with response:
        digest = hashlib.sha256()
        if have and response.status == 206:
            start, length = _content_range(response.headers.get("Content-Range"))
            if length is not None and length != file.size:
                raise DownloadError("broken", f"{file.dest}: the server has a different file "
                                              f"({length} bytes, not {file.size}).")
            if start != have:
                partial.unlink()
                raise DownloadError("network", f"{file.dest}: the server resumed from {start}, "
                                               f"not {have}; starting it again")
            _hash_file_into(digest, partial, cancel)
            mode = "ab"
        else:
            # A whole file, from the start. A response of the wrong length is not this file:
            # most often a school filter's or a Wi-Fi sign-in page. The partial file is kept.
            length = response.headers.get("Content-Length")
            if length is not None and int(length) != file.size:
                raise DownloadError("blocked", f"{file.dest}: the network answered with "
                                               f"{length} bytes of something else")
            if have:
                log.info("%s: the server sent the whole file; starting it again", file.dest)
            have = 0
            tracker.restart_file()
            mode = "wb"
        with partial.open(mode) as out:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                have += len(chunk)
                if have > file.size:
                    out.close()
                    partial.unlink()
                    raise DownloadError("broken", f"{file.dest}: the server sent more than "
                                                  f"{file.size} bytes")
                out.write(chunk)
                digest.update(chunk)
                tracker.advance(len(chunk))
            out.flush()
            os.fsync(out.fileno())
    if have < file.size:
        # http.client returns an empty read, not an error, when the connection closes early.
        raise DownloadError("network", f"{file.dest}: the connection closed at {have} of "
                                       f"{file.size} bytes")
    _finish(partial, destination, file, digest.hexdigest())
    tracker.end_file(file)


def _finish(partial: Path, destination: Path, file: ModelFile, digest: str) -> None:
    if digest != file.sha256:
        # Kept, it would be resumed from its end and fail the same way on every start.
        partial.unlink(missing_ok=True)
        raise DownloadError("broken", f"{file.dest} failed its SHA-256 check (got {digest}).")
    _replace_when_free(partial, destination)


def _classify(error: BaseException) -> DownloadError | None:
    if isinstance(error, DownloadError):
        return error
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (408, 429) or error.code >= 500:
            return DownloadError("busy", f"the server answered {error.code}")
        return DownloadError("blocked", f"the server answered {error.code}")
    if isinstance(error, OSError) and _disk_full(error):
        return DownloadError("disk", "The disk is full. Free some space, then try again.")
    if isinstance(error, (OSError, http.client.HTTPException)):
        return DownloadError("network", f"{type(error).__name__}: {error}")
    return None


def _disk_full(error: OSError) -> bool:
    # ENOSPC, and ERROR_HANDLE_DISK_FULL / ERROR_DISK_FULL on Windows.
    return error.errno == 28 or getattr(error, "winerror", None) in (39, 112)


# ---------------------------------------------------------------- one download at a time


@contextlib.contextmanager
def download_lock(root: Path) -> Iterator[None]:
    """Held for a whole `ensure`, so two processes never write the same .part file. The OS
    drops it when the process ends, however it ends."""
    root.mkdir(parents=True, exist_ok=True)
    handle = (root / LOCK_FILE).open("a+b")
    try:
        try:
            if WINDOWS:
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise AlreadyRunning(f"another process is downloading into {root}") from error
        try:
            yield
        finally:
            if WINDOWS:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def download_running(root: Path) -> bool:
    """True while another process holds the download lock."""
    try:
        with download_lock(root):
            return False
    except AlreadyRunning:
        return True


# ---------------------------------------------------------------- what is on disk


def read_state(root: Path) -> dict[str, str]:
    """dest -> SHA-256 of each file verified in place. A record that does not parse reads as
    empty, which only costs hashing the files once more."""
    try:
        return dict(json.loads((root / STATE_FILE).read_text(encoding="utf-8"))["files"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def write_state(root: Path, state: dict[str, str]) -> None:
    text = json.dumps({"files": dict(sorted(state.items()))}, indent=2) + "\n"
    _write_atomically(root / STATE_FILE, text.encode("utf-8"))


def read_status(root: Path) -> dict[str, object]:
    try:
        return dict(json.loads((root / STATUS_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def _write_atomically(path: Path, data: bytes) -> None:
    """Beside the real file and renamed over it, so a power cut mid-write leaves the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    _replace_when_free(temporary, path)


def _replace_when_free(source: Path, target: Path) -> None:
    """An antivirus scanner or the search indexer opens a freshly written file the moment it
    closes, and Windows refuses the rename until it lets go, usually within a second or two.
    Waiting that out beats failing a 1.3 GB download at its last step."""
    for tries in range(10):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if tries == 9:
                raise
            time.sleep(0.5)


def _partial_path(root: Path, file: ModelFile) -> Path:
    destination = root / file.dest
    return destination.with_name(destination.name + ".part")


def _partial_size(root: Path, file: ModelFile) -> int:
    try:
        return _partial_path(root, file).stat().st_size
    except OSError:
        return 0


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_of(path: Path, cancel: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    _hash_file_into(digest, path, cancel)
    return digest.hexdigest()


def _hash_file_into(digest: hashlib._Hash, path: Path, cancel: threading.Event | None) -> None:
    with path.open("rb") as source:
        while chunk := source.read(4 * CHUNK):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            digest.update(chunk)


def _range_total(value: str | None) -> int | None:
    """N from `bytes */N`, the Content-Range of a 416."""
    try:
        return int(str(value).strip().rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return None


def _content_range(value: str | None) -> tuple[int | None, int | None]:
    """(start, total) from `bytes start-end/total`."""
    try:
        spec, total = str(value).strip().removeprefix("bytes ").split("/", 1)
        return int(spec.split("-", 1)[0]), (None if total == "*" else int(total))
    except ValueError:
        return None, None


def _gb(size: int) -> str:
    return f"{size / 1024**3:.1f} GB"


# ---------------------------------------------------------------- progress


class _Tracker:
    """Adds up this run's bytes on disk and tells `progress` and download-status.json, at most
    twice a second, and always when something changes."""

    def __init__(self, root: Path, progress: Callable[[Progress], None] | None) -> None:
        self.root = root
        self.progress = progress
        self.total = 0
        self.finished = 0  # bytes of files this run completed
        self.parked = 0  # partial files from before, of files not started yet
        self.starting: dict[str, int] = {}
        self.current = 0
        self.received = 0  # bytes that arrived in this run
        self.label = ""
        self.attempt = 1
        self.trouble: str | None = None
        self.reported = 0.0

    def checking(self, label: str) -> None:
        self.label = label
        self._report(force=True, checking=True)

    def begin_run(self, work: list[ModelFile]) -> None:
        self.total = sum(file.size for file in work)
        self.starting = {file.dest: _partial_size(self.root, file) for file in work}
        self.parked = sum(self.starting.values())
        if work:
            resumed = f", resuming {self.parked / 1e6:.0f} MB from before" if self.parked else ""
            log.info("downloading %s files, %.0f MB%s", len(work), self.total / 1e6, resumed)

    def begin_file(self, file: ModelFile, label: str, have: int, attempt: int,
                   trouble: str | None) -> None:
        self.parked -= self.starting.pop(file.dest, 0)
        self.current, self.label, self.attempt, self.trouble = have, label, attempt, trouble
        if attempt == 1:
            log.info("%s: %s, %s", file.dest, f"{file.size / 1e6:.0f} MB",
                     f"resuming at {have / 1e6:.0f} MB" if have else "from the start")
        self._report(force=True)

    def restart_file(self) -> None:
        self.current = 0
        self._report(force=True)

    def advance(self, size: int) -> None:
        self.current += size
        self.received += size
        self._report()

    def end_file(self, file: ModelFile) -> None:
        self.finished += file.size
        self.current = 0
        self._report(force=True)

    def finish(self, state: str, message: str, trouble: str | None = None) -> None:
        self._write_status(state, message, trouble)

    def _done(self) -> int:
        return self.finished + self.current + self.parked

    def _report(self, force: bool = False, checking: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.reported < REPORT_EVERY_S:
            return
        self.reported = now
        if self.progress is not None:
            self.progress(Progress(done=self._done(), total=self.total, label=self.label,
                                   attempt=self.attempt, trouble=self.trouble, checking=checking))
        self._write_status("checking" if checking else "downloading", "", self.trouble)

    def _write_status(self, state: str, message: str, trouble: str | None) -> None:
        status = {
            "state": state, "done_bytes": self._done(), "total_bytes": self.total,
            "item": self.label, "attempt": self.attempt, "trouble": trouble, "message": message,
            "pid": os.getpid(), "updated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        # Best effort, and never waited for: a reader holding the file open on Windows refuses
        # the rename for a moment, and the next report a moment later writes it anyway.
        temporary = self.root / (STATUS_FILE + ".tmp")
        try:
            temporary.write_text(json.dumps(status) + "\n", encoding="utf-8")
            os.replace(temporary, self.root / STATUS_FILE)
        except OSError:
            pass
