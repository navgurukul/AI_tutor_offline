"""The chat messages for a turn, built from a template set (02 §5 step 6).

The wording is data in templates/<set>/, so a model that needs other words gets a new set and
a profile line rather than a code change. The layout is the POC's, measured with qwen3.5:2b on
the reference laptop:

    [system]  persona and style rule      the same every turn, so the engine's prompt cache
              how to use the excerpts     covers it
              the excerpts                here, never beside the question: next to it they
                                          drowned out follow-ups (11 of 12 answered from the
                                          conversation here, 5 of 12 there)
    [user]    the question

There is never an assistant turn. Sending the previous answer back cost about 3.9 s of
prefill per turn, and a small model copies the shape of its own last reply.
"""

from dataclasses import dataclass
from pathlib import Path

from ai_tutor.common.profile import ProfileError
from ai_tutor.llm import ChatMessage

TEMPLATES = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class TemplateSet:
    name: str
    system: str  # {grade}, {subject}
    context: str  # {excerpts}

    @classmethod
    def load(cls, name: str) -> "TemplateSet":
        folder = TEMPLATES / name

        def read(part: str) -> str:
            return (folder / f"{part}.txt").read_text(encoding="utf-8").rstrip("\n")

        try:
            return cls(name, read("system"), read("context"))
        except OSError as error:
            raise ProfileError(f"prompts.template_set: no template set named {name!r}") from error


def build_messages(
    templates: TemplateSet,
    *,
    grade: int,
    subject: str,
    question: str,
    excerpts: str,
) -> list[ChatMessage]:
    system = templates.system.format(grade=grade, subject=subject_name(subject))
    if excerpts:
        system = f"{system}\n\n{templates.context.format(excerpts=excerpts)}"
    return [ChatMessage("system", system), ChatMessage("user", question)]


def subject_name(subject: str) -> str:
    """The catalog's subject id as the prompt says it: "social-science" is "Social Science"."""
    return subject.replace("-", " ").title()
