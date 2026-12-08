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

A modular set (one with a modules.txt, such as deepseek-v2) builds its system message from the
files modules.txt lists, in that order, so the fixed instructions are kept in small files and
the start stays the same for every question. Its interactions/ folder holds one file per way of
replying (tutor/interactions.py). The line `@interactions` in modules.txt puts all of them in
the system message, each under its reply type, so DeepSeek caches them with the rest; the turn's
{interaction} then only names its reply type. Without that line, the turn's whole instruction is
filled into {interaction}, after the excerpts, where it is not cached. Its context leaves out
each paragraph whose field is empty, so an empty section costs no tokens.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from ai_tutor.common.profile import ProfileError
from ai_tutor.llm import ChatMessage
from ai_tutor.tutor.interactions import INTERACTIONS

TEMPLATES = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class TemplateSet:
    name: str
    system: str  # {grade}, {subject} (its sentence is dropped when there is no subject)
    # {excerpts}, {history}, {user_message}, and optionally what the student told the tutor
    # (StudentContext): {student}, {teaching_style}, {language}. A set without them never
    # sends them. No other field is filled: a template that names one fails to load.
    context: str
    # A modular set's ways of replying, by interaction (interactions/<name>.txt); one is filled
    # into {interaction}. Empty for a set without them, which then never sends one.
    interactions: Mapping[str, str] = field(default_factory=dict)
    # Leave out each paragraph of the context whose field is empty (a modular set does).
    drops_empty: bool = False
    # Every interaction's instructions are in the system message (`@interactions`), so the
    # turn's {interaction} only names its reply type.
    interactions_in_system: bool = False

    @classmethod
    def load(cls, name: str) -> "TemplateSet":
        folder = TEMPLATES / name

        def read(part: str) -> str:
            return (folder / f"{part}.txt").read_text(encoding="utf-8").rstrip("\n")

        try:
            modules = folder / "modules.txt"
            if modules.is_file():
                listed = [
                    line.strip()
                    for line in modules.read_text(encoding="utf-8").splitlines()
                    if line.strip() and not line.lstrip().startswith("#")
                ]
                interactions = {
                    path.stem: path.read_text(encoding="utf-8").strip()
                    for path in sorted((folder / "interactions").glob("*.txt"))
                }
                templates = cls(
                    name,
                    "\n\n".join(
                        reply_types(interactions) if module == _INTERACTIONS_MODULE
                        else read(module)
                        for module in listed
                    ),
                    read("context"),
                    interactions,
                    drops_empty=True,
                    interactions_in_system=_INTERACTIONS_MODULE in listed,
                )
            else:
                templates = cls(name, read("system"), read("context"))
        except OSError as error:
            raise ProfileError(
                f"prompts.template_set: no template set named {name!r}, or a file it lists "
                f"is missing ({error.filename})"
            ) from error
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
        if self.interactions:
            missing = set(INTERACTIONS) - set(self.interactions)
            if missing:
                raise ProfileError(
                    f"prompts.template_set {self.name!r}: interactions/ has no "
                    f"{', '.join(sorted(missing))}.txt"
                )
            for interaction, text in self.interactions.items():
                if _FIELD.findall(text):
                    raise ProfileError(
                        f"prompts.template_set {self.name!r}: interactions/{interaction}.txt "
                        "names a field; an interaction is filled in as it is"
                    )


_INTERACTIONS_MODULE = "@interactions"


def reply_types(interactions: Mapping[str, str]) -> str:
    """Every interaction's instructions under its reply type, in INTERACTIONS order, for the
    system message: the same for every question, so it is cached."""
    blocks = [
        (
            "REPLY TYPES\nThe end of the context says this message's reply type, under \"How to "
            "reply to this message\". Follow the instructions for that reply type only."
        )
    ]
    blocks += [
        f'Reply type "{name}":\n{interactions[name]}'
        for name in INTERACTIONS
        if name in interactions
    ]
    return "\n\n".join(blocks)


_FIELD = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
_SYSTEM_FIELDS = frozenset({"grade", "subject"})
_CONTEXT_FIELDS = frozenset(
    {
        "excerpts", "history", "user_message", "student", "teaching_style", "language",
        "teaching_notes", "interaction", "profile", "app_note",
    }
)


@dataclass(frozen=True)
class StudentContext:
    """What the student told the tutor, as the prompt says it.

    As built, it is the online model's: their interests, for an example when one fits the topic
    and now and then in the practice question, and the study notes learned from their words.
    `offline()` is the laptop model's: a doubt solver, told only how to explain. Its examples
    are everyday life, or the interest the student asks for (the app's "Example from" button):
    given the student's interests, the 2B copied "Example from: cycling" into its answer and
    bent facts to fit them (30 Nov 2026).
    """

    student: str = ""  # their interests and study notes (student_note)
    # The same facts without the instructions around them, for a set that states the rule
    # once in its system message (deepseek-v2's {profile}).
    facts: str = ""
    teaching_style: str = "not chosen"
    language: str = "English"
    # Said again right after the question, for the laptop's model only (offline()): a small
    # model follows what it read last, and lets a rule deep in a long prompt slip (02 §5: the
    # 2B wrote steps when asked for short). DeepSeek gets none: its system message holds the
    # profile and style, cached, and app text stays out of the student's message.
    reminder: str = ""
    interests: tuple[str, ...] = ()  # as the student chose them, for the reviewed examples
    offline_reminder: str = ""  # the laptop's: the style only
    # The laptop's teaching style ("": teaching_style). Not the same when DeepSeek is not told
    # it: a student who skipped the personal questions (student_context's style_online).
    offline_style: str = ""

    def offline(self) -> "StudentContext":
        return replace(
            self,
            student="",
            facts="",
            teaching_style=self.offline_style or self.teaching_style,
            reminder=self.offline_reminder,
        )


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
    interaction: str = "",
    app_note: str = "",
) -> list[ChatMessage]:
    """With no subject, the template's sentence that names it is left out. `interaction` names
    how to reply (tutor/interactions.py); a set without interactions ignores it. `app_note` is
    what the app itself tells the model about this message (the question a follow-up is about,
    the reviewed correction), kept out of the student's message so that message is only the
    student's. A set without {app_note} receives it separately in the system message."""
    told = student or StudentContext()
    values = {
        "excerpts": excerpts,
        "history": history,
        "user_message": question,
        "student": told.student,
        "profile": told.facts,
        "teaching_style": told.teaching_style,
        "language": told.language,
        "teaching_notes": teaching_notes,
        "interaction": _interaction(templates, interaction),
        "app_note": app_note,
    }
    layout = templates.context
    if templates.drops_empty:
        layout = "\n\n".join(
            paragraph
            for paragraph in layout.split("\n\n")
            if all(values.get(name) for name in _FIELD.findall(paragraph))
        )
    context = layout.format(**values)
    system = f"{_persona(templates, grade, subject)}\n\n{context}"
    if app_note and "{app_note}" not in templates.context:
        system += f"\n\nA note from the app about this message (not from the student):\n{app_note}"
    return [ChatMessage("system", system), ChatMessage("user", question)]


def _interaction(templates: TemplateSet, interaction: str) -> str:
    """What fills {interaction}: the reply type's name when the system message holds every
    reply type's instructions, else that reply type's instructions; "" for an unknown one."""
    if interaction not in templates.interactions:
        return ""
    if templates.interactions_in_system:
        return f'Reply type: "{interaction}". Follow its instructions under REPLY TYPES.'
    return templates.interactions[interaction]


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
    goals: Sequence[str] = (),
    strengths: Sequence[str] = (),
    difficulties: Sequence[str] = (),
    recent_interests: Sequence[str] = (),
    *,
    style_online: bool = True,
) -> StudentContext:
    """What the student told the tutor about themselves, for the prompt. `recent_interests`:
    every interest, game and movie, newest first, so the reminder names the latest few; without
    it, the lists in the order given. `style_online` False: how they like things explained is
    for the laptop's model only, and DeepSeek reads "not chosen"."""
    name = _LANGUAGES.get(language.split("-")[0].lower(), "English")
    style = _STYLES.get(explain_style or "", "not chosen")
    all_prefs = list(recent_interests) or [
        *interests, *favourite_games, *hobbies, *movie_preferences
    ]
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
        facts=student_facts(
            interests,
            notes,
            hobbies=hobbies,
            favourite_games=favourite_games,
            movie_preferences=movie_preferences,
            goals=goals,
            strengths=strengths,
            difficulties=difficulties,
            missing_fields=missing_fields,
        ),
        teaching_style=style if style_online else "not chosen",
        language=name,
        interests=tuple(all_prefs),
        offline_reminder=_REMINDERS.get(explain_style or "", ""),
        offline_style=style,
    )


_REMINDERS = {
    "short": "Keep it short and quick: 2 or 3 short sentences, no headings or lists.",
    "steps": "Explain it step by step: 3 to 5 short numbered steps, one idea in each.",
}


def student_facts(
    interests: Sequence[str],
    notes: Sequence[str] = (),
    hobbies: Sequence[str] = (),
    favourite_games: Sequence[str] = (),
    movie_preferences: Sequence[str] = (),
    goals: Sequence[str] = (),
    strengths: Sequence[str] = (),
    difficulties: Sequence[str] = (),
    missing_fields: Sequence[str] = (),
) -> str:
    """What the student told the tutor, as plain facts; "" if nothing. The rule for using them
    is in the template set's system message (deepseek-v2 teaching.txt)."""
    lines = []
    if interests:
        lines.append(f"Interests: {', '.join(interests)}.")
    if hobbies:
        lines.append(f"Hobbies: {', '.join(hobbies)}.")
    if favourite_games:
        lines.append(f"Favourite games: {', '.join(favourite_games)}.")
    if movie_preferences:
        lines.append(f"Movie preferences: {', '.join(movie_preferences)}.")
    if goals:
        lines.append(f"Goals (study or career): {'; '.join(goals)}.")
    if strengths:
        lines.append(f"Good at: {'; '.join(strengths)}.")
    if difficulties:
        lines.append(f"Finds hard: {'; '.join(difficulties)}.")
    if notes:
        lines.append(f"What the student has told you: {'; '.join(notes)}.")
    if missing_fields and lines:
        missing = ", ".join(field.replace("_", " ") for field in missing_fields)
        lines.append(f"Not shared yet: {missing}.")
    return "\n".join(lines)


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
