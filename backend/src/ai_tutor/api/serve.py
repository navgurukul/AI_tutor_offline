"""The packaged entry point: python -m ai_tutor.api.serve (02 §8).

The launcher sets BIND_HOST and BIND_PORT, and the rest of the process settings. One worker,
because the turn gate, the recognition stream and the ingestion queue live in this one
process (02 §6).
"""

import os

import uvicorn

from ai_tutor.api.main import create_app
from ai_tutor.api.telemetry.run import is_packaged

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
# Open requests get this long to finish once a stop is asked for; then the lifespan closes the
# databases. It stays well inside the 10 s the launcher waits before it kills the process.
GRACEFUL_SHUTDOWN_S = 5


def main() -> None:
    host = os.environ.get("BIND_HOST", "127.0.0.1")
    port = int(os.environ.get("BIND_PORT", "8756"))
    if is_packaged() and host not in LOOPBACK:
        raise SystemExit(f"BIND_HOST={host}: a packaged build listens on loopback only (09 §3).")
    app = create_app()
    server = uvicorn.Server(uvicorn.Config(
        app,
        host=host,
        port=port,
        workers=1,
        log_config=None,  # tutor-api sets up its own logging when it starts (15 §3)
        access_log=False,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
    ))
    # POST /internal/shutdown stops the server the way Ctrl+C would, without the signal: Windows
    # has no polite way for the launcher to signal a process that has no console (12 §4).
    app.state.request_exit = lambda: setattr(server, "should_exit", True)
    server.run()


if __name__ == "__main__":
    main()
