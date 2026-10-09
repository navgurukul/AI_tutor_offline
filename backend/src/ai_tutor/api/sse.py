# backend\src\ai_tutor\api\sse.py
"""Server-Sent Events framing for the API's streams (03 §3).

Uses FastAPI's encoder so the wire format matches its native SSE responses, which turns cannot
use: they also answer with JSON when asked. The 15 s `: ping` is not sent yet; stub answers
finish in about two seconds.
"""

from fastapi.sse import format_sse_event
from pydantic import BaseModel


def event(event_id: int, name: str, data: BaseModel) -> bytes:
    return format_sse_event(data_str=data.model_dump_json(), event=name, id=str(event_id))
