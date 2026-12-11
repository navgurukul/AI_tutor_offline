"""Interactions: how the tutor is told to reply to this message, picked by code, not a model.

A modular template set (tutor/prompts.py) has one instruction file per interaction and sends
only the turn's one, so a greeting does not carry the practice-question rules and a follow-up
is not told to start a new lesson. The pick costs no model call: the turn already knows whether
the message is a practice answer, an app button or a follow-up, and a greeting or a request to
revise is told by its words.

    practice_answer  the student answered the practice question (the app's "Your turn" card)
    learning_practice  as learning, and the answer ends with a practice question: picked by code
                     (TurnService._practice_due), as the model asked to add one "now and then"
                     added one to nearly every answer (eval of 23 Nov 2026)
    revision         "revise this chapter", "a quick recap", "summarise friction"
    greeting         "hi", "thank you", "good morning": no textbook, no lesson
    follow_up        about the answer before: "explain simpler", "why?", an app button, or a
                     short reply to the tutor's own question
    learning         anything else: a new question or topic to teach

A reply typed in the chat to the practice question the last answer ended with is a
practice_answer too, so it is never told right or wrong. A short message that starts like a
question or request and names its own topic ("Explain gravity in simple words") stays a new
question, even right after the tutor asked something.
"""

import re
from typing import Literal

from ai_tutor.tutor.followups import _ASKING, _POINTING
from ai_tutor.tutor.passages import _stems

Interaction = Literal[
    "learning", "learning_practice", "follow_up", "practice_answer", "greeting", "revision"
]
INTERACTIONS: tuple[Interaction, ...] = (
    "learning",
    "learning_practice",
    "follow_up",
    "practice_answer",
    "greeting",
    "revision",
)

# Every word of a greeting or a thank-you is one of these. "ok" and "yes"/"no" are left out:
# after the tutor's question they are the student's reply, a follow-up.
_GREETING_WORDS = frozenset(
    """
    hi hii hiii hello helo hey heya namaste namaskar good morning afternoon evening night
    thanks thank thankyou thx you so much very a lot tutor teacher sir maam ma'am madam didi
    bhaiya there everyone all how are doing nice to meet bye goodbye see later dear friend
    i am im fine great well
    """.split()  # noqa: SIM905 - one word list, easier to read and edit
)
_WORD = re.compile(r"[a-z']+")
_MAX_GREETING_WORDS = 8

_REVISION = re.compile(
    r"\b(?:revise|revising|revision|recap|summar(?:y|ise|ize|ising|izing)|go over|"
    r"quick review|key points|main points)\b",
    re.IGNORECASE,
)

# A reply to the tutor's own question is short: "no", "a little", "I think it is friction".
_MAX_REPLY_WORDS = 8
# An answer to a practice question may say why: "Because Earth pulls the heavier ball more".
MAX_PRACTICE_REPLY_WORDS = 20

# "quiz": an answer to the question an offline quiz reply asked, in the chat (issue #89).
ReplyTo = Literal["check_in", "practice", "quiz"]

# How a question or a request for a lesson starts, after an optional "hi," or "ok,".
_REQUEST_START = re.compile(
    r"^\s*(?:(?:hi|hello|hey|ok|okay|sir|maam|ma'am)\b[\s,!.]*)?"
    r"(?:what|what's|whats|why|how|when|where|which|who|explain|teach|tell me about|define|"
    r"describe|let's|lets|can you|could you|change|now|just|give me|tell me|show me)\b",
    re.IGNORECASE,
)


def is_greeting(message: str) -> bool:
    """True when the message only greets, thanks or says goodbye."""
    words = _WORD.findall(message.lower())
    return 0 < len(words) <= _MAX_GREETING_WORDS and all(w in _GREETING_WORDS for w in words)


def asks_to_revise(message: str) -> bool:
    return bool(_REVISION.search(message))


# A request to be quizzed or tested: "Quiz me on refraction", "Test my understanding", "Ask me a
# question on it", "Check if I understood", "Give me 3 practice questions", "Can you provide me
# some question for that?", "Give me one more question", "Another question please", "Make a quiz
# on this". Not "What is a test tube?", "a test for starch", "Why do we have quizzes?" or "I have
# another question": each needs "me", "my" or "myself", or a request for a question.
_QUIZ = re.compile(
    r"\b(?:quiz|test|check|examine)\s+(?:me|myself|my\s+(?:understanding|knowledge))\b"
    r"|\bcheck\s+(?:if|whether)\s+i\s+(?:have\s+)?(?:understood|understand|got)\b"
    r"|\b(?:ask|give|set|provide|send|share)\s+(?:me|us)\s+"
    r"(?:a|an|one\s+more|one|some|a\s+few|few|more|another|\d+|two|three|four|five)?\s*"
    r"(?:(?:quick|short|small|practice|quiz|test)\s+)*(?:questions?|quiz|quizzes|test|problems?)\b"
    r"|\b(?:make|create|prepare)\s+(?:me\s+)?(?:a|an|one|some|\d+)?\s*"
    r"(?:(?:quick|short|small|practice)\s+)*(?:questions?|quiz)\b"
    r"|\b(?:take|give\s+me)\s+a\s+(?:(?:quick|short|small)\s+)?(?:quiz|test)\b"
    # "Another question please", not "I have another question" (the student's own to ask).
    r"|(?<!have\s)(?<!got\s)\b(?:another|one\s+more)\s+(?:(?:practice|quiz)\s+)?(?:question|quiz)\b",
    re.IGNORECASE,
)
# More than one question asked for: "some questions", "3 practice questions".
_SEVERAL = re.compile(
    r"\b(?:questions|problems|some|few|[2-9]|two|three|four|five)\b", re.IGNORECASE
)


def asks_to_be_quizzed(message: str) -> bool:
    return bool(_QUIZ.search(message))


# The words of a quiz request that name no topic: "Quiz me.", "just quiz me", "test me",
# "Another question please", "Can you provide me some question for that?".
_QUIZ_WORDS = frozenset(
    _stems(
        """
        quiz quizzes test tests me my myself us just please another one more some few question
        questions practice problem problems give ask set provide send share make create prepare
        take quick short small check whether if i understood understand understanding knowledge
        examine again now ok okay can you could would will for a an the on this that it these
        those and also then next do have got let lets
        """
    )
)


def asks_to_be_quizzed_on_the_lesson(message: str) -> bool:
    """A request to be quizzed that names no topic of its own: it is about the lesson before.
    "Quiz me on metals" names one."""
    return asks_to_be_quizzed(message) and not (
        _stems(message) - _ASKING - _QUIZ_WORDS - {str(n) for n in range(10)}
    )


def starts_like_request(message: str) -> bool:
    """It starts as a question or request does ("Can you …", "Give me …", "Explain …"): never
    a student's answer to the tutor's question."""
    return bool(_REQUEST_START.search(message))


def asks_for_several(message: str) -> bool:
    """A quiz request that asks for more than one question."""
    return bool(_SEVERAL.search(message))


def is_short_reply(message: str, max_words: int = _MAX_REPLY_WORDS) -> bool:
    """Short enough to be an answer to the tutor's question rather than a question of its own."""
    return 0 < len(message.split()) <= max_words


# Words that say how to explain, not what: "Explain step by step", "in points".
_HOW_WORDS = frozenset(_stems("step steps by point points list brief quick quickly"))


def asks_for_more(message: str, interests: tuple[str, ...] | list[str] = ()) -> bool:
    """A short request for more of the same, whose only topic words are how to explain it or
    the student's own hobbies: "Give an example from cricket", "Explain step by step". Typed
    rather than sent from the app's button, it is still about the answer before."""
    if not is_short_reply(message):
        return False
    hobby_words = _stems(" ".join(interests))
    words = _stems(message) - _ASKING
    return bool(_stems(message) & _ASKING) and not (words - _HOW_WORDS - hobby_words)


# How a question starts: "Why?", "Is it friction?", "Does mass change?".
_QUESTION_START = re.compile(
    r"^\s*(?:what|what's|whats|why|how|when|where|which|who|whom|whose|is|are|am|was|were|do|"
    r"does|did|can|could|will|would|should|shall|may|might|has|have|had)\b",
    re.IGNORECASE,
)
_TAG_QUESTION = re.compile(r"(?:,\s*)?\b(?:right|isn't it|is it not|correct|no)\s*\?\s*$", re.IGNORECASE)


def is_question(message: str) -> bool:
    """The message asks something: it ends with "?" and starts like a question or ends with a
    tag ("…, right?"). "A cricket ball?" is a tentative answer, not a question."""
    text = message.strip()
    if not text.endswith("?"):
        return False
    return bool(_QUESTION_START.search(text) or _TAG_QUESTION.search(text))


def is_new_request(message: str) -> bool:
    """Starts like a question or a request and names a topic of its own: "Explain gravity in
    simple words", "Change the topic to friction". "Why does this happen?" points back instead,
    and "Can you explain again?" names no topic."""
    if not _REQUEST_START.search(message) or _POINTING.search(message):
        return False
    return bool(_stems(message) - _ASKING)


def ends_with_question(answer: str | None) -> bool:
    """The tutor's answer ended by asking the student something (a check-in question)."""
    if not answer:
        return False
    last = answer.strip().split("\n\n")[-1].strip()
    return last.endswith("?")


def choose_interaction(
    message: str,
    *,
    practice_answer: bool,
    follow_up: bool,
    keep_pages: bool,
    replies_to: ReplyTo | None = None,
    practice_due: bool = False,
) -> Interaction:
    """The turn's interaction. `follow_up`: the turn is about an earlier one (TurnService._topic);
    `keep_pages`: an app button about the answer before; `replies_to`: the message answers the
    question the last answer ended with (TurnService._reply_to_tutor); `practice_due`: a
    teaching answer this turn should end with a practice question (TurnService._practice_due)."""
    if practice_answer:
        return "practice_answer"
    if asks_to_revise(message):
        return "revision"
    if is_greeting(message):
        return "greeting"
    if replies_to == "practice":
        return "practice_answer"
    if follow_up or keep_pages:
        return "follow_up"
    return "learning_practice" if practice_due else "learning"


def is_teaching(interaction: str) -> bool:
    """A new question being taught, with or without a practice question at the end."""
    return interaction in ("learning", "learning_practice")


# Interactions whose reply follows the student's style and uses their interests: the reminder
# after the question ("3 to 5 numbered steps", "an example from cricket") would turn a greeting
# or a revision list into a lesson in the wrong shape (eval of 23 Nov 2026).
STYLED: frozenset[str] = frozenset({"learning", "learning_practice", "follow_up"})
