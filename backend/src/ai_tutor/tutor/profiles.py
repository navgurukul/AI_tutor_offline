"""Students on this device. A profile is a name and a class, and what the student told the tutor:
their interests and how they like things explained (asked as the profile is made, or in the
first chat), and study notes the online tutor learned from their own words. The class decides
how every answer is pitched, and its sessions and turns belong to it."""

from collections.abc import Sequence
from dataclasses import dataclass

from ai_tutor.common.ids import new_id
from ai_tutor.tutor.records import (
    INTEREST_MAX_CHARS,
    MAX_INTERESTS,
    MAX_NOTES,
    NOTE_MAX_CHARS,
    UNSET,
    ExplainStyle,
    Page,
    StudentProfile,
    TutorStore,
    Unset,
    now,
)


@dataclass(frozen=True)
class Learned:
    """What was added to a profile: only what it did not have already."""

    profile: StudentProfile
    interests: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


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

        Both the interests and the style given: nothing is left for the first chat to ask, so
        the profile is onboarded at once. Either one skipped: the first chat asks it.
        """
        created = now()
        kept_interests = clean_interests(interests)
        kept_hobbies = clean_interests(hobbies)
        kept_games = clean_interests(favourite_games)
        kept_movies = clean_interests(movie_preferences)
        profile = StudentProfile(
            new_id(), _clean(name), class_level, avatar, created, created,
            interests=kept_interests,
            hobbies=kept_hobbies,
            favourite_games=kept_games,
            movie_preferences=kept_movies,
            explain_style=explain_style,
            onboarded_at=created if kept_interests and explain_style else None,
        )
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
        interests: Sequence[str] | Unset = UNSET,
        explain_style: ExplainStyle | None | Unset = UNSET,
        onboarded: bool | Unset = UNSET,
        notes: Sequence[str] | Unset = UNSET,
        hobbies: Sequence[str] | Unset = UNSET,
        favourite_games: Sequence[str] | Unset = UNSET,
        movie_preferences: Sequence[str] | Unset = UNSET,
    ) -> StudentProfile:
        """Changes only what is given. A new class applies to sessions started afterwards.

        `onboarded=True` records that the first chat's questions are done (or were skipped), so
        they are not asked again; False asks them again. `notes` replaces the study notes: the
        app sends them with one taken out when the student removes it.
        """
        if isinstance(name, str):
            name = _clean(name)
        stamp = now()
        return self._store.update_profile(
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

    def learn(
        self, profile_id: str, interests: Sequence[str] = (), notes: Sequence[str] = ()
    ) -> Learned:
        """Adds what the tutor learned to the profile: interests it does not have yet, while
        there is room, and notes it does not have yet, the oldest dropped when full."""
        profile = self._store.profile(profile_id)
        known = {i.casefold() for i in profile.interests}
        new_interests = [
            i for i in clean_interests(interests) if i.casefold() not in known
        ][: max(0, MAX_INTERESTS - len(profile.interests))]
        known_notes = {n.casefold() for n in profile.notes}
        new_notes = [n for n in clean_notes(notes) if n.casefold() not in known_notes]
        if not new_interests and not new_notes:
            return Learned(profile)
        updated = self._store.update_profile(
            profile_id,
            interests=(*profile.interests, *new_interests) if new_interests else UNSET,
            notes=(*profile.notes, *new_notes)[-MAX_NOTES:] if new_notes else UNSET,
            updated_at=now(),
        )
        return Learned(updated, tuple(new_interests), tuple(new_notes))

    def delete(self, profile_id: str) -> None:
        """Deletes the profile with all its sessions and turns."""
        self._store.delete_profile(profile_id)


def clean_interests(interests: Sequence[str]) -> tuple[str, ...]:
    """Each interest with its spaces tidied and cut to length, repeats (in any case) and blanks
    dropped, at most MAX_INTERESTS of them, in the order given."""
    kept: list[str] = []
    seen: set[str] = set()
    for interest in interests:
        cleaned = _clean(interest)[:INTEREST_MAX_CHARS].strip()
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            kept.append(cleaned)
    return tuple(kept[:MAX_INTERESTS])


def clean_notes(notes: Sequence[str]) -> tuple[str, ...]:
    """As clean_interests, for study notes: the newest MAX_NOTES of them, oldest first."""
    kept: list[str] = []
    seen: set[str] = set()
    for note in notes:
        cleaned = _clean(note)[:NOTE_MAX_CHARS].strip()
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            kept.append(cleaned)
    return tuple(kept[-MAX_NOTES:])


def _clean(name: str) -> str:
    return " ".join(name.split())
