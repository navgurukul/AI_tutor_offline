"""Opens the log viewer with this machine's logs already loaded (08 §6).

    python -m ai_tutor.api.telemetry.viewer [--log-dir DIR] [--port N] [--no-browser]

A page opened from disk may not read a folder until someone picks it there: browsers forbid it.
This serves the viewer and the log directory, read-only, on loopback, so the page opens with the
logs in it and can follow them as they grow. It uses the standard library only, so it runs with
tutor-api stopped, and on an installed laptop's bundled Python.

The page reads `logs/index.json` (the folder and its files), then `logs/<name>`. Only files
directly in the log directory are served, and only to a page on this address: the Host check
keeps another website from reaching them through DNS rebinding.
"""

import argparse
import json
import os
import sys
import webbrowser
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import unquote, urlsplit

VIEWER = "log-viewer.html"

_HERE = Path(__file__).resolve()
_BACKEND = _HERE.parents[4]


def default_log_dir(environ: Mapping[str, str] = os.environ) -> Path:
    """The folder tutor-api writes to: AITUTOR_LOG_DIR (02 §8), else backend/logs in a checkout,
    else the installed app's logs folder (08 §2)."""
    named = environ.get("AITUTOR_LOG_DIR")
    if named:
        return Path(named).expanduser()
    if (_BACKEND / "pyproject.toml").is_file():
        return _BACKEND / "logs"
    return Path(environ.get("PROGRAMDATA", r"C:\ProgramData")) / "AITutor" / "logs"


def find_viewer(start: Path = _HERE) -> Path | None:
    """The installed app's web folder (app\\<version>\\web), or the source in a checkout."""
    for folder in start.parents:
        for candidate in (folder / "web" / VIEWER, folder / "frontend" / "public" / VIEWER):
            if candidate.is_file():
                return candidate
    return None


class LogServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], log_dir: Path, viewer: Path) -> None:
        super().__init__(address, _Handler)
        self.log_dir = log_dir
        self.viewer = viewer

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/{VIEWER}"

    def index(self) -> dict[str, object]:
        files = []
        if self.log_dir.is_dir():
            for entry in sorted(self.log_dir.iterdir()):
                if _servable(entry):
                    stat = entry.stat()
                    files.append(
                        {
                            "name": entry.name,
                            "size": stat.st_size,
                            "modified": int(stat.st_mtime * 1000),
                        }
                    )
        return {"path": str(self.log_dir), "exists": self.log_dir.is_dir(), "files": files}

    def log_file(self, name: str) -> Path | None:
        """A file directly in the log directory: no folders, no hidden files, no links out."""
        if not name or name != Path(name).name or "\\" in name:
            return None
        path = self.log_dir / name
        return path if _servable(path) else None


def _servable(path: Path) -> bool:
    return not path.name.startswith(".") and not path.is_symlink() and path.is_file()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._serve(send_body=True)

    def do_HEAD(self) -> None:
        self._serve(send_body=False)

    def _serve(self, send_body: bool) -> None:
        server = cast(LogServer, self.server)
        if self.headers.get("Host") not in (
            f"127.0.0.1:{server.server_port}",
            f"localhost:{server.server_port}",
        ):
            self._send(HTTPStatus.MISDIRECTED_REQUEST, b"Wrong host\n", "text/plain", send_body)
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", f"/{VIEWER}")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == f"/{VIEWER}":
            self._send(HTTPStatus.OK, server.viewer.read_bytes(), "text/html", send_body)
        elif path == "/logs/index.json":
            body = json.dumps(server.index(), ensure_ascii=False).encode()
            self._send(HTTPStatus.OK, body, "application/json", send_body)
        elif path.startswith("/logs/") and (file := server.log_file(path.removeprefix("/logs/"))):
            # Read whole, so the length sent matches the body even while the log grows.
            self._send(HTTPStatus.OK, file.read_bytes(), "text/plain", send_body)
        else:
            self._send(HTTPStatus.NOT_FOUND, b"Not found\n", "text/plain", send_body)

    def _send(self, status: HTTPStatus, body: bytes, kind: str, send_body: bool) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass  # one line per poll would bury the address printed at the start


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ai_tutor.api.telemetry.viewer",
        description="Open the log viewer with the logs already loaded.",
    )
    parser.add_argument("--log-dir", type=Path, help=f"default: {default_log_dir()}")
    parser.add_argument("--port", type=int, default=0, help="default: a free port")
    parser.add_argument("--no-browser", action="store_true", help="print the address only")
    args = parser.parse_args(argv)

    viewer = find_viewer()
    if viewer is None:
        print(f"Could not find {VIEWER} in a web or frontend/public folder.", file=sys.stderr)
        return 1
    log_dir = (args.log_dir or default_log_dir()).expanduser().absolute()
    server = LogServer(("127.0.0.1", args.port), log_dir, viewer)
    print(f"Showing {log_dir}\nat {server.url}\nPress Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
