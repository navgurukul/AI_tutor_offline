"""HTTP models for /api/v2/profiles/{profile_id}/sessions: one profile's chats."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from ai_tutor.api.schemas.common import ClassLevel, HexId, Language, Subject, Title
from ai_tutor.tutor.records import DEFAULT_LANGUAGE


class SessionCreate(BaseModel):
    """Optional: the first question to /profiles/{profile_id}/turns starts a session anyway."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"language": DEFAULT_LANGUAGE}]},
    )

    subject: Subject = None
    language: Language = DEFAULT_LANGUAGE
    title: Title | None = None


class SessionUpdate(BaseModel):
    """Only the fields sent change. `subject: null` (or `""`) opens the chat to any subject from
    the next question on; `title: null` clears the title, and the next question becomes it."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"subject": "science"}, {"title": "Inertia"}]},
    )

    subject: Subject = None
    title: Title | None = None


class Session(BaseModel):
    session_id: HexId
    profile_id: HexId
    class_level: ClassLevel = Field(description="The profile's class when the chat began.")
    subject: str | None = Field(description="None: any subject.")
    language: str
    title: str | None = Field(description="The first question unless the chat was renamed.")
    turn_count: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime = Field(description="Last activity: a question, or an edit.")


class SessionList(BaseModel):
    sessions: list[Session]
    has_more: bool