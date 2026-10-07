# backend\src\ai_tutor\api\routes\v1\sessions.py
"""Sessions: a student's grade and subject, and the conversation held with them."""

from fastapi import APIRouter, Request, Response

from ai_tutor.api import stubs
from ai_tutor.api.schemas.common import HexIdPath, Limit
from ai_tutor.api.schemas.sessions import Session, SessionCreate, SessionList, SessionUpdate

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", status_code=201, operation_id="createSession")
async def create_session(body: SessionCreate, request: Request, response: Response) -> Session:
    session = stubs.new_session(body.profile)
    location = request.url_for("get_session", session_id=session.session_id)
    response.headers["Location"] = location.path
    return session


@router.get("", operation_id="listSessions")
async def list_sessions(limit: Limit = 50) -> SessionList:
    return SessionList(sessions=stubs.recent_sessions()[:limit])


@router.delete("", status_code=204, operation_id="clearSessions")
async def clear_sessions() -> None:
    stubs.clear_sessions()


@router.get("/{session_id}", operation_id="getSession")
async def get_session(session_id: HexIdPath) -> Session:
    return stubs.session(session_id)


@router.patch("/{session_id}", operation_id="updateSession")
async def update_session(session_id: HexIdPath, body: SessionUpdate) -> Session:
    return stubs.session(session_id, body.profile)


@router.delete("/{session_id}", status_code=204, operation_id="deleteSession")
async def delete_session(session_id: HexIdPath) -> None:
    stubs.delete_session(session_id)
