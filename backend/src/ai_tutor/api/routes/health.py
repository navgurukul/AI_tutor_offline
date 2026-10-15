"""GET /health: the process is serving requests (03 §2).

Unversioned on purpose, because the launcher polls it before it opens the window. It says
nothing about models; /api/v1/ready does that.
"""

from fastapi import APIRouter, Request

router = APIRouter(tags=["system"])


@router.get("/health", operation_id="getHealth")
async def get_health(request: Request) -> dict[str, str]:
    return {"status": "ok", "version": request.app.state.app_version}
