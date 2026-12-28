"""An X-Request-ID on every request and response, and one `http.request` line each (15 §3.2).

Pure ASGI rather than Starlette's BaseHTTPMiddleware: it has to see the end of an answer
stream to time it and to notice a client that went away, and it must not wrap the stream.
"""

import logging
import re
import time
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ai_tutor.common import logs
from ai_tutor.common.logs import log_event
from ai_tutor.telemetry import http_policy

logger = logging.getLogger(__name__)

HEADER = "x-request-id"
_VALID = re.compile(r"[A-Za-z0-9-]{8,64}")


class RequestId:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = _sent_by_client(scope) or uuid4().hex
        token = logs.request_id.set(rid)
        started = time.perf_counter()
        status, finished = 500, False

        async def send_with_id(message: Message) -> None:
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [*message.get("headers", []), (HEADER.encode(), rid.encode())]
                message = {**message, "headers": headers}
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                finished = True
            await send(message)

        # `status` is the one the client got: 500, unless the response had already started.
        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            # The server logs the exception next. The id stays set so that its line carries it
            # too; each request runs in its own task, so it goes no further.
            _log(scope, status, started, client_gone=False, level=logging.ERROR)
            raise
        except BaseException:  # cancelled, as when the server stops while a request runs
            _log(scope, status, started, client_gone=False, level=logging.WARNING)
            logs.request_id.reset(token)
            raise
        _log(scope, status, started, client_gone=not finished, level=logging.INFO)
        logs.request_id.reset(token)


def _sent_by_client(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name == HEADER.encode():
            text = value.decode("latin-1")
            return text if _VALID.fullmatch(text) else None
    return None


def _route(scope: Scope) -> str:
    """The path with each path parameter put back as `{name}`, so lines for one endpoint group
    together: /api/v2/profiles/{profile_id}/sessions/{session_id}/turns."""
    names = {str(value): name for name, value in scope.get("path_params", {}).items()}
    segments = scope["path"].split("/")
    return "/".join(f"{{{names[part]}}}" if part in names else part for part in segments)


def _log(scope: Scope, status: int, started: float, *, client_gone: bool, level: int) -> None:
    route = _route(scope)
    duration_ms = round((time.perf_counter() - started) * 1000)
    matched = "endpoint" in scope
    if status == 404 and not matched and http_policy.unmatched(  # telemetry-hook
        scope["method"], scope["path"], status
    ):
        route, level = "<unmatched>", logging.DEBUG
    else:
        level = http_policy.level_for(  # telemetry-hook
            scope["method"], route, status, duration_ms, matched, level
        )
    log_event(
        logger,
        "http.request",
        f"{scope['method']} {route} {status} in {duration_ms} ms",
        level=level,
        method=scope["method"],
        route=route,
        status=status,
        duration_ms=duration_ms,
        client_gone=client_gone,
    )
