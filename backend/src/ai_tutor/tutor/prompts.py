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
from dataclasses import dataclass
from pathlib import Path

from ai_tutor.common.profile import ProfileError
from ai_tutor.llm import ChatMessage

TEMPLATES = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class TemplateSet:
    name: str
    system: str  # {grade}, {subject} (its sentence is dropped when there is no subject)
    context: str  # {excerpts}, {history}, {user_message}
    question_to_english: str  # puts a question in Roman Hinglish into English
    answer_for_translation: str  # what makes an answer come through translation well

    @classmethod
    def load(cls, name: str) -> "TemplateSet":
        folder = TEMPLATES / name

        def read(part: str) -> str:
            return (folder / f"{part}.txt").read_text(encoding="utf-8").rstrip("\n")

        try:
            return cls(
                name,
                read("system"),
                read("context"),
                read("question_to_english"),
                read("answer_for_translation"),
            )
        except OSError as error:
            raise ProfileError(f"prompts.template_set: no template set named {name!r}") from error


def build_messages(
    templates: TemplateSet,
    *,
    grade: int,
    subject: str | None,
    question: str,
    excerpts: str,
    history: str = "",
    for_translation: bool = False,
) -> list[ChatMessage]:
    """With no subject, the template's sentence that names it is left out."""
    system = templates.system
    if subject is None:
        system = _SUBJECT_SENTENCE.sub("", system, count=1).lstrip()
    system = system.format(grade=grade, subject=subject_name(subject) if subject else "")
    if for_translation:
        system = f"{system}\n\n{templates.answer_for_translation}"
    context = templates.context.format(
        excerpts=excerpts, history=history, user_message=question
    )
    system = f"{system}\n\n{context}"
    return [ChatMessage("system", system), ChatMessage("user", question)]


def question_to_english_messages(templates: TemplateSet, question: str) -> list[ChatMessage]:
    return [ChatMessage("system", templates.question_to_english), ChatMessage("user", question)]


# The sentence holding {subject}, with the space before it: "... student. Subject: {subject}."
_SUBJECT_SENTENCE = re.compile(r"\s*[^.]*\{subject\}[^.]*\.")


def subject_name(subject: str) -> str:
    """The catalog's subject id as the prompt says it: "social-science" is "Social Science"."""
    return subject.replace("-", " ").title()
