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
        "You are a friendly, patient AI teacher for a Class 9 CBSE student. "
        "Subject: Science. Clear the student's doubt"
    )


def test_the_system_message_is_persona_then_preamble_then_excerpts() -> None:
    [(_, system), _] = messages()

    assert system.index("FIRST, understand") < system.index(PREAMBLE)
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
    assert "10. SAFETY AND RELIABILITY" in system


def test_what_the_student_told_the_tutor_reaches_both_models_after_the_excerpts() -> None:
    from ai_tutor.tutor.prompts import student_context

    told = student_context(("cricket", "cooking"), "steps", "en-IN")
    online = TemplateSet.load("deepseek-v1")

    for templates in (online, POC):
        [(_, system), _] = [
            (m.role, m.content)
            for m in build_messages(
                templates, grade=9, subject="science", question="Q", excerpts=EXCERPTS,
                student=told,
            )
        ]
        assert "Interests: cricket, cooking." in system
        assert "Teaching style: Step by step" in system
        assert "Preferred language: English" in system
        # After the excerpts, so the start the engine is primed with is the same for everyone.
        assert system.index(EXCERPTS) < system.index("<student>") < system.index("Latest")


def test_a_student_who_told_nothing_adds_nothing() -> None:
    from ai_tutor.tutor.prompts import student_context

    told = student_context((), None, "en-IN")

    assert (told.student, told.teaching_style, told.language) == ("", "not chosen", "English")


def test_every_template_set_names_only_fields_a_turn_fills() -> None:
    from ai_tutor.common.profile import ProfileError

    for folder in TEMPLATES.iterdir():
        if folder.is_dir():
            TemplateSet.load(folder.name)  # raises on a field nothing fills

    broken = TemplateSet("broken", "Class {grade}.", "{excerpts} {learning_objective}")
    with pytest.raises(ProfileError, match="learning_objective"):
        broken.check()


def test_both_prompts_tell_the_model_never_to_mark_a_practice_answer() -> None:
    for name in ("deepseek-v1", "poc-v1"):
        system = TemplateSet.load(name).system

        assert "do not say whether" in system.lower()
    # Online the tutor teaches and asks; offline it answers the doubt and stops.
    assert 'starting with "Practice question:"' in TemplateSet.load("deepseek-v1").system
    assert "Do not ask the student a practice question" in TemplateSet.load("poc-v1").system
