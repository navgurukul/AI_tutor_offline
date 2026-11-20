"""What the tutor learns about a student from their own words.

Two ways in:

  learn_from  after an online answer, the student's question is read for what they said about
              themselves in passing ("I love football, so...", "fractions are hard for me").
              Online only: DeepSeek reads it, and only when the message talks about the student
              at all; the laptop's model is never asked, it makes too much up.
  read_about  the first chat asks what the student skipped as the profile was made: what they
              enjoy, and how they like things explained. Their reply is read by code first (a
              hobby from the app's list, "short", "step by step"), then online if code cannot.
              A reply that is a study question instead is said to be one, and the app asks it.

Whatever a model returns is checked by code before it is saved: short, said in the student's
own message, and nothing private (a name, a place, a school, a number, family). The student
sees what was learned and can take it back (the app's "I'll remember" line, and About me).
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from ai_tutor.common.logs import log_event
from ai_tutor.llm import ChatModel
from ai_tutor.tutor.practice import _ask_json
from ai_tutor.tutor.profiles import Learned, ProfileService
from ai_tutor.tutor.records import (
    INTEREST_MAX_CHARS,
    NOTE_MAX_CHARS,
    ExplainStyle,
    StudentProfile,
)

logger = logging.getLogger(__name__)

AboutAsked = Literal["interests", "style"]

# The student talks about themselves: only then is a message worth reading for what to learn.
_ABOUT_ME = re.compile(
    r"\b(?:i|i'm|im|i've|ive|i'd|me|my|mine|myself|mujhe|mujhko|main|mein|mera|meri|mere|"
    r"hum|humko|hamara|hamari)\b",
    re.I,
)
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
# App messages, not the student's own words about themselves.
_APP_MESSAGE = re.compile(r"^(?:my answer:|give me an example|can you |tell me more)", re.I)
_MAX_INTEREST_WORDS = 3
_MAX_NOTE_WORDS = 10
_MESSAGE_MAX_CHARS = 600  # what is sent to be read; a longer one is a pasted text

_LEARN = """You read one message a school student in India sent their tutor. List only what the \
student says about themselves that would help the tutor teach them.

Reply with JSON only:
{"interests": ["a hobby or interest the student says they enjoy, in one to three words"],
 "notes": ["a short note about how they learn, in at most eight words"]}

Rules:
- Only what the student says about themselves in this message, never about other people.
- Interests: things they enjoy or love doing, like "football", "drawing", "cooking". A school \
topic they are asking about is not an interest.
- Notes: a subject or topic they find hard or easy ("finds fractions hard"), how they like to \
learn ("likes diagrams"), or a goal ("preparing for board exams").
- Never include a name, age, school, place, phone number, email, family member, religion, \
feelings or anything private.
- Write each one in plain lowercase English words.
- If there is nothing, reply {"interests": [], "notes": []}."""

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

    def nothing(self, profile_id: str) -> Learned:
        """Nothing learned: the profile as it is."""
        return Learned(self._profiles.get(profile_id))

    async def learn_from(self, profile_id: str, message: str) -> Learned:
        """Reads the student's message for what to remember, online. Returns what was added;
        nothing offline, or when the message is not about the student."""
        profile = self._profiles.get(profile_id)
        if not worth_reading(message):
            return Learned(profile)
        model = await self._online()
        if model is None:
            return Learned(profile)
        try:
            data = await _ask_json(model, _LEARN, message[:_MESSAGE_MAX_CHARS], 120)
        except Exception as error:
            log_event(
                logger, "profile.learn_failed", reason=type(error).__name__,
                level=logging.WARNING,
            )
            return Learned(profile)
        interests = kept_interests(_strings(data, "interests"), message)
        notes = kept_notes(_strings(data, "notes"), message)
        learned = self._profiles.learn(profile_id, interests, notes)
        log_event(
            logger,
            "profile.learned",
            offered=len(_strings(data, "interests")) + len(_strings(data, "notes")),
            interests=len(learned.interests),
            notes=len(learned.notes),
        )
        return learned

    async def read_about(
        self, profile_id: str, asked: AboutAsked, reply: str
    ) -> tuple[AboutReply, StudentProfile]:
        """Reads the reply to a first-chat question, and saves what it answered."""
        profile = self._profiles.get(profile_id)
        read = await self._read(asked, reply)
        if read.kind == "answer" and read.interests:
            profile = self._profiles.learn(profile_id, interests=read.interests).profile
        if read.kind == "answer" and read.explain_style:
            profile = self._profiles.update(profile_id, explain_style=read.explain_style)
        log_event(logger, "profile.about_read", asked=asked, kind=read.kind)
        return read, profile

    async def _read(self, asked: AboutAsked, reply: str) -> AboutReply:
        text = " ".join(reply.split())
        if not text or _NOTHING.match(text):
            return AboutReply("unclear")
        if asked == "style":
            style = style_in(text)
            if style is not None:
                return AboutReply("answer", explain_style=style)
            if looks_like_question(text):
                return AboutReply("question")
            model = await self._online()
            if model is not None:
                try:
                    data = await _ask_json(model, _STYLE, text[:_MESSAGE_MAX_CHARS], 20)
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
        model = await self._online()
        if model is not None:
            try:
                data = await _ask_json(model, _LEARN, text[:_MESSAGE_MAX_CHARS], 120)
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


def worth_reading(message: str) -> bool:
    """The student's own words about themselves, not an app button's question."""
    text = message.strip()
    return bool(text) and not _APP_MESSAGE.match(text) and bool(_ABOUT_ME.search(text))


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


def kept_notes(offered: Sequence[str], message: str) -> tuple[str, ...]:
    """The notes that are short, about something the message said, and nothing private."""
    kept: list[str] = []
    for note in offered:
        cleaned = " ".join(note.split()).strip(" .")
        if (
            cleaned
            and len(cleaned) <= NOTE_MAX_CHARS
            and len(cleaned.split()) <= _MAX_NOTE_WORDS
            and not _PRIVATE.search(cleaned)
            and _said_in(cleaned, message, any_word=True)
            and cleaned.lower() not in {k.lower() for k in kept}
        ):
            kept.append(cleaned)
    return tuple(kept)


def _said_in(phrase: str, message: str, *, any_word: bool = False) -> bool:
    """The message says it: every word of an interest, or one real word of a note. A message
    in another script (Hindi in Devanagari) cannot be compared word for word, so it passes."""
    if not message.isascii():
        return True
    words = [w for w in re.findall(r"[a-z]+", phrase.lower()) if len(w) > 3 or not any_word]
    if not words:
        return False
    found = [_names(message, w) for w in words]
    return any(found) if any_word else all(found)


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
