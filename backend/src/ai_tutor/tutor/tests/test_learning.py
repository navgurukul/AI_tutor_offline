"""What the tutor learns about a student from their own words (tutor/learning.py)."""

import json

import pytest

from ai_tutor.llm import ChatModel
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.tutor.learning import (
    ProfileLearner,
    hobbies_in,
    kept_interests,
    kept_notes,
    looks_like_question,
    style_in,
    worth_reading,
)
from ai_tutor.tutor.profiles import ProfileService
from ai_tutor.tutor.records import MAX_INTERESTS, MAX_NOTES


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


# --- what code keeps ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "worth"),
    [
        ("I love football, so what is a force?", True),
        ("mujhe cricket pasand hai", True),
        ("What is inertia?", False),
        ("My answer: the elephant", False),  # the app's practice reply
        ("Give me an example of this from cricket.", False),  # the app's button
    ],
)
def test_only_the_students_words_about_themselves_are_read(message: str, worth: bool) -> None:
    assert worth_reading(message) is worth


def test_an_interest_must_be_said_and_a_few_plain_words() -> None:
    message = "I love football and I play the tabla"
    offered = ["football", "tabla", "chess", "a very long hobby name here", "football", "c3po"]

    assert kept_interests(offered, message) == ("football", "tabla")


def test_nothing_private_is_kept() -> None:
    message = "My name is Asha, I live in Pune, my school is DPS and my brother plays cricket"
    assert kept_interests(["pune", "dps school", "brother cricket"], message) == ()
    assert kept_notes(["lives in pune", "goes to dps school", "name is asha"], message) == ()


def test_a_note_must_be_about_what_the_message_said() -> None:
    message = "fractions are very hard for me"

    assert kept_notes(["finds fractions hard", "loves geometry"], message) == (
        "finds fractions hard",
    )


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


# --- learning from a question, online ------------------------------------------------------


async def test_the_online_model_learns_hobbies_and_notes_from_a_question(
    profiles: ProfileService,
) -> None:
    asha = profiles.create("Asha", 9)
    reading = learner(
        profiles,
        {"interests": ["football", "my school team"], "notes": ["finds fractions hard"]},
    )

    learned = await reading.learn_from(
        asha.profile_id, "I love football but fractions are hard for me. What is a ratio?"
    )

    assert (learned.interests, learned.notes) == (("football",), ("finds fractions hard",))
    saved = profiles.get(asha.profile_id)
    assert (saved.interests, saved.notes) == (("football",), ("finds fractions hard",))


async def test_offline_nothing_is_learned_and_no_model_is_asked(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    learned = await learner(profiles, None).learn_from(asha.profile_id, "I love football")

    assert (learned.interests, learned.notes) == ((), ())


async def test_a_question_not_about_the_student_is_not_sent(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)
    chat = WithOnline(json.dumps({"interests": ["inertia"], "notes": []}))

    await ProfileLearner(chat, profiles).learn_from(asha.profile_id, "What is inertia?")

    assert chat.asked.requests == []


async def test_what_is_known_is_not_learned_twice(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9, interests=["Football"])
    reading = learner(profiles, {"interests": ["football"], "notes": []})

    learned = await reading.learn_from(asha.profile_id, "I love football")

    assert learned.interests == ()
    assert profiles.get(asha.profile_id).interests == ("Football",)


async def test_a_reply_that_is_not_json_learns_nothing(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)
    chat = WithOnline("Sure! The student likes football.")

    learned = await ProfileLearner(chat, profiles).learn_from(asha.profile_id, "I love football")

    assert (learned.interests, learned.notes) == ((), ())


def test_learning_keeps_to_the_limits(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    profiles.learn(asha.profile_id, interests=[f"hobby {c}" for c in "abcdefghij"])
    for n in range(MAX_NOTES + 2):
        profiles.learn(asha.profile_id, notes=[f"note {n}"])

    saved = profiles.get(asha.profile_id)
    assert len(saved.interests) == MAX_INTERESTS  # full: no more are added
    assert saved.notes == tuple(f"note {n}" for n in range(2, MAX_NOTES + 2))  # oldest go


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

    read, profile = await learner(profiles, {"style": "short"}).read_about(
        asha.profile_id, "style", "jo bhi theek lage, thoda sa"
    )

    assert (read.kind, profile.explain_style) == ("answer", "short")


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


async def test_a_word_or_two_is_taken_as_the_hobby(profiles: ProfileService) -> None:
    asha = profiles.create("Asha", 9)

    read, _ = await learner(profiles, None).read_about(asha.profile_id, "interests", "Chess")

    assert read.interests == ("chess",)


def test_a_profile_made_with_both_answers_needs_no_first_chat(profiles: ProfileService) -> None:
    both = profiles.create("Asha", 9, interests=["cricket"], explain_style="short")
    one = profiles.create("Ravi", 9, interests=["cricket"])

    assert both.onboarded_at is not None
    assert one.onboarded_at is None and one.interests == ("cricket",)
