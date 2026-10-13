"""The packaged entry point: python -m ai_tutor.api.serve (02 §8).

The launcher sets BIND_HOST and BIND_PORT, and the rest of the process settings. One worker,
because the turn gate, the recognition stream and the ingestion queue live in this one
process (02 §6).
"""

import os

import uvicorn

from ai_tutor.api.telemetry.run import is_packaged

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def main() -> None:
    host = os.environ.get("BIND_HOST", "127.0.0.1")
    port = int(os.environ.get("BIND_PORT", "8756"))
    if is_packaged() and host not in LOOPBACK:
        raise SystemExit(f"BIND_HOST={host}: a packaged build listens on loopback only (09 §3).")
    uvicorn.run(
        "ai_tutor.api.main:create_app",
        factory=True,
        host=host,
        port=port,
        workers=1,
        log_config=None,  # tutor-api sets up its own logging when it starts (15 §3)
        access_log=False,
    )


if __name__ == "__main__":
    main()
