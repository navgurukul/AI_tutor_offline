"""HTTP models for /api/v1/profiles: the students using this laptop (keys as in api-v2.md)."""

from datetime import datetime
from typing import Annotated

from fastapi import Query
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StringConstraints

from ai_tutor.api.schemas.common import HexId

ClassLevel = Annotated[int, Field(ge=6, le=12, description="The student's class.")]
Offset = Annotated[int, Query(ge=0)]


class ProfileCreate(BaseModel):
    """What creating a profile takes. Unknown fields are refused (422)."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] = (
        Field(description="Unique on the device, ignoring case.")
    )
    # Sent as `class` (or `class_level`); a Python keyword, so it is named class_level here.
    class_level: ClassLevel = Field(validation_alias=AliasChoices("class", "class_level"))
    avatar: str | None = Field(default=None, description="An avatar key the app knows, such as owl.")


class StudentProfile(BaseModel):
    profile_id: HexId
    name: str
    class_level: ClassLevel
    avatar: str | None
    created_at: datetime
    updated_at: datetime


class StudentProfileList(BaseModel):
    profiles: list[StudentProfile]
    has_more: bool
