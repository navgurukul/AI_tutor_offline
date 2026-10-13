"""Profiles: the students using this laptop (06 §3, the `profiles` table).

Listing reads the state database, which starts with the profile 0001_init.sql adds. Creating a
profile has its request and response fixed (POST /api/v1/profiles) but isn't built yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ai_tutor.common.errors import NotImplementedYet, ProfileNotFound, StorageUnavailable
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
        raise NotImplementedYet("Creating a profile isn't implemented in the backend yet.")

    def _require_store(self) -> ProfileStore:
        if self._store is None:
            raise StorageUnavailable("The state database did not open; see the startup log.")
        return self._store
