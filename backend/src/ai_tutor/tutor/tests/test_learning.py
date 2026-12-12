"""What the tutor learns about a student from their own words (tutor/learning.py)."""

import json

import pytest

from ai_tutor.llm import ChatModel
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.tutor.learning import ProfileLearner
from ai_tutor.tutor.profiles import ProfileService
from ai_tutor.tutor.records import MAX_NOTES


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


def test_a_profile_made_with_both_answers_is_onboarded_at_once(profiles: ProfileService) -> None:
    both = profiles.create("Asha", 9, interests=["cricket"], explain_style="short")
    one = profiles.create("Ravi", 9, interests=["cricket"])

    assert both.onboarded_at is not None
    assert one.onboarded_at is None and one.interests == ("cricket",)
