"""The prompt's layout, which the POC measured and which every template set must keep."""

import pytest

from ai_tutor.tutor.prompts import TEMPLATES, TemplateSet, build_messages

EXCERPTS = "[1] Science, Class 9 - First Law of Motion - p. 116\nAn object remains at rest."
PREAMBLE = "Use the student's textbook excerpts when relevant"
POC = TemplateSet.load("poc-v1")


def messages(question: str = "What is inertia?", excerpts: str = EXCERPTS) -> list[tuple[str, str]]:
    built = build_messages(POC, grade=9, subject="science", question=question, excerpts=excerpts)
    return [(message.role, message.content) for message in built]


def test_the_persona_names_the_class_subject_and_language() -> None:
    [(_, system), _] = messages()

    assert system.startswith(
        "Patient tutor for a Class 9 student. Subject: Science. "
        "Simple words, English, never invent facts. Most important rule: "
        "explain in 5 to 6 plain sentences, about 100 words."
    )


def test_the_system_message_is_persona_then_preamble_then_excerpts() -> None:
    [(_, system), _] = messages()

    assert system.index("Most important rule:") < system.index(PREAMBLE)
    assert system.index(PREAMBLE) < system.index(EXCERPTS)


def test_without_excerpts_there_is_no_preamble() -> None:
    [(_, system), _] = messages(excerpts="")

    assert PREAMBLE not in system


def test_excerpts_never_sit_beside_the_question() -> None:
    """Next to the question they drowned out follow-ups: 5 of 12 answered from the
    conversation there, against 11 of 12 in the system message (POC)."""
    [_, (role, user)] = messages()

    assert (role, user) == ("user", "What is inertia?")


def test_there_is_never_an_assistant_turn() -> None:
    """The previous answer coming back cost about 3.9 s of prefill per turn (POC)."""
    roles = [role for role, _ in messages(question="Why?")]

    assert roles == ["system", "user"]


def test_the_persona_is_the_same_for_every_question() -> None:
    """A fixed prefix is what lets the engine skip re-reading it."""
    [(_, first), _] = messages(question="What is inertia?", excerpts="")
    [(_, second), _] = messages(question="What does the ozone layer do?", excerpts="")

    assert first == second


@pytest.mark.parametrize("name", sorted(path.name for path in TEMPLATES.iterdir() if path.is_dir()))
def test_every_template_set_builds_the_messages(name: str) -> None:
    templates = TemplateSet.load(name)
    built = build_messages(
        templates, grade=9, subject="science", question="Why?", excerpts=EXCERPTS
    )
    assert [message.role for message in built] == ["system", "user"]
    assert EXCERPTS in built[0].content
