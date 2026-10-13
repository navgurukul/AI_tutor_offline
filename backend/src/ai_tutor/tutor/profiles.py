"""Profiles: the students using this laptop (06 §3, the `profiles` table).

The state database starts with the profile 0001_init.sql adds; new ones are added here.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from ai_tutor.common.errors import ProfileNotFound, StorageUnavailable
from ai_tutor.tutor.sessions import PROFILE_NOT_FOUND


@dataclass
class StudentProfile:
    profile_id: str
    name: str
    avatar: str | None  # an avatar key the app knows, such as "owl"
    grade: int  # the student's class, 6 to 12
    created_at: datetime
    updated_at: datetime


class ProfileStore(Protocol):
    def profiles(self, limit: int, offset: int) -> list[StudentProfile]: ...
    def profile(self, profile_id: str) -> StudentProfile | None: ...
    def add_profile(self, profile: StudentProfile) -> None: ...


class ProfileService:
    """`store` is None when the state database did not open."""

    def __init__(self, store: ProfileStore | None) -> None:
        self._store = store

    def list(self, limit: int, offset: int) -> tuple[list[StudentProfile], bool]:
        """Oldest first, so a profile picker keeps its order; and whether more follow."""
        found = self._require_store().profiles(limit + 1, offset)
        return found[:limit], len(found) > limit

    def get(self, profile_id: str) -> StudentProfile:
        profile = self._require_store().profile(profile_id)
        if profile is None:
            raise ProfileNotFound(*PROFILE_NOT_FOUND)
        return profile

    def create(self, name: str, grade: int, avatar: str | None) -> StudentProfile:
        """Saves a new profile. Raises ProfileNameTaken when another has the name, ignoring
        case. `name` comes trimmed."""
        now = datetime.now(UTC)
        profile = StudentProfile(new_id(), name, avatar or None, grade, now, now)
        self._require_store().add_profile(profile)
        return profile

    def _require_store(self) -> ProfileStore:
        if self._store is None:
            raise StorageUnavailable("The state database did not open; see the startup log.")
        return self._store


def new_id() -> str:
    """A time-ordered UUIDv7 as 32 lowercase hex characters, so ids sort by creation."""
    value = (time.time_ns() // 1_000_000) << 80 | int.from_bytes(os.urandom(10))
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # RFC 4122 variant
    return f"{value:032x}"
