"""MITRA updates itself (#149): it asks the release feed for a newer version, checks what CI
signed, downloads and unpacks it beside the running one, and sets it as `next` in current.json.
The starter (start\\aitutor_start.py) tries it at the next start and goes back if it fails.

    feed     GET <update_endpoint>?install_id=&version=&platform=windows&variant=&channel=
             &runtimes=&skip=   (channel: dev or prod, launcher.json's update_channel)
             204: nothing for this laptop; 200: {"manifest_contract": 1, "release_json": "...",
             "signature": "<base64 Ed25519 over release_json's UTF-8 bytes>", "url": "https://..."}
    key      <app>\\config\\release_key.json, {"ed25519_public_key": "<base64, 32 bytes>"}
    zip      manifest.json at its root, {"files": {"<path>": "<sha256>"}}, and every file it names
    data     <data>\\updates\\status.json (this file writes it), apply.json (Update now; the
             backend writes it), bad.json (the starter's), download\\ (the zip, resumed)

Every check, in the order of the shared contract, either fails (status `failed`, checked again in
15 minutes, or in 3 hours when waiting cannot help) or skips (nothing to do, checked again in 3
hours). A release this laptop can never take in Phase 1 (one that changes a model file in place)
goes into <data>\\updates\\skip.json, which this file owns, and is sent in `skip=`. Nothing is
unpacked or staged until the signature, the version, the runtime and the zip's SHA-256 all hold,
and nothing of the running version is ever touched. Windows only: the launcher starts
UpdateWorker there alone. Standard library, plus `cryptography` from the runtime for the
signature.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

import aitutor_models as models

CONTRACT = 1
EVERY_S = 3 * 60 * 60
AFTER_FAILURE_S = 15 * 60
FEED_TIMEOUT_S = 30  # each read; the whole answer gets twice that
MAX_FEED_BYTES = 1024 * 1024
RESTART = 75  # the launcher's exit code that asks the starter for a fresh start
NAME = r"[0-9A-Za-z][0-9A-Za-z.+_-]*"  # what the starter accepts after app- and runtime-

log = logging.getLogger("launcher")


class Failed(Exception):
    """A check that failed: status `failed`, and another check in 15 minutes."""


class Refused(Failed):
    """A failed check that waiting cannot fix (no key, a release for another variant): status
    `failed`, but the next check in 3 hours."""


class Skip(Exception):
    """Nothing to do now: no newer version this laptop can take."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The feed gets the gateway token, which a redirect must never carry elsewhere."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None  # urllib then raises HTTPError with the 3xx code


_feed = threading.local()  # the sockets of this thread's feed request, for its deadline


def _feed_connect(address: tuple[str, int], timeout: float | None = None,
                  source_address: tuple[str, int] | None = None) -> socket.socket:
    connection = models._connect(address, timeout, source_address)  # noqa: SLF001
    _feed.sockets.append(connection)
    return connection


class _FeedHTTP(http.client.HTTPConnection):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._create_connection = _feed_connect


class _FeedHTTPS(http.client.HTTPSConnection):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._create_connection = _feed_connect


class _FeedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_FeedHTTP, req)


class _FeedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_FeedHTTPS, req, context=self._context)


def feed_opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
    """No redirects, and connections whose sockets the feed's deadline can cut."""
    return urllib.request.build_opener(*handlers, NoRedirect(), _FeedHTTPHandler,
                                       _FeedHTTPSHandler)


FEED_OPENER = feed_opener()


# ---------------------------------------------------------------- versions (Shyam's SemVer)

_SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def parse_semver(value: object) -> tuple[int, int, int, tuple[str, ...]]:
    match = _SEMVER.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise Failed(f"invalid Semantic Version: {value!r}")
    prerelease = tuple(match.group(4).split(".")) if match.group(4) else ()
    if any(part.isdigit() and len(part) > 1 and part.startswith("0") for part in prerelease):
        raise Failed(f"invalid Semantic Version: {value!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3)), prerelease


def compare_semver(left: object, right: object) -> int:
    """-1, 0 or 1 by SemVer precedence (1.0.10 > 1.0.9); build metadata is ignored."""
    *a_core, a_pre = parse_semver(left)
    *b_core, b_pre = parse_semver(right)
    if a_core != b_core:
        return -1 if a_core < b_core else 1
    if not a_pre or not b_pre:  # a release comes after its pre-releases
        return bool(b_pre) - bool(a_pre)
    for a_part, b_part in zip(a_pre, b_pre, strict=False):
        if a_part == b_part:
            continue
        if a_part.isdigit() and b_part.isdigit():
            return -1 if int(a_part) < int(b_part) else 1
        if a_part.isdigit() != b_part.isdigit():
            return -1 if a_part.isdigit() else 1
        return -1 if a_part < b_part else 1
    return (len(a_pre) > len(b_pre)) - (len(a_pre) < len(b_pre))


# ---------------------------------------------------------------- strict input


def strict_json(text: str | bytes) -> object:
    """JSON with no NaN or Infinity and no key given twice."""
    def no_constant(value: str) -> object:
        raise ValueError(f"invalid JSON constant: {value}")

    def no_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError("a JSON key is given twice")
        return dict(pairs)

    try:
        return json.loads(text, parse_constant=no_constant, object_pairs_hook=no_duplicates)
    except (ValueError, UnicodeDecodeError) as error:
        raise Failed(f"not valid JSON: {error}") from error


def checked_url(value: object, what: str) -> str:
    """An HTTPS address with no credentials or fragment (Shyam's _https_url); plain HTTP only
    to this laptop itself, for a local test feed."""
    if not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 for c in value):
        raise Failed(f"{what} is not a valid address")
    parts = urllib.parse.urlsplit(value)
    try:
        host = parts.hostname
    except ValueError as error:
        raise Failed(f"{what} is not a valid address") from error
    if not host or parts.username is not None or parts.password is not None or parts.fragment:
        raise Failed(f"{what} is not a valid address")
    if parts.scheme.lower() != "https" and not (parts.scheme.lower() == "http" and local(host)):
        raise Failed(f"{what} is not HTTPS")
    return value


def local(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_release(text: str) -> dict:
    """release.json as CI made it: strings and integers only."""
    release = strict_json(text)
    if not isinstance(release, dict) or any(
            type(value) not in (str, int) for value in release.values()):
        raise Failed("release.json holds something other than strings and integers")
    for key in ("version", "platform", "variant", "runtime_id", "sha256"):
        if type(release.get(key)) is not str:
            raise Failed(f"release.json has no {key}")
    if not re.fullmatch(r"[0-9a-f]{64}", release["sha256"]):
        raise Failed("release.json's sha256 is not a SHA-256")
    if type(release.get("size_bytes")) is not int or release["size_bytes"] <= 0:
        raise Failed("release.json's size_bytes is not a size")
    if not re.fullmatch(NAME, release["runtime_id"]):
        raise Failed("release.json's runtime_id is not a runtime name")
    if any(release[key] != release[key].lower() for key in ("version", "runtime_id")):
        raise Failed("release.json's version and runtime_id must be lowercase")  # NTFS ignores case
    parse_semver(release["version"])
    if release.get("min_supported_version"):
        parse_semver(release["min_supported_version"])
    return release


def verify(key_file: Path, release_json: str, signature: str) -> None:
    """The Ed25519 signature over release_json's exact bytes, under this version's own key."""
    try:
        raw = json.loads(key_file.read_text(encoding="utf-8-sig"))["ed25519_public_key"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"updates are refused: no release key ({error})") from error
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as error:
        raise Refused(f"updates are refused: {error}") from error
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(raw, validate=True))
        key.verify(base64.b64decode(signature, validate=True), release_json.encode("utf-8"))
    except (InvalidSignature, ValueError, TypeError) as error:
        raise Failed("the release's signature is not valid") from error


# ---------------------------------------------------------------- files


def write_json(path: Path, value: dict) -> None:
    """Whole or not at all, as the starter writes current.json: a unique temp file, then
    os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    with part.open("w", encoding="utf-8") as out:
        json.dump(value, out, indent=2)
        out.flush()
        os.fsync(out.fileno())
    os.replace(part, path)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def stable_id(updates: Path) -> str:
    """A random id saved once in <data>\\updates\\install_id, for a laptop without
    laptop_id(): the rollout bucket must not change at every start."""
    path = updates / "install_id"
    with contextlib.suppress(OSError):
        if re.fullmatch(r"[0-9a-f-]{32,36}", saved := path.read_text(encoding="utf-8").strip()):
            return saved
    made = str(uuid.uuid4())
    with contextlib.suppress(OSError):
        updates.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"install_id.{os.getpid()}.part")
        part.write_text(made, encoding="utf-8")
        os.replace(part, path)
    return made


def safe_name(name: str) -> bool:
    """A relative path inside the folder: no absolute path, drive, `..`, backslash or stream."""
    parts = PurePosixPath(name).parts
    return bool(parts) and not (
        PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive or "\\" in name
        or ":" in name or any(part in ("..", ".") for part in parts))


def unpack(zip_path: Path, target: Path) -> None:
    """Unpacks the zip into `target` (which must not exist), refusing absolute paths, `..` and
    links, and checks every file against manifest.json: nothing missing, nothing extra."""
    with zipfile.ZipFile(zip_path) as archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        names = [info.filename for info in archive.infolist()]
        for info in archive.infolist():
            if not safe_name(info.filename.rstrip("/")):
                raise Failed(f"the zip holds an unsafe path: {info.filename!r}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise Failed(f"the zip holds a link: {info.filename!r}")
        if len({name.rstrip("/").lower() for name in names}) != len(names):
            raise Failed("the zip names a file twice")
        try:
            listed = strict_json(archive.read("manifest.json"))["files"]  # type: ignore[index]
        except (KeyError, TypeError) as error:
            raise Failed("the zip has no manifest.json listing its files") from error
        if not isinstance(listed, dict) or not all(
                isinstance(value, str) and safe_name(key) for key, value in listed.items()):
            raise Failed("manifest.json is not a list of files")
        present = {info.filename for info in entries} - {"manifest.json"}
        if present != set(listed):
            missing, extra = sorted(set(listed) - present), sorted(present - set(listed))
            raise Failed(f"the zip does not match its manifest: missing {missing[:3]}, "
                         f"extra {extra[:3]}")
        needed = sum(info.file_size for info in entries) + models.DISK_MARGIN
        if shutil.disk_usage(target.parent).free < needed:
            raise Failed(f"not enough free disk to unpack ({needed // 1024**2} MB needed)")
        target.mkdir()
        for info in entries:
            destination = target.joinpath(*PurePosixPath(info.filename).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with archive.open(info) as source, destination.open("wb") as out:
                while chunk := source.read(models.CHUNK):
                    digest.update(chunk)
                    out.write(chunk)
            if info.filename != "manifest.json" and digest.hexdigest() != listed[info.filename]:
                raise Failed(f"{info.filename} does not match its SHA-256 in manifest.json")


def remove(path: Path) -> None:
    """A folder and what is in it; a link (or junction) only as a link, a file as a file."""
    if path.is_symlink() or os.path.isjunction(path) or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def pair(state: dict, key: str) -> dict:
    value = state.get(key)
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------- the updater


@dataclass
class Updater:
    install: Path  # the folder with current.json, start\, app-*\, runtime-*\
    app: Path  # the running version's folder
    runtime: Path  # the running version's runtime folder
    data: Path
    endpoint: str
    variant: str  # online or lite
    install_id: str
    channel: str = "prod"  # dev or prod: which releases the feed offers (update_channel)
    token: Callable[[], str | None] = lambda: None
    skip_groups: frozenset[str] = frozenset()  # lite leaves out the chat model
    models_dir: Path | None = None
    cancel: threading.Event = field(default_factory=threading.Event)

    @property
    def updates(self) -> Path:
        return self.data / "updates"

    @property
    def version(self) -> str:
        return str(read_json(self.app / "config" / "app.json").get("version", ""))

    def bad(self) -> list[str]:
        apps = read_json(self.updates / "bad.json").get("apps")
        return [app for app in apps if isinstance(app, str)] if isinstance(apps, list) else []

    def skipped(self) -> list[str]:
        """The versions skip.json lists: releases this laptop cannot take in Phase 1."""
        versions = read_json(self.updates / "skip.json").get("versions")
        return [v for v in versions if isinstance(v, str)] if isinstance(versions, list) else []

    def skip_for_good(self, version: str) -> None:
        if version not in (versions := self.skipped()):
            write_json(self.updates / "skip.json", {"versions": [*versions, version]})

    def runtimes(self) -> list[str]:
        return sorted(path.name.removeprefix("runtime-") for path in self.install.glob("runtime-*")
                      if path.is_dir() and re.fullmatch(f"runtime-{NAME}", path.name))

    def status(self, state: str, version: str | None = None, error: str | None = None) -> None:
        write_json(self.updates / "status.json", {
            "state": state, "version": version,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "error": error})

    def reset_status(self) -> None:
        """At start: a version that is not newer than the running one is never offered again."""
        status = read_json(self.updates / "status.json")
        if not status:
            return
        try:
            stale = compare_semver(status.get("version"), self.version) <= 0
        except Failed:
            stale = True
        if stale:
            write_json(self.updates / "status.json", {**status, "state": "idle", "version": None,
                                                      "error": None})

    def check(self) -> str:
        """One check, to the end: "staged", "skip", "failed" or "stopped"."""
        state = read_json(self.install / "current.json")
        if pair(state, "current").get("app") != self.app.name or state.get("next"):
            log.info("update check skipped: a new version is on trial or staged already")
            return "skip"  # and status.json stays as it is: `ready` keeps its banner (keep_ready)
        version = None
        try:
            self.status("checking")
            release, url = self.ask()
            version = release["version"]
            self.stage(release, url)
            return "staged"
        except Skip as why:
            log.info("update.skipped: %s", why)
            self.status("idle")
            return "skip"
        except models.Cancelled:
            self.status("idle")
            return "stopped"
        except Refused as error:
            log.warning("update.failed %s: %s", version or "", error)
            self.status("failed", version, str(error)[:200])
            return "refused"
        except Exception as error:  # noqa: BLE001 - whatever stops a check is a failed one
            log.warning("update.failed %s: %s", version or "", error)
            self.status("failed", version, str(error)[:200])
            return "failed"

    def ask(self) -> tuple[dict, str]:
        """The feed's answer, through contract checks 1 to 5."""
        key = self.app / "config" / "release_key.json"
        if not key.is_file():
            raise Refused(f"updates are refused: {key} is missing")
        query = urllib.parse.urlencode({
            "install_id": self.install_id, "version": self.version, "platform": "windows",
            "variant": self.variant, "channel": self.channel,
            "runtimes": ",".join(self.runtimes()),
            "skip": ",".join([*(app.removeprefix("app-") for app in self.bad()),
                              *self.skipped()])})
        request = urllib.request.Request(
            f"{checked_url(self.endpoint, 'update_endpoint')}?{query}",
            headers={"User-Agent": models.USER_AGENT, "Accept": "application/json"})
        if token := self.token():
            request.add_header("Authorization", f"Bearer {token}")
        # FEED_TIMEOUT_S bounds each read; a feed that trickles its headers or its body is cut
        # off at twice that, by shutting its sockets from a timer.
        sockets: list[socket.socket] = []
        _feed.sockets, late = sockets, threading.Event()

        def cut() -> None:
            late.set()
            for connection in sockets:
                with contextlib.suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)

        timer = threading.Timer(2 * FEED_TIMEOUT_S, cut)
        timer.start()
        try:
            with FEED_OPENER.open(request, timeout=FEED_TIMEOUT_S) as response:
                if late.is_set():  # cut off in its headers, which then end early
                    raise Failed("the feed took too long to answer")
                if response.status == 204:
                    raise Skip("no update for this laptop")
                if not response.headers.get_content_type() == "application/json":
                    raise Failed(f"the feed answered {response.headers.get_content_type()}")
                body = b""
                while len(body) <= MAX_FEED_BYTES and (chunk := response.read1(65536)):
                    body += chunk
            if late.is_set():
                raise Failed("the feed took too long to answer")
            if len(body) > MAX_FEED_BYTES:
                raise Failed("the feed's answer is too long")
            answer = strict_json(body)
        except urllib.error.HTTPError as error:
            raise Failed(f"the feed answered {error.code}") from error
        except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
            if late.is_set():
                raise Failed("the feed took too long to answer") from error
            raise Failed(f"the feed cannot be reached: {error}") from error
        finally:
            timer.cancel()
        if not isinstance(answer, dict):
            raise Failed("the feed's answer is not an object")
        if answer.get("manifest_contract") != CONTRACT:
            log.info("update.unknown_contract %r", answer.get("manifest_contract"))
            raise Skip(f"the feed speaks contract {answer.get('manifest_contract')!r}")
        text, signature = answer.get("release_json"), answer.get("signature")
        if not isinstance(text, str) or not isinstance(signature, str):
            raise Failed("the feed's answer has no release_json or signature")
        verify(key, text, signature)  # 1
        release = parse_release(text)
        if release["platform"] != "windows" or release["variant"] != self.variant:  # 2
            raise Refused(f"the release is for {release['platform']} {release['variant']}")
        if compare_semver(release["version"], self.version) <= 0:
            raise Skip(f"{release['version']} is not newer than {self.version}")
        minimum = release.get("min_supported_version")
        if minimum and compare_semver(self.version, minimum) < 0:  # 3
            raise Skip(f"{self.version} is below {minimum}: install the new version by hand")
        if f"app-{release['version']}" in self.bad():  # 4
            raise Skip(f"{release['version']} failed here before")
        if release["version"] in self.skipped():
            raise Skip(f"{release['version']} changes what this laptop has (skip.json)")
        if not (self.install / f"runtime-{release['runtime_id']}").is_dir():  # 5
            log.info("update.needs_runtime %s needs runtime-%s", release["version"],
                     release["runtime_id"])
            raise Skip(f"{release['version']} needs a runtime this laptop does not have")
        return release, checked_url(answer.get("url"), "the package address")

    def stage(self, release: dict, url: str) -> None:
        """Contract checks 6 to 9: download, unpack, models, `next`."""
        version, app = release["version"], f"app-{release['version']}"
        log.info("update.available %s", version)
        self.status("downloading", version)
        folder = self.updates / "download"
        zip_name = f"{app}.zip"
        if folder.is_dir():  # an earlier version's partial download is of no use now
            kept = (zip_name, f"{zip_name}.part", models.LOCK_FILE, models.STATE_FILE,
                    models.STATUS_FILE)
            for leftover in folder.iterdir():
                if leftover.name not in kept:
                    remove(leftover)
        package = models.ModelFile(url=url, dest=zip_name, size=release["size_bytes"],
                                   sha256=release["sha256"])
        models.ensure(folder, [models.Group(id="app", label="the new version", files=(package,),
                                            writes=())], cancel=self.cancel)  # 6
        log.info("update.downloaded %s", version)
        partial, target = self.install / f"{app}.partial", self.install / app
        remove(partial)
        try:
            unpack(folder / zip_name, partial)  # 7
            written = read_json(partial / "config" / "app.json")
            if (written.get("version"), written.get("runtime_id")) != (version,
                                                                      release["runtime_id"]):
                raise Failed(f"the package's config/app.json is not {version} on its runtime")
            if app.casefold() in self.named():
                raise Failed(f"{app} is named in current.json already")
            groups = models.load_groups(partial / "config" / "models.json", self.skip_groups)
            if changed := self.changed_models(groups):
                log.info("update.needs_model_change %s changes %s", version, changed[:3])
                self.skip_for_good(version)
                raise Skip(f"{version} changes model files this version uses, such as "
                           f"{changed[0]}")
            remove(target)  # a leftover, never a version current.json names
            os.replace(partial, target)
        except Skip:
            remove(partial)
            with contextlib.suppress(OSError):
                remove(folder)  # a zip that can never be staged is of no use
            raise
        except BaseException:
            remove(partial)
            raise
        models.ensure(self.models_dir or self.data / "models", groups, cancel=self.cancel)  # 8
        state = read_json(self.install / "current.json")  # 9: as it is now
        if not state.get("current"):
            raise Failed("current.json cannot be read")
        write_json(self.install / "current.json", {**state, "next": {
            "app": app, "runtime": f"runtime-{release['runtime_id']}", "tries": 0}})
        log.info("update.staged %s", app)
        # Staged: what follows is tidying, and must not report the check failed. keep_ready()
        # runs again on every tick of the worker, so the banner shows even if this one fails.
        for tidy in (self.keep_ready, lambda: remove(folder), self.housekeeping, self.keep_ready):
            try:
                tidy()
            except Exception as error:  # noqa: BLE001
                log.warning("after staging %s: %s", app, error)

    def changed_models(self, groups: list[models.Group]) -> list[str]:
        """The model files, and generated files such as an Ollama tag's manifest, the new
        version pins differently at a path the running version uses: replacing them in place
        would leave nothing for the starter to go back to."""
        try:
            running = models.load_groups(self.app / "config" / "models.json", self.skip_groups)
        except FileNotFoundError:
            return []
        pinned = {item.dest: item.sha256 for group in running
                  for item in (*group.files, *group.writes)}  # an Ollama tag's manifest too
        return sorted(item.dest for group in groups for item in (*group.files, *group.writes)
                      if pinned.get(item.dest, item.sha256) != item.sha256)

    def keep_ready(self) -> None:
        """status.json says `ready` while a version this one staged waits in `next`."""
        state = read_json(self.install / "current.json")
        staged = pair(state, "next").get("app")
        if pair(state, "current").get("app") != self.app.name or not isinstance(staged, str):
            return
        version = staged.removeprefix("app-")
        status = read_json(self.updates / "status.json")
        if (status.get("state"), status.get("version")) != ("ready", version):
            self.status("ready", version)

    def named(self) -> set[str]:
        """The running pair, and the folders current.json names (current, previous, next)."""
        state = read_json(self.install / "current.json")
        return {name.casefold() for name in (self.app.name, self.runtime.name, *(
            str(pair(state, key).get(name)) for key in ("current", "previous", "next")
            for name in ("app", "runtime")))}  # NTFS ignores case

    def housekeeping(self) -> None:
        """Keeps the app and runtime folders current.json names, and the running pair."""
        keep = self.named()
        for path in [*self.install.glob("app-*"), *self.install.glob("runtime-*")]:
            if path.name.casefold() not in keep and (path.is_dir() or path.is_symlink()):
                try:
                    remove(path)
                    log.info("update.removed %s", path.name)
                except OSError as error:
                    log.warning("could not remove %s: %s", path.name, error)

    def take_apply(self) -> bool:
        """True once Update now asked for the ready version; apply.json is removed either way."""
        apply = self.updates / "apply.json"
        if not apply.exists():
            return False
        ready = read_json(self.updates / "status.json").get("state") == "ready"
        apply.unlink(missing_ok=True)
        if ready:
            log.info("update.apply_requested")
        else:
            log.info("apply.json ignored: no version is ready")
        return ready


# ---------------------------------------------------------------- the schedule


class UpdateWorker:
    """Checks every EVERY_S, or AFTER_FAILURE_S after a failure. The first check waits until
    `ready()` (the window is open and the models are in place); no check starts while
    `downloading()` (a model download). Watches apply.json each tick and calls `on_apply`."""

    def __init__(self, updater: Updater, ready: Callable[[], bool],
                 downloading: Callable[[], bool], on_apply: Callable[[], None],
                 clock: Callable[[], float] = time.monotonic, tick: float = 1.0) -> None:
        self.updater, self.ready, self.downloading = updater, ready, downloading
        self.on_apply, self.clock, self.tick = on_apply, clock, tick
        self.due: float | None = None
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.run, name="update", daemon=True)

    def start(self) -> None:
        try:
            self.updater.reset_status()
        except Exception as error:  # noqa: BLE001 - a full disk must not stop MITRA starting
            log.warning("update.failed: cannot reset status.json: %s", error)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.updater.cancel.set()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=5)

    def run(self) -> None:
        while not self.stopping.wait(self.tick):
            try:
                if self.step():
                    return
            except Exception:  # noqa: BLE001 - the next tick tries again
                log.exception("update.failed: the update check stopped")
                self.due = self.clock() + AFTER_FAILURE_S

    def step(self) -> bool:
        """One tick; True once Update now was asked for."""
        with contextlib.suppress(Exception):
            self.updater.keep_ready()
        if self.updater.take_apply():
            self.on_apply()
            return True
        if self.due is None and self.ready():
            self.due = self.clock()
        if self.due is None or self.clock() < self.due or self.downloading():
            return False
        outcome = self.updater.check()
        self.due = self.clock() + (AFTER_FAILURE_S if outcome == "failed" else EVERY_S)
        return False
