"""Control routes for the launcher, never for the UI (12 §7).

Every call carries `Authorization: Bearer <AITUTOR_CONTROL_TOKEN>`, a secret the launcher makes
at each start and passes only through this process's environment. Without it the routes answer
404, and with the token unset, as in development, they are off. They are not part of the API
contract.
"""

import hmac
import logging

from fastapi import APIRouter, Depends, Request, Response
from starlette.exceptions import HTTPException

from ai_tutor.common.errors import TutorError
from ai_tutor.common.logs import log_event

logger = logging.getLogger(__name__)


def _from_launcher(request: Request) -> None:
    settings = getattr(request.app.state, "settings", None)  # set when the lifespan starts
    token = settings.control_token if settings is not None else None
    offered = request.headers.get("authorization", "")
    if not token or not hmac.compare_digest(offered.encode(), f"Bearer {token}".encode()):
        raise HTTPException(status_code=404)


router = APIRouter(prefix="/internal", include_in_schema=False, dependencies=[Depends(_from_launcher)])


@router.post("/shutdown", status_code=202)
async def shutdown(request: Request) -> Response:
    """Graceful stop (12 §4): uvicorn stops taking requests, the lifespan closes the databases
    (which empties their -wal files), and the process exits. The launcher waits for that."""
    request_exit = getattr(request.app.state, "request_exit", None)
    if request_exit is None:
        raise TutorError(
            "SHUTDOWN_UNAVAILABLE",
            "This tutor-api was not started by ai_tutor.api.serve, so it cannot stop itself.",
            status=503,
        )
    log_event(logger, "app.stopping", "The launcher asked tutor-api to stop", reason="launcher")
    request_exit()
    return Response(status_code=202)
