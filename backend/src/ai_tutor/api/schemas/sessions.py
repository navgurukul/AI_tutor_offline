"""HTTP models for /api/v1/sessions."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ai_tutor.api.schemas.common import Grade, HexId


class Profile(BaseModel):
    grade: Grade
    subject: str = Field(description="Subject id from the catalog.", examples=["science"])
    display_name: str | None = Field(default=None, max_length=40)


class SessionCreate(BaseModel):
    profile: Profile
    profile_id: HexId | None = Field(
        default=None, description="The student the chat belongs to, so it lists under them."
    )


class SessionUpdate(BaseModel):
    profile: Profile


class Session(BaseModel):
    session_id: HexId
    profile_id: HexId | None = Field(description="The student the chat belongs to, if known.")
    profile: Profile
    language: Literal["en-IN"] = "en-IN"
    turn_count: int
    preview: str | None = Field(default=None, description="First question, truncated.")
    created_at: datetime
    updated_at: datetime


class SessionList(BaseModel):
    sessions: list[Session]
