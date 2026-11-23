"""The chat messages for a turn, built from a template set (02 §5 step 6).

The wording is data in templates/<set>/, so a model that needs other words gets a new set and
a profile line rather than a code change. The layout is the POC's, measured with qwen3.5:2b on
the reference laptop:

    [system]  persona and style rule      the same every turn, so the engine's prompt cache
              how to use the excerpts     covers it
              the excerpts
              the previous question       one completed exchange from this session
              and answer
              the latest question
    [user]    the question

History is included in the context template, not as additional chat messages.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ai_tutor.common.profile import ProfileError
from ai_tutor.llm import ChatMessage

TEMPLATES = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class TemplateSet:
    name: str
    system: str  # {grade}, {subject} (its sentence is dropped when there is no subject)
    # {excerpts}, {history}, {user_message}, and optionally what the student told the tutor
    # (StudentContext): {student}, {teaching_style}, {language}. A set without them never
    # sends them. No other field is filled: a template that names one fails to load.
    context: str

    @classmethod
    def load(cls, name: str) -> "TemplateSet":
        folder = TEMPLATES / name

        def read(part: str) -> str:
            return (folder / f"{part}.txt").read_text(encoding="utf-8").rstrip("\n")

        try:
            templates = cls(name, read("system"), read("context"))
        except OSError as error:
            raise ProfileError(f"prompts.template_set: no template set named {name!r}") from error
        templates.check()
        return templates

    def check(self) -> None:
        """Refuses, at startup, a template naming a field no turn fills: otherwise every
        question would fail as its prompt is built."""
        for part, text, known in (
            ("system", self.system, _SYSTEM_FIELDS),
            ("context", self.context, _CONTEXT_FIELDS),
        ):
            unknown = {field for field in _FIELD.findall(text)} - known
            if unknown:
                raise ProfileError(
                    f"prompts.template_set {self.name!r}: {part}.txt names "
                    f"{', '.join(sorted('{' + f + '}' for f in unknown))}, which nothing fills"
                )


_FIELD = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
_SYSTEM_FIELDS = frozenset({"grade", "subject"})
_CONTEXT_FIELDS = frozenset(
    {
        "excerpts", "history", "user_message", "student", "teaching_style", "language",
        "teaching_notes",
    }
)


@dataclass(frozen=True)
class StudentContext:
    """What the student told the tutor, as the prompt says it.

    As built, it is the online model's: their interests, for an example in every explanation
    and now and then in the practice question, and the study notes learned from their words.
    `offline()` is the laptop model's: a doubt solver, told only how to explain. Its examples
    come from the app's "example from football" button, not from the 2B on its own.
    """

    student: str = ""  # their interests and study notes (student_note)
    teaching_style: str = "not chosen"
    language: str = "English"
    # Said again right after the question: a small model follows what it read last, and lets
    # a rule deep in a long prompt slip (02 §5: the 2B wrote steps when asked for short).
    reminder: str = ""
    interests: tuple[str, ...] = ()  # as the student chose them, for the reviewed examples
    offline_reminder: str = ""  # the reminder without the interests

    def offline(self) -> "StudentContext":
        return replace(self, student="", reminder=self.offline_reminder)


def build_messages(
    templates: TemplateSet,
    *,
    grade: int,
    subject: str | None,
    question: str,
    excerpts: str,
    history: str = "",
    student: StudentContext | None = None,
    teaching_notes: str = "",
) -> list[ChatMessage]:
    """With no subject, the template's sentence that names it is left out."""
    told = student or StudentContext()
    context = templates.context.format(
        excerpts=excerpts,
        history=history,
        user_message=question,
        student=told.student,
        teaching_style=told.teaching_style,
        language=told.language,
        teaching_notes=teaching_notes,
    )
    system = f"{_persona(templates, grade, subject)}\n\n{context}"
    return [ChatMessage("system", system), ChatMessage("user", question)]


def system_prefix(templates: TemplateSet, *, grade: int, subject: str | None) -> str:
    """The start of the system message that is the same for every question in this class and
    subject: everything before the excerpts. The engine reads it once when it is primed with it
    (ChatModel.prime), and each question then reads only what follows."""
    context = templates.context[: templates.context.index("{excerpts}")]
    return f"{_persona(templates, grade, subject)}\n\n{context}"


def _persona(templates: TemplateSet, grade: int, subject: str | None) -> str:
    system = templates.system
    if subject is None:
        system = _SUBJECT_SENTENCE.sub("", system, count=1).lstrip()
    return system.format(grade=grade, subject=subject_name(subject) if subject else "")


# The sentence holding {subject}, with the space before it: "... student. Subject: {subject}."
_SUBJECT_SENTENCE = re.compile(r"\s*[^.]*\{subject\}[^.]*\.")


def subject_name(subject: str) -> str:
    """The catalog's subject id as the prompt says it: "social-science" is "Social Science"."""
    return subject.replace("-", " ").title()


# What the student chose when the tutor first met them. The system prompt says what each one
# means (short: 2 or 3 sentences; step by step: 3 to 5 numbered steps).
_STYLES = {"short": "Short and quick", "steps": "Step by step"}
_LANGUAGES = {"en": "English", "hi": "Hindi"}


def student_context(
    interests: Sequence[str],
    explain_style: str | None,
    language: str,
    notes: Sequence[str] = (),
    hobbies: Sequence[str] = (),
    favourite_games: Sequence[str] = (),
    movie_preferences: Sequence[str] = (),
    missing_fields: Sequence[str] = (),
) -> StudentContext:
    """What the student told the tutor about themselves, for the prompt."""
    name = _LANGUAGES.get(language.split("-")[0].lower(), "English")
    all_prefs = [*interests, *favourite_games, *hobbies, *movie_preferences]
    return StudentContext(
        student=student_note(
            interests,
            notes,
            name,
            hobbies=hobbies,
            favourite_games=favourite_games,
            movie_preferences=movie_preferences,
            missing_fields=missing_fields,
        ),
        teaching_style=_STYLES.get(explain_style or "", "not chosen"),
        language=name,
        reminder=_reminder(all_prefs, explain_style, name),
        interests=tuple(all_prefs),
        offline_reminder=_reminder((), explain_style, name),
    )


_REMINDERS = {
    "short": "Keep it short and quick: 2 or 3 short sentences, no headings or lists.",
    "steps": "Explain it step by step: 3 to 5 short numbered steps, one idea in each.",
}


def _reminder(interests: Sequence[str], explain_style: str | None, language: str) -> str:
    """How the student wants it, in one line for the end of their message."""
    parts = []
    if explain_style in _REMINDERS:
        parts.append(_REMINDERS[explain_style])
    if interests:
        choices = " or ".join(interests[:3])
        parts.append(
            f"Add one short example from {choices}, in {language}, that fits the topic; keep "
            "the facts correct."
        )
    return " ".join(parts)


def student_note(
    interests: Sequence[str],
    notes: Sequence[str] = (),
    language: str = "English",
    hobbies: Sequence[str] = (),
    favourite_games: Sequence[str] = (),
    movie_preferences: Sequence[str] = (),
    missing_fields: Sequence[str] = (),
) -> str:
    """The student's personalization preferences, study notes, and missing preference fields.

    Preferences are hooks for natural analogies and examples, never the topic.
    """
    lines = []

    pref_details = []
    if interests:
        pref_details.append(f"Interests: {', '.join(interests)}.")
    if hobbies:
        pref_details.append(f"Hobbies: {', '.join(hobbies)}.")
    if favourite_games:
        pref_details.append(f"Favourite Games: {', '.join(favourite_games)}.")
    if movie_preferences:
        pref_details.append(f"Movie Preferences: {', '.join(movie_preferences)}.")

    if pref_details:
        prefs_str = " ".join(pref_details)
        lines.append(
            f"{prefs_str} In every explanation, after the answer itself, give one short example "
            f"from the interest/preference that fits the topic best, in {language}, and say it simply. "
            f"Keep every fact correct: if none of them fits the topic, use an everyday example instead. "
            f"Set the practice question in one of these preferences naturally (e.g., using games like Cricket "
            f"or Kabaddi for physics concepts), not every time."
        )

    if missing_fields:
        missing_str = ", ".join(missing_fields)
        first_missing = missing_fields[0].replace("_", " ")
        lines.append(
            f"Missing preferences: The student has not yet shared preferences for: {missing_str}. "
            f"During natural conversation breaks (never immediately, never interrogate, and never all at once), "
            f"gently ask the student about one missing category at a time (e.g., starting with their {first_missing}) "
            f"to learn what they enjoy."
        )

    if notes:
        lines.append(
            f"What the student has told you: {'; '.join(notes)}. Use it to pitch your "
            "explanation; do not mention it unless it helps."
        )
    return "\n".join(lines)
