"""GET /api/v2/online: whether the next question will be answered online (by DeepSeek).

The app shows it as Online or Offline beside the voice controls. True while the online model is
set up and not paused after a failure; it cannot tell whether the internet is up until a question
tries, so the app also checks the browser's own network state.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from ai_tutor.api.deps import AllServices

router = APIRouter(tags=["system"])


class OnlineStatus(BaseModel):
    online: bool


@router.get("/online", operation_id="getOnlineStatus")
async def get_online(services: AllServices) -> OnlineStatus:
    return OnlineStatus(online=await services.chat_model.online_ready())
