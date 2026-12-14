"""What the app keeps of a student's profile while they chat."""

from ai_tutor.llm import ChatModel
from ai_tutor.tutor.profiles import ProfileService
from ai_tutor.tutor.records import StudentProfile


class ProfileLearner:
    def __init__(self, chat: ChatModel, profiles: ProfileService) -> None:
        self._chat = chat
        self._profiles = profiles

    def nothing(self, profile_id: str) -> StudentProfile:
        """Nothing learned: the profile as it is."""
        return self._profiles.get(profile_id)

    async def learn_from(self, profile_id: str, message: str) -> StudentProfile:
        """Chat learning requires a completed turn and is handled by MemoryService."""
        _ = message
        return self._profiles.get(profile_id)
