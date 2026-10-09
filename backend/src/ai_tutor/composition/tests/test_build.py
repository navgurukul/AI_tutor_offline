"""build(): a profile becomes running services, and a failed build leaves nothing open."""

import pytest

from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.composition import build
from ai_tutor.llm.testing import FakeChatModel


async def test_a_build_that_fails_closes_the_chat_model(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[FakeChatModel] = []

    async def aclose(self: FakeChatModel) -> None:
        closed.append(self)

    monkeypatch.setattr(FakeChatModel, "aclose", aclose)
    profile = Profile(
        "test",
        {
            "chat_model": {"provider": "fake", "reply": "Hello."},
            "knowledge_base": {"provider": "sample"},
            "prompts": {"template_set": "no-such-set"},
        },
    )

    with pytest.raises(ProfileError, match="template_set"):
        await build(profile)
    assert len(closed) == 1
