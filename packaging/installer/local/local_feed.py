"""A release feed on this laptop, for testing MITRA's self-update without GitHub or Supabase (#149).

It answers the updater exactly as supabase/functions/tutor-release does, and serves the app
package itself, over plain HTTP on 127.0.0.1 (the updater allows HTTP only to this laptop):

    GET /tutor-release?install_id=&version=&platform=windows&variant=&runtimes=&skip=
        204  nothing newer (or every newer one is paused, skipped, or needs another runtime)
        200  {"manifest_contract": 1, "release_json": "...", "signature": "...", "url": "..."}
    GET /files/<folder>/<zip>      the package, with Range, so an interrupted download resumes

It offers the folders in --releases that build-local.ps1 fills, one per version:

    build/local-releases/1.0.2/  AITutor-app-1.0.2-<commit>-windows.zip
                                 release-online.json, release-online.json.sig  (and -lite)
                                 PAUSED   (optional: an empty file here pauses this version)

Standard library only:

    uv run --no-project --python 3.12 python packaging/installer/local/local_feed.py   # port 8765
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
CHUNK = 1024 * 1024


def parse(version: str | None) -> tuple[int, ...] | None:
    return tuple(map(int, version.split("."))) if version and VERSION.match(version) else None


def releases(root: Path, variant: str) -> list[dict]:
    """Every signed release for this variant: its text, signature, zip and switches."""
    found = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        text_file = folder / f"release-{variant}.json"
        sig_file = folder / f"release-{variant}.json.sig"
        zips = sorted(folder.glob("AITutor-app-*-windows.zip"))
        if not (text_file.is_file() and sig_file.is_file() and zips):
            continue
        text = text_file.read_text(encoding="utf-8")  # the exact bytes that were signed
        release = json.loads(text)
        found.append({"folder": folder.name, "text": text, "release": release,
                      "signature": sig_file.read_text(encoding="ascii").strip(),
                      "zip": zips[-1].name, "paused": (folder / "PAUSED").exists()})
    return found


def pick(found: list[dict], installed: tuple[int, ...], runtimes: set[str] | None,
         skip: set[str]) -> tuple[dict | None, list[str]]:
    """The newest release this laptop may take, as tutor-release picks it, and why others lost."""
    why = []
    candidates = []
    for item in found:
        release = item["release"]
        version = parse(release.get("version"))
        name = release.get("version")
        if version is None or version <= installed:
            why.append(f"{name}: not newer")
        elif name in skip:
            why.append(f"{name}: the laptop skips it (rolled back or skip.json)")
        elif runtimes is not None and release.get("runtime_id") not in runtimes:
            why.append(f"{name}: needs runtime-{release.get('runtime_id')}, laptop has {sorted(runtimes)}")
        elif item["paused"]:
            why.append(f"{name}: paused")
        elif (minimum := parse(release.get("min_supported_version"))) and installed < minimum:
            why.append(f"{name}: laptop is below min_supported_version {minimum}")
        else:
            candidates.append((version, item))
    if not candidates:
        return None, why
    return max(candidates, key=lambda c: c[0])[1], why


class Feed(BaseHTTPRequestHandler):
    root: Path
    port: int

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[feed] {self.address_string()} {fmt % args}", flush=True)

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        url = urllib.parse.urlsplit(self.path)
        if url.path.rstrip("/") == "/tutor-release":
            self.feed(urllib.parse.parse_qs(url.query))
        elif url.path.startswith("/files/"):
            self.file(urllib.parse.unquote(url.path.removeprefix("/files/")))
        else:
            self.reply(404, {"error": {"message": "not here"}})

    def do_HEAD(self) -> None:  # noqa: N802 - publish-local.ps1 checks the package is served
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/files/"):
            self.file(urllib.parse.unquote(path.removeprefix("/files/")), head=True)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def reply(self, status: int, body: dict | None = None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def feed(self, query: dict[str, list[str]]) -> None:
        one = lambda name: (query.get(name) or [""])[0]  # noqa: E731
        installed = parse(one("version"))
        variant = one("variant")
        if installed is None or variant not in ("online", "lite") or one("platform") != "windows":
            self.reply(400, {"error": {"message": "expected version, platform=windows, variant"}})
            return
        runtimes = set(one("runtimes").split(",")) if one("runtimes") else None
        skip = set(one("skip").split(",")) if one("skip") else set()
        chosen, why = pick(releases(self.root, variant), installed, runtimes, skip)
        print(f"[feed] laptop {one('install_id')} on {one('version')} ({variant}), "
              f"runtimes={sorted(runtimes or [])} skip={sorted(skip)}", flush=True)
        for line in why:
            print(f"[feed]   left out {line}", flush=True)
        if chosen is None:
            print("[feed]   -> 204 no update", flush=True)
            self.reply(204)
            return
        url = f"http://127.0.0.1:{self.port}/files/{chosen['folder']}/{chosen['zip']}"
        print(f"[feed]   -> 200 offer {chosen['release']['version']}: {url}", flush=True)
        self.reply(200, {"manifest_contract": 1, "release_json": chosen["text"],
                         "signature": chosen["signature"], "url": url})

    def file(self, relative: str, head: bool = False) -> None:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or not path.is_file() or path.suffix != ".zip":
            self.reply(404, {"error": {"message": "no such package"}})
            return
        size = path.stat().st_size
        start = 0
        match = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
        if match:
            start = int(match.group(1))
            if start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(size - start))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        if head:
            return
        with path.open("rb") as source:
            source.seek(start)
            while chunk := source.read(CHUNK):
                try:
                    self.wfile.write(chunk)
                except (ConnectionError, OSError):
                    print(f"[feed] download of {path.name} cut at a byte past {start}", flush=True)
                    return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--releases", type=Path, default=REPO / "build" / "local-releases")
    args = parser.parse_args(argv)
    Feed.root, Feed.port = args.releases.resolve(), args.port
    Feed.root.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Feed)
    print(f"Local MITRA release feed on http://127.0.0.1:{args.port}/tutor-release", flush=True)
    print(f"Offering what is in {Feed.root}:", flush=True)
    for variant in ("online",):
        for item in releases(Feed.root, variant):
            state = "PAUSED" if item["paused"] else "live"
            print(f"  {item['release']['version']} ({state}) {item['zip']}", flush=True)
    print("Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
