# backend\src\ai_tutor\api\routes\v1\sessions.py
"""Sessions: a student's grade and subject, and the conversation held with them."""

from fastapi import APIRouter, Request, Response

from ai_tutor import tutor
from ai_tutor.api.deps import Sessions
from ai_tutor.api.schemas.common import HexIdPath, Limit
from ai_tutor.api.schemas.sessions import (
    Profile,
    Session,
    SessionCreate,
    SessionList,
    SessionUpdate,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", status_code=201, operation_id="createSession")
async def create_session(
    body: SessionCreate, sessions: Sessions, request: Request, response: Response
) -> Session:
    profile = body.profile
    session = sessions.create(
        profile.grade, profile.subject, profile.display_name, body.profile_id
    )
    location = request.url_for("get_session", session_id=session.session_id)
    response.headers["Location"] = location.path
    return _session(session)


@router.get("", operation_id="listSessions")
async def list_sessions(sessions: Sessions, limit: Limit = 50) -> SessionList:
    """The sessions, most recently active first."""
    return session_list(sessions.recent(limit))


@router.delete("", status_code=204, operation_id="clearSessions")
async def clear_sessions(sessions: Sessions) -> None:
    sessions.clear()


@router.get("/{session_id}", operation_id="getSession")
async def get_session(session_id: HexIdPath, sessions: Sessions) -> Session:
    return _session(sessions.get(session_id))


@router.patch("/{session_id}", operation_id="updateSession")
async def update_session(session_id: HexIdPath, body: SessionUpdate, sessions: Sessions) -> Session:
    profile = body.profile
    return _session(
        sessions.update(session_id, profile.grade, profile.subject, profile.display_name)
    )


@router.delete("/{session_id}", status_code=204, operation_id="deleteSession")
async def delete_session(session_id: HexIdPath, sessions: Sessions) -> None:
    sessions.delete(session_id)


def session_list(sessions: list[tutor.Session]) -> SessionList:
    return SessionList(sessions=[_session(session) for session in sessions])


def _session(session: tutor.Session) -> Session:
    return Session(
        session_id=session.session_id,
        profile_id=session.profile_id,
        profile=Profile(
            grade=session.grade, subject=session.subject, display_name=session.display_name
        ),
        turn_count=session.turn_count,
        preview=session.preview,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )
