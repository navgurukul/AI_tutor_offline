"""Follow-ups: questions that only make sense after the one before ("Explain this simpler").

Each question is searched on its own, so a follow-up searched as asked matches whatever in the
library happens to say "simpler" or "example", often another subject. A follow-up is searched
together with the question it follows, so its excerpts stay on the topic.
"""

import re
from collections.abc import Sequence

from ai_tutor.tutor.passages import _stems

# Words that ask for more of the same rather than name a topic, as _stems() cuts them.
_ASKING = frozenset(
    _stems(
        """
        explain explanation simpler simple simply easier easy example examples again elaborate
        detail details detailed tell know mean meaning understand understood please more less
        another give show describe short shorter long longer word words kindly okay yes sure
        """
    )
)
# Words that point back at the last answer.
_POINTING = re.compile(
    r"\b(?:this|that|it|its|these|those|them|they|he|she|him|her)\b", re.IGNORECASE
)
# A follow-up that points back names at most this many topic words: "Why does it happen?"
_MAX_POINTING_WORDS = 2


def is_follow_up(question: str) -> bool:
    """True when the question names no topic of its own, or names very little and points back."""
    topic = _stems(question) - _ASKING
    if not topic:
        return True
    return len(topic) <= _MAX_POINTING_WORDS and bool(_POINTING.search(question))


def topic_question(earlier: Sequence[str]) -> str | None:
    """The latest of the earlier questions, newest last, that is not a follow-up itself."""
    return next((question for question in reversed(earlier) if not is_follow_up(question)), None)
