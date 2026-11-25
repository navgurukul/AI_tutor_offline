"""Students on this device. A profile is just a name and a class; the class decides how every
answer is pitched, and its sessions and turns belong to it."""

from ai_tutor.common.ids import new_id
from ai_tutor.tutor.records import (
    UNSET,
    Page,
    PrivacyAnswer,
    PrivacyChoice,
    StudentProfile,
    TutorStore,
    Unset,
    now,
)


class ProfileService:
    def __init__(self, store: TutorStore) -> None:
        self._store = store

    def create(self, name: str, class_level: int, avatar: str | None = None) -> StudentProfile:
        """Raises ProfileNameTaken if another profile has the name, in any case."""
        created = now()
        profile = StudentProfile(new_id(), _clean(name), class_level, avatar, created, created)
        self._store.add_profile(profile)
        return profile

    def get(self, profile_id: str) -> StudentProfile:
        return self._store.profile(profile_id)

    def list(self, limit: int, offset: int = 0) -> Page[StudentProfile]:
        """Oldest first, so the profile picker keeps its order."""
        return self._store.profiles(limit, offset)

    def update(
        self,
        profile_id: str,
        *,
        name: str | Unset = UNSET,
        class_level: int | Unset = UNSET,
        avatar: str | None | Unset = UNSET,
    ) -> StudentProfile:
        """Changes only what is given. A new class applies to sessions started afterwards."""
        if isinstance(name, str):
            name = _clean(name)
        return self._store.update_profile(
            profile_id, name=name, class_level=class_level, avatar=avatar, updated_at=now()
        )

    def answer_privacy(
        self, profile_id: str, version: str, choice: PrivacyChoice
    ) -> StudentProfile:
        """Records the policy version the student was shown and their choice, as of now."""
        return self._store.set_privacy(profile_id, PrivacyAnswer(version, choice, now()))

    def delete(self, profile_id: str) -> None:
        """Deletes the profile with all its sessions and turns."""
        self._store.delete_profile(profile_id)


def _clean(name: str) -> str:
    return " ".join(name.split())
