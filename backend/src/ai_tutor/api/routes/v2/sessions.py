"""Sessions: one profile's chats. A chat usually starts with its first question
(POST /profiles/{profile_id}/turns); creating one here first is optional."""

from fastapi import APIRouter, Request, Response

from ai_tutor import tutor
from ai_tutor.api.deps import Sessions
from ai_tutor.api.schemas.common import HexIdPath, Limit, Offset
from ai_tutor.api.schemas.sessions import Session, SessionCreate, SessionList, SessionUpdate

router = APIRouter(prefix="/profiles/{profile_id}/sessions", tags=["sessions"])


@router.post("", status_code=201, operation_id="createSession")
async def create_session(
    profile_id: HexIdPath,
    body: SessionCreate,
    sessions: Sessions,
    request: Request,
    response: Response,
) -> Session:
    session = sessions.create(profile_id, body.subject, body.language, body.title)
    response.headers["Location"] = request.url_for(
        "get_session", profile_id=profile_id, session_id=session.session_id
    ).path
    return _session(session)


@router.get("", operation_id="listSessions")
async def list_sessions(
    profile_id: HexIdPath, sessions: Sessions, limit: Limit = 50, offset: Offset = 0
) -> SessionList:
    """The profile's chats, most recently active first."""
    sessions.check_profile(profile_id)
    page = sessions.list(profile_id, limit, offset)
    return SessionList(sessions=[_session(s) for s in page.items], has_more=page.has_more)


@router.delete("", status_code=204, operation_id="clearSessions")
async def clear_sessions(profile_id: HexIdPath, sessions: Sessions) -> None:
    """Deletes all the profile's chats and their turns. The profile stays."""
    sessions.check_profile(profile_id)
    sessions.clear(profile_id)


@router.get("/{session_id}", operation_id="getSession")
async def get_session(profile_id: HexIdPath, session_id: HexIdPath, sessions: Sessions) -> Session:
    return _session(sessions.get(profile_id, session_id))


@router.patch("/{session_id}", operation_id="updateSession")
async def update_session(
    profile_id: HexIdPath, session_id: HexIdPath, body: SessionUpdate, sessions: Sessions
) -> Session:
    """Changes the subject from the next question on, or renames the chat. Turns are kept."""
    sent = body.model_fields_set
    session = sessions.update(
        profile_id,
        session_id,
        subject=body.subject if "subject" in sent else tutor.UNSET,
        title=body.title if "title" in sent else tutor.UNSET,
    )
    return _session(session)


@router.delete("/{session_id}", status_code=204, operation_id="deleteSession")
async def delete_session(profile_id: HexIdPath, session_id: HexIdPath, sessions: Sessions) -> None:
    sessions.delete(profile_id, session_id)


def _session(session: tutor.Session) -> Session:
    return Session(
        session_id=session.session_id,
        profile_id=session.profile_id,
        class_level=session.class_level,
        subject=session.subject,
        language=session.language,
        title=session.title,
        turn_count=session.turn_count,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )
