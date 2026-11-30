"""The prompt's layout, which the POC measured and which every template set must keep."""

import pytest

from ai_tutor.tutor.prompts import TEMPLATES, TemplateSet, build_messages

EXCERPTS = "[1] Science, Class 9 - First Law of Motion - p. 116\nAn object remains at rest."
PREAMBLE = "Retrieved textbook excerpts:"
POC = TemplateSet.load("poc-v1")


def messages(
    question: str = "What is inertia?", excerpts: str = EXCERPTS, history: str = ""
) -> list[tuple[str, str]]:
    built = build_messages(
        POC, grade=9, subject="science", question=question, excerpts=excerpts, history=history
    )
    return [(message.role, message.content) for message in built]


def test_the_persona_names_the_class_subject_and_language() -> None:
    [(_, system), _] = messages()

    assert system.startswith(
        "You are a friendly, patient, conversational teacher for a Class 9 student. "
        "Subject: Science. Use simple English"
    )


def test_the_system_message_is_persona_then_preamble_then_excerpts() -> None:
    [(_, system), _] = messages()

    assert system.index("FIRST, understand the student's latest message") < system.index(PREAMBLE)
    assert system.index(PREAMBLE) < system.index(EXCERPTS)


def test_without_excerpts_the_context_still_includes_history_and_the_latest_message() -> None:
    history = "Student: What is inertia?\nAssistant: It resists changes in motion."
    [(_, system), _] = messages(question="Why?", excerpts="", history=history)

    assert "<textbook_excerpts>\n\n</textbook_excerpts>" in system
    assert f"<conversation_history>\n{history}\n</conversation_history>" in system
    assert "Latest student message: Why?" in system


def test_without_history_the_history_block_is_empty() -> None:
    [(_, system), _] = messages(excerpts="")

    assert "<conversation_history>\n\n</conversation_history>" in system
    assert "Latest student message: What is inertia?" in system


def test_excerpts_never_sit_beside_the_question() -> None:
    """Next to the question they drowned out follow-ups: 5 of 12 answered from the
    conversation there, against 11 of 12 in the system message (POC)."""
    [_, (role, user)] = messages()

    assert (role, user) == ("user", "What is inertia?")


def test_there_is_never_an_assistant_turn() -> None:
    roles = [
        role for role, _ in messages(question="Why?", history="Student: Hi\nAssistant: Hello")
    ]

    assert roles == ["system", "user"]


def test_the_persona_is_the_same_for_every_question() -> None:
    """A fixed prefix is what lets the engine skip re-reading it."""
    [(_, first), _] = messages(question="What is inertia?", excerpts="")
    [(_, second), _] = messages(question="What does the ozone layer do?", excerpts="")

    assert first.split(PREAMBLE)[0] == second.split(PREAMBLE)[0]


def test_the_prompt_guides_requested_math_to_latex_without_forcing_formulas() -> None:
    [(_, system), _] = messages(question="Show the average-speed formula.")

    assert "Use \\( ... \\) for short expressions embedded in prose." in system
    assert r"Write every mathematical fraction, including values repeated from the question, as \frac{a}{b}" in system
    assert "formatting is required" in system
    assert "put the main equation on its own line inside \\[ ... \\]" in system
    assert "put requested numerical substitutions/calculations in their own" in system
    assert "never use bare a/b" in system
    assert "Do not write equations as bold or plain Markdown text" in system
    assert r"\text{Average Speed} = \frac{\text{Total Distance}}{\text{Total Time}}" in system
    assert "Use LaTeX subscripts and superscripts" in system
    assert "show calculations step by step when requested" in system
    assert "do not force formulas into answers that do not need them." in system
    assert (
        "distinguish taking a fraction of the whole from taking a fraction of a current portion"
        in system
    )


def test_history_and_question_are_inserted_literally() -> None:
    history = "Student: What is {mass}?\nAssistant: Use {excerpts}."
    [(_, system), (_, user)] = messages(question="Explain {history}", history=history)

    assert f"<conversation_history>\n{history}\n</conversation_history>" in system
    assert "Latest student message: Explain {history}" in system
    assert user == "Explain {history}"


@pytest.mark.parametrize("name", sorted(path.name for path in TEMPLATES.iterdir() if path.is_dir()))
def test_every_template_set_builds_the_messages(name: str) -> None:
    templates = TemplateSet.load(name)
    built = build_messages(
        templates, grade=9, subject="science", question="Why?", excerpts=EXCERPTS
    )
    assert [message.role for message in built] == ["system", "user"]
    assert EXCERPTS in built[0].content


DEEPSEEK = TemplateSet.load("deepseek-v1")


def deepseek_system(grade: int = 9, subject: str | None = "science") -> str:
    built = build_messages(
        DEEPSEEK, grade=grade, subject=subject, question="Why?", excerpts=EXCERPTS
    )
    return built[0].content


def test_deepseek_names_the_class_and_subject_last_before_the_excerpts() -> None:
    system = deepseek_system()

    instructions = system.split(PREAMBLE)[0].rstrip()
    assert instructions.endswith("The student is in Class 9. Subject: Science.")


def test_deepseek_starts_the_same_for_every_class_and_subject() -> None:
    """The class and subject come last, so DeepSeek's prompt cache reuses the long fixed part
    for every student, and the cached tokens are billed at its lower rate."""
    first = deepseek_system(grade=9, subject="science")
    second = deepseek_system(grade=12, subject="mathematics")

    fixed = first.split("The student is in Class")[0]
    assert len(fixed) > 3000
    assert second.startswith(fixed)


def test_deepseek_without_a_subject_drops_only_the_subject_sentence() -> None:
    system = deepseek_system(subject=None)

    assert "Subject:" not in system
    assert "The student is in Class 9.\n" in system
    assert "Behave like a good human teacher" in system
