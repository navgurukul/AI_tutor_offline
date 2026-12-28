"""Students on this device. A profile is a name and a class, and what the student told the tutor:
their interests and how they like things explained (asked as the profile is made, or in
My Preferences), and study notes the online tutor learned from their own words. The class decides
how every answer is pitched, and its sessions and turns belong to it."""

from collections.abc import Sequence

from ai_tutor.common.ids import new_id
from ai_tutor.telemetry import hooks
from ai_tutor.tutor.records import (
    INTEREST_MAX_CHARS,
    NOTE_MAX_CHARS,
    UNSET,
    ExplainStyle,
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

    def create(
        self,
        name: str,
        class_level: int,
        avatar: str | None = None,
        *,
        interests: Sequence[str] = (),
        hobbies: Sequence[str] = (),
        favourite_games: Sequence[str] = (),
        movie_preferences: Sequence[str] = (),
        explain_style: ExplainStyle | None = None,
    ) -> StudentProfile:
        """Raises ProfileNameTaken if another profile has the name, in any case.

        Both the interests and the style given: nothing is left to ask, so the profile is
        onboarded at once. Either one skipped: the sidebar mascot asks it over My Preferences.
        """
        created = now()
        kept_interests = clean_interests((*interests, *hobbies))
        kept_games = clean_interests(favourite_games)
        kept_movies = clean_interests(movie_preferences)
        profile = StudentProfile(
            new_id(), _clean(name), class_level, avatar, created, created,
            interests=kept_interests,
            hobbies=(),
            favourite_games=kept_games,
            movie_preferences=kept_movies,
            explain_style=explain_style,
            onboarded_at=created if kept_interests and explain_style else None,
        )
        self._store.add_profile(profile)
        hooks.profile_created(profile.profile_id, class_level)  # telemetry-hook
        return self._store.profile(profile.profile_id)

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
        interests: Sequence[str] | Unset = UNSET,
        explain_style: ExplainStyle | None | Unset = UNSET,
        onboarded: bool | Unset = UNSET,
        notes: Sequence[str] | Unset = UNSET,
        hobbies: Sequence[str] | Unset = UNSET,
        favourite_games: Sequence[str] | Unset = UNSET,
        movie_preferences: Sequence[str] | Unset = UNSET,
    ) -> StudentProfile:
        """Changes only what is given. A new class applies to sessions started afterwards.

        `onboarded=True` records that the preferences nudge was answered or put away, so
        it is not shown again; False shows it again. `notes` replaces the study notes: the
        app sends them with one taken out when the student removes it.
        """
        if isinstance(name, str):
            name = _clean(name)
        stamp = now()
        updated = self._store.update_profile(
            profile_id,
            name=name,
            class_level=class_level,
            avatar=avatar,
            interests=UNSET if isinstance(interests, Unset) else clean_interests(interests),
            explain_style=explain_style,
            onboarded_at=UNSET if isinstance(onboarded, Unset) else (stamp if onboarded else None),
            notes=UNSET if isinstance(notes, Unset) else clean_notes(notes),
            hobbies=UNSET if isinstance(hobbies, Unset) else clean_interests(hobbies),
            favourite_games=UNSET if isinstance(favourite_games, Unset) else clean_interests(favourite_games),
            movie_preferences=UNSET if isinstance(movie_preferences, Unset) else clean_interests(movie_preferences),
            updated_at=stamp,
        )
        hooks.profile_updated(  # telemetry-hook
            profile_id,
            {
                "name": name, "class_level": class_level, "avatar": avatar,
                "interests": interests, "explain_style": explain_style, "onboarded": onboarded,
                "notes": notes, "hobbies": hobbies, "favourite_games": favourite_games,
                "movie_preferences": movie_preferences,
            },
        )
        return updated

    def learn(self, profile_id: str, interests: Sequence[str] = ()) -> StudentProfile:
        """Adds new interests without applying the API's display cap."""
        profile = self._store.profile(profile_id)
        known = {i.casefold() for i in profile.interests}
        new_interests = [i for i in clean_interests(interests) if i.casefold() not in known]
        if not new_interests:
            return profile
        return self._store.update_profile(
            profile_id,
            interests=(*profile.interests, *new_interests),
            updated_at=now(),
        )

    def answer_privacy(
        self, profile_id: str, version: str, choice: PrivacyChoice
    ) -> StudentProfile:
        """Records the policy version the student was shown and their choice, as of now."""
        answered = self._store.set_privacy(profile_id, PrivacyAnswer(version, choice, now()))
        hooks.privacy_changed(profile_id, choice, version)  # telemetry-hook
        return answered

    def delete(self, profile_id: str) -> None:
        """Deletes the profile with all its sessions and turns."""
        self._store.delete_profile(profile_id)
        hooks.profile_deleted(profile_id)  # telemetry-hook


def clean_interests(interests: Sequence[str]) -> tuple[str, ...]:
    """Tidy and truncate values, dropping blanks and repeats while preserving order."""
    kept: list[str] = []
    seen: set[str] = set()
    for interest in interests:
        cleaned = _clean(interest)[:INTEREST_MAX_CHARS].strip()
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            kept.append(cleaned)
    return tuple(kept)


def clean_notes(notes: Sequence[str]) -> tuple[str, ...]:
    """Tidy and truncate study notes, dropping blanks and repeats while preserving order."""
    kept: list[str] = []
    seen: set[str] = set()
    for note in notes:
        cleaned = _clean(note)[:NOTE_MAX_CHARS].strip()
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            kept.append(cleaned)
    return tuple(kept)


def _clean(name: str) -> str:
    return " ".join(name.split())
