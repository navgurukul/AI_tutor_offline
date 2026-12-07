"""What the tutor learns about a student from their own words (tutor/learning.py)."""

import json

import pytest

from ai_tutor.llm import ChatModel
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.tutor.learning import (
    AboutAsked,
    ProfileLearner,
    hobbies_in,
    kept_interests,
    looks_like_question,
    style_in,
)
from ai_tutor.tutor.profiles import ProfileService
from ai_tutor.tutor.records import MAX_NOTES, PrivacyChoice


class WithOnline(FakeChatModel):
    """A hybrid model whose online model replies with `online_reply`; None plays offline."""

    def __init__(self, online_reply: str | None) -> None:
        super().__init__("unused")
        self.asked = FakeChatModel(online_reply or "")
        self._is_online = online_reply is not None

    async def online_model(self) -> ChatModel | None:
        return self.asked if self._is_online else None


@pytest.fixture
def profiles() -> ProfileService:
    return ProfileService(SqliteTutorStore(":memory:"))


def learner(profiles: ProfileService, reply: dict[str, object] | None) -> ProfileLearner:
    return ProfileLearner(WithOnline(None if reply is None else json.dumps(reply)), profiles)


def test_an_interest_must_be_said_and_a_few_plain_words() -> None:
    message = "I love football and I play the tabla"
    offered = ["football", "tabla", "chess", "a very long hobby name here", "football", "c3po"]

    assert kept_interests(offered, message) == ("football", "tabla")


def test_nothing_private_is_kept() -> None:
    message = "My name is Asha, I live in Pune, my school is DPS and my brother plays cricket"
    assert kept_interests(["pune", "dps school", "brother cricket"], message) == ()


def test_hindi_in_devanagari_cannot_be_compared_word_for_word_so_it_passes() -> None:
    assert kept_interests(["cricket"], "मुझे क्रिकेट पसंद है") == ("cricket",)


@pytest.mark.parametrize(
    ("reply", "found"),
    [
        ("I love football and drawing", ("football", "drawing")),
        ("soccer", ("football",)),
        ("I like chess and karate", ("chess", "karate")),
        ("painting, and I sing", ("drawing", "music")),
        ("What is inertia?", ()),
    ],
)
def test_hobbies_are_read_from_a_reply(reply: str, found: tuple[str, ...]) -> None:
    assert hobbies_in(reply) == found


@pytest.mark.parametrize(
    ("reply", "style"),
    [
        ("short please", "short"),
        ("quick ones", "short"),
        ("step by step", "steps"),
        ("with examples, in detail", "steps"),
        ("either is fine", None),
        ("short but step by step", None),  # both: not a choice
    ],
)
def test_the_style_is_read_from_a_reply(reply: str, style: str | None) -> None:
    assert style_in(reply) == style


def test_a_study_question_is_told_from_an_answer() -> None:
    assert looks_like_question("What is inertia?")
    assert looks_like_question("explain newton's first law")
    assert not looks_like_question("football")
    assert not looks_like_question("I like cricket")


async def test_profile_learner_does_not_extract_from_an_unanchored_message(
    profiles: ProfileService,
) -> None:
    asha = profiles.create("Asha", 9)
    chat = WithOnline(json.dumps({"interests": ["football"], "notes": []}))

    profile = await ProfileLearner(chat, profiles).learn_from(
        asha.profile_id, "I love football but fractions are hard for me."
    )

    assert (profile.interests, profile.notes) == ((), ())
    assert chat.asked.requests == []


def test_profile_service_preserves_values_for_api_layer_caps(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    profiles.update(
        asha.profile_id,
        interests=[f"hobby {c}" for c in "abcdefghij"],
        notes=[f"note {n}" for n in range(MAX_NOTES + 2)],
    )

    saved = profiles.get(asha.profile_id)
    assert saved.interests == tuple(f"hobby {c}" for c in "abcdefghij")
    assert saved.notes == tuple(f"note {n}" for n in range(MAX_NOTES + 2))


# --- the first chat's questions -------------------------------------------------------------


async def test_a_hobby_reply_is_read_by_code_and_saved_offline(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    read, profile = await learner(profiles, None).read_about(
        asha.profile_id, "interests", "I love football and drawing"
    )

    assert (read.kind, read.interests) == ("answer", ("football", "drawing"))
    assert profile.interests == ("football", "drawing")


async def test_a_style_reply_is_read_and_saved(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    read, profile = await learner(profiles, None).read_about(
        asha.profile_id, "style", "step by step please"
    )

    assert (read.kind, profile.explain_style) == ("answer", "steps")


async def test_a_style_code_cannot_read_is_asked_online(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)
    profiles.answer_privacy(asha.profile_id, "2026-11-25-draft", "agreed")

    read, profile = await learner(profiles, {"style": "short"}).read_about(
        asha.profile_id, "style", "jo bhi theek lage, thoda sa"
    )

    assert (read.kind, profile.explain_style) == ("answer", "short")


@pytest.mark.parametrize("choice", ["skipped", None])
async def test_how_a_student_who_skipped_likes_things_explained_is_never_read_online(
    profiles: ProfileService, choice: PrivacyChoice | None
) -> None:
    """The first chat no longer asks them (#32); should the reply come anyway, only code reads
    it, on the laptop."""
    asha = profiles.create("Asha", 9)
    if choice is not None:
        profiles.answer_privacy(asha.profile_id, "2026-11-25-draft", choice)
    chat = WithOnline(json.dumps({"style": "short"}))

    read, profile = await ProfileLearner(chat, profiles).read_about(
        asha.profile_id, "style", "jo bhi theek lage, thoda sa"
    )

    assert chat.asked.requests == []
    assert read.kind == "unclear" and profile.explain_style is None


async def test_a_study_question_instead_of_an_answer_is_said_to_be_one(
    profiles: ProfileService,
) -> None:
    asha = profiles.create("Asha", 9)

    read, profile = await learner(profiles, None).read_about(
        asha.profile_id, "interests", "What is inertia?"
    )

    assert read.kind == "question"
    assert profile.interests == ()


@pytest.mark.parametrize("reply", ["nothing", "don't know", "   "])
async def test_no_answer_is_unclear_and_saves_nothing(
    profiles: ProfileService, reply: str
) -> None:
    asha = profiles.create("Asha", 9)

    read, profile = await learner(profiles, None).read_about(asha.profile_id, "interests", reply)

    assert read.kind == "unclear" and profile.interests == ()


@pytest.mark.parametrize("choice", ["skipped", None])
async def test_what_a_student_who_skipped_the_personal_questions_enjoys_is_never_read_online(
    profiles: ProfileService, choice: PrivacyChoice | None
) -> None:
    """Only code reads it, on the laptop: a reply code cannot read is unclear."""
    asha = profiles.create("Asha", 9)
    if choice is not None:
        profiles.answer_privacy(asha.profile_id, "2026-11-25-draft", choice)
    chat = WithOnline(json.dumps({"interests": ["origami", "chess"]}))

    read, profile = await ProfileLearner(chat, profiles).read_about(
        asha.profile_id, "interests", "Mostly origami and chess on weekends"
    )

    assert chat.asked.requests == []
    assert read.kind == "unclear" and profile.interests == ()


async def test_what_a_student_who_agreed_enjoys_is_read_online_when_code_cannot(
    profiles: ProfileService,
) -> None:
    asha = profiles.create("Asha", 9)
    profiles.answer_privacy(asha.profile_id, "2026-11-25-draft", "agreed")
    chat = WithOnline(json.dumps({"interests": ["origami", "chess"]}))

    read, profile = await ProfileLearner(chat, profiles).read_about(
        asha.profile_id, "interests", "Mostly origami and chess on weekends"
    )

    assert len(chat.asked.requests) == 1
    assert read.kind == "answer" and profile.interests == ("origami", "chess")


@pytest.mark.parametrize(
    ("asked", "reply", "read"),
    [
        ("interests", {"interests": ["origami"]}, "Mostly origami. My name is Amit, 98765 43210"),
        ("style", {"style": "short"}, "jo bhi theek lage. My name is Amit, 98765 43210"),
    ],
)
async def test_personal_details_in_a_reply_never_reach_the_online_model(
    profiles: ProfileService, asked: AboutAsked, reply: dict[str, object], read: str
) -> None:
    """As in an answer's own prompt (L1): the reply goes with the number and the name it
    gives replaced. What code reads, and what is saved, is the reply as written."""
    asha = profiles.create("Asha", 9)
    profiles.answer_privacy(asha.profile_id, "2026-11-25-draft", "agreed")
    chat = WithOnline(json.dumps(reply))

    about, _ = await ProfileLearner(chat, profiles).read_about(asha.profile_id, asked, read)

    [request] = chat.asked.requests
    sent = request.messages[1].content
    assert "Amit" not in sent and "98765" not in sent
    assert "[name]" in sent and "[phone]" in sent
    assert about.kind == "answer"


async def test_a_word_or_two_is_taken_as_the_hobby(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    read, _ = await learner(profiles, None).read_about(asha.profile_id, "interests", "Chess")

    assert read.interests == ("chess",)


def test_a_profile_made_with_both_answers_needs_no_first_chat(profiles: ProfileService) -> None:
    both = profiles.create("Asha", 9, interests=["cricket"], explain_style="short")
    one = profiles.create("Ravi", 9, interests=["cricket"])

    assert both.onboarded_at is not None
    assert one.onboarded_at is None and one.interests == ("cricket",)
