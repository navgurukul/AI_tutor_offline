"""Read replies to the profile's first-chat personalization questions."""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from ai_tutor.common.logs import log_event
from ai_tutor.guardrails import Redactor, computer_name, stated_names
from ai_tutor.llm import ChatModel
from ai_tutor.tutor.practice import _ask_json
from ai_tutor.tutor.profiles import ProfileService
from ai_tutor.tutor.records import (
    INTEREST_MAX_CHARS,
    ExplainStyle,
    StudentProfile,
)

logger = logging.getLogger(__name__)

AboutAsked = Literal["interests", "style"]

# Never kept, whatever a model says: who or where the student is, numbers (an age, a phone),
# family and friends, and what is nobody's business.
_PRIVATE = re.compile(
    r"\d|@|https?:|www\.|\b(?:school|class|address|phone|mobile|number|email|e-mail|live|lives|"
    r"living|street|road|village|city|town|district|name|named|called|age|birthday|"
    r"mother|father|mom|mum|dad|papa|mummy|brother|sister|bhai|didi|family|friend|friends|"
    r"teacher|sir|madam|password|aadhaar|religion|caste|god|boyfriend|girlfriend|crush|"
    r"sad|depressed|hurt|abuse|bully|bullied)\b",
    re.I,
)
_MAX_INTEREST_WORDS = 3
_MESSAGE_MAX_CHARS = 600  # what is sent to be read; a longer one is a pasted text

_INTERESTS = """You read a school student's reply to a first-chat question about what they \
enjoy. Return JSON only: {"interests": ["a hobby or interest they say they enjoy"]}.

Use only this student's reply. Do not list school topics they are asking about or anything \
about another person. Never include a name, age, school, place, phone, email, family member, \
religion, or other private information. Use plain lowercase English words. If no interest is \
clear, return {"interests": []}."""

_STYLE = """A school student in India was asked: "Do you like answers short and quick, or \
step by step?" Read their reply.

Reply with JSON only: {"style": "short"} or {"style": "steps"}, or {"style": null} if the \
reply does not choose."""

# The app's hobbies (frontend learnText.ts INTEREST_OPTIONS), and words that mean them.
_HOBBIES: dict[str, tuple[str, ...]] = {
    "cricket": ("cricket", "batting", "bowling"),
    "football": ("football", "soccer"),
    "kabaddi": ("kabaddi",),
    "badminton": ("badminton",),
    "drawing": ("drawing", "draw", "painting", "paint", "sketching", "sketch", "art"),
    "cooking": ("cooking", "cook", "baking", "bake"),
    "music": ("music", "singing", "sing", "songs", "song", "guitar", "piano", "tabla"),
    "dance": ("dance", "dancing"),
    "video games": (
        "video games", "video game", "gaming", "games", "minecraft", "pubg", "free fire",
    ),
    "animals": ("animals", "animal", "pets", "pet", "dogs", "dog", "cats", "cat", "birds"),
    "space": ("space", "stars", "planets", "rockets", "astronomy"),
    "movies": ("movies", "movie", "films", "film", "cinema", "cartoons"),
    "plants": ("plants", "gardening", "farming", "garden"),
    "cycling": ("cycling", "cycle", "bicycle"),
    "reading": ("reading", "books", "stories", "novels", "comics"),
}
# "I like chess and karate", "I love to swim": what follows is what they enjoy.
_ENJOY = re.compile(
    r"\b(?:like|love|enjoy|play|playing|pasand|into)\s+(?:to\s+|playing\s+|doing\s+|watching\s+)?"
    r"([a-z][a-z ,&-]{1,40})",
    re.I,
)
_NOTHING = re.compile(
    r"^\s*(?:no|nothing|none|nope|not really|nothing much|kuch nahi|kuch nahin|pata nahi|"
    r"don'?t know|dont know|idk|skip|later)\W*$",
    re.I,
)
_SHORT = re.compile(
    r"\b(?:short|shorter|quick|quickly|brief|small|fast|chhota|chota|jaldi)\b", re.I
)
_STEPS = re.compile(
    r"\b(?:step|steps|stepwise|step-by-step|detail|detailed|details|long|slowly|properly|"
    r"examples?|vistar)\b",
    re.I,
)
_QUESTION_START = re.compile(
    r"^\s*(?:what|why|how|when|where|which|who|whom|explain|define|describe|tell me about|"
    r"solve|find|calculate|kya|kaise|kyun|kyon|kaun)\b",
    re.I,
)


@dataclass(frozen=True)
class AboutReply:
    """What the student's reply to a first-chat question said.

    answer    it answered: what it gave is saved (interests, explain_style)
    question  it is a study question instead: the app asks it, and does not ask again
    unclear   nothing could be read from it: the app says "no problem" and moves on
    """

    kind: Literal["answer", "question", "unclear"]
    interests: tuple[str, ...] = ()
    explain_style: ExplainStyle | None = None


class ProfileLearner:
    def __init__(self, chat: ChatModel, profiles: ProfileService) -> None:
        self._chat = chat
        self._profiles = profiles
        # Replaced, with any name the student gives, in everything sent to the online model.
        self._computer_name = computer_name()

    def nothing(self, profile_id: str) -> StudentProfile:
        """Nothing learned: the profile as it is."""
        return self._profiles.get(profile_id)

    async def learn_from(self, profile_id: str, message: str) -> StudentProfile:
        """Chat learning requires a completed turn and is handled by MemoryService."""
        _ = message
        return self._profiles.get(profile_id)

    async def read_about(
        self, profile_id: str, asked: AboutAsked, reply: str
    ) -> tuple[AboutReply, StudentProfile]:
        """Reads the reply to a first-chat question, and saves what it answered."""
        profile = self._profiles.get(profile_id)
        read = await self._read(asked, reply, agreed=profile.agreed_to_personal)
        if read.kind == "answer" and read.interests:
            profile = self._profiles.learn(profile_id, interests=read.interests)
        if read.kind == "answer" and read.explain_style:
            profile = self._profiles.update(profile_id, explain_style=read.explain_style)
        log_event(logger, "profile.about_read", asked=asked, kind=read.kind)
        return read, profile

    async def _read(self, asked: AboutAsked, reply: str, *, agreed: bool) -> AboutReply:
        text = " ".join(reply.split())
        if not text or _NOTHING.match(text):
            return AboutReply("unclear")
        # How they like answers is not a personal question: the style goes with every online
        # answer anyway, so a reply code cannot read is asked online whatever the student chose.
        if asked == "style":
            style = style_in(text)
            if style is not None:
                return AboutReply("answer", explain_style=style)
            if looks_like_question(text):
                return AboutReply("question")
            model = await self._online()
            if model is not None:
                try:
                    data = await _ask_json(model, _STYLE, self._sent(text), 20)
                except Exception:
                    data = None
                found = data.get("style") if data else None
                if found in ("short", "steps"):
                    return AboutReply("answer", explain_style=found)
            return AboutReply("unclear")

        hobbies = hobbies_in(text)
        if hobbies:
            return AboutReply("answer", interests=hobbies)
        if looks_like_question(text):
            return AboutReply("question")
        # What they enjoy is read online only if they agreed to the personal questions; code
        # still reads it here, and it stays on the laptop.
        model = await self._online() if agreed else None
        if model is not None:
            try:
                data = await _ask_json(model, _INTERESTS, self._sent(text), 60)
            except Exception:
                data = None
            found = kept_interests(_strings(data, "interests"), text)
            if found:
                return AboutReply("answer", interests=found)
        # A word or two, as "chess": that is the answer.
        if len(text.split()) <= _MAX_INTEREST_WORDS:
            found = kept_interests([text.strip(".!,")], text)
            if found:
                return AboutReply("answer", interests=found)
        return AboutReply("unclear")

    async def _online(self) -> ChatModel | None:
        online = getattr(self._chat, "online_model", None)
        return await online() if online is not None else None

    def _sent(self, text: str) -> str:
        """The reply as the online model reads it: personal details replaced (L1), as in an
        answer's own prompt. Names: the laptop's, and any the reply gives ("my name is Amit").
        Replaced before the reply is cut to length, so a number at the cut is not missed. Code
        reads, and saves from, the reply as written."""
        redact = Redactor([self._computer_name, *stated_names(text)])
        return redact(text).text[:_MESSAGE_MAX_CHARS]


def hobbies_in(text: str) -> tuple[str, ...]:
    """The app's hobbies the reply names, then what follows "I like", in the order said."""
    lowered = f" {text.lower()} "
    found: list[tuple[int, str]] = []
    for hobby, words in _HOBBIES.items():
        at = min(
            (m.start() for w in words for m in re.finditer(rf"\b{re.escape(w)}\b", lowered)),
            default=None,
        )
        if at is not None:
            found.append((at, hobby))
    # The app's own hobbies, found by code: kept as they are, though "soccer" was said.
    named = [hobby for _, hobby in sorted(found)]
    others = []
    for match in _ENJOY.finditer(text):
        for part in re.split(r",|&|\band\b|\bor\b", match.group(1), flags=re.I):
            part = part.strip(" .-")
            if part and not any(_names(part, w) for h in named for w in (h, *_HOBBIES.get(h, ()))):
                others.append(part)
    return (*named, *(i for i in kept_interests(others, text) if i not in named))


def style_in(text: str) -> ExplainStyle | None:
    """"short", "step by step": the style the reply chooses; None if it names both or neither."""
    short, steps = bool(_SHORT.search(text)), bool(_STEPS.search(text))
    if short == steps:
        return None
    return "short" if short else "steps"


def looks_like_question(text: str) -> bool:
    """A study question rather than an answer about the student: "what is inertia?"."""
    words = text.split()
    return (text.rstrip().endswith("?") and len(words) >= 3) or (
        bool(_QUESTION_START.match(text)) and len(words) >= 3
    )


def kept_interests(offered: Sequence[str], message: str) -> tuple[str, ...]:
    """The interests that are a few plain words, said in the message, and nothing private."""
    kept: list[str] = []
    for interest in offered:
        cleaned = " ".join(interest.lower().split()).strip(" .,!-")
        if (
            cleaned
            and len(cleaned) <= INTEREST_MAX_CHARS
            and len(cleaned.split()) <= _MAX_INTEREST_WORDS
            and all(ch.isalpha() or ch in " -" for ch in cleaned)
            and not _PRIVATE.search(cleaned)
            and _said_in(cleaned, message)
            and not _a_place_in(cleaned, message)
            and cleaned not in kept
        ):
            kept.append(cleaned)
    return tuple(kept)


def _said_in(phrase: str, message: str) -> bool:
    """Every word of an interest must appear in the student's message."""
    if not message.isascii():
        return True
    words = [word for word in re.findall(r"[a-z]+", phrase.lower()) if len(word) > 3]
    return bool(words) and all(_names(message, word) for word in words)


def _a_place_in(phrase: str, message: str) -> bool:
    """The message says it as where the student is: "I live in Pune", "from Pune"."""
    return re.search(
        rf"\b(?:in|from|at|near)\s+{re.escape(phrase)}\b", message, re.I
    ) is not None


def _names(text: str, word: str) -> bool:
    """`text` has `word` or a form of it: "football" in "footballer", "draw" in "drawing"."""
    stem = word.lower()[: max(4, len(word) - 3)] if len(word) > 5 else word.lower()
    return re.search(rf"\b{re.escape(stem)}", text.lower()) is not None


def _strings(data: dict[str, object] | None, key: str) -> list[str]:
    value = data.get(key) if data else None
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]
