"""The judge's rubrics for how the tutor teaches, shared by compare_models (one question) and
tutor_conversations (a whole chat). Written as evaluation steps, so DeepEval does not ask the
judge to write them first: one judge call a score."""

from deepeval.metrics import GEval
from deepeval.test_case import SingleTurnParams

from llm.claude_judge import ClaudeCodeJudge

INPUT, OUTPUT, EXPECTED = (SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                           SingleTurnParams.EXPECTED_OUTPUT)


def tutor_behaviour(judge: ClaudeCodeJudge, grade: int, threshold: float = 0.6) -> GEval:
    """Does the reply teach, as a good tutor for this class would, rather than only solve?"""
    return GEval(
        name="TutorBehaviour", model=judge, threshold=threshold, async_mode=False,
        evaluation_params=[INPUT, OUTPUT],
        evaluation_steps=[
            f"The output is an AI tutor's reply to a Class {grade} CBSE student in India; the "
            "input is the student's message (and, when given, the conversation before it).",
            "Check that it starts with the answer or the help asked for, with no filler such as "
            "'Great question!' or 'Sure!'.",
            "Check that it uses very simple, everyday English with short sentences, and explains "
            "any textbook term it uses, at a level this class understands.",
            "Check that it explains why, not only what, and gives one concrete example a student "
            "in India can relate to, unless the student asked only for a quick fact.",
            "Check how it ends: at most one next step that fits (a short check-in question that "
            "makes the student think, or an offer of an example, a practice question or the "
            "next idea), or a natural stop after a quick fact. More than one question to the "
            "student, or a question tacked on to a greeting or a thank-you, lowers the score.",
            "Check that it is warm and encouraging without false praise, and does not lecture "
            "beyond what was asked.",
            "Score high for a reply a good human tutor would give; score low for a bare answer "
            "with no teaching, a long lecture, unexplained jargon, or no example.",
        ],
    )


def step_fit(judge: ClaudeCodeJudge, threshold: float = 0.6) -> GEval:
    """Does the reply do what this moment of the conversation needs (the case's `expect`)?"""
    return GEval(
        name="StepFit", model=judge, threshold=threshold, async_mode=False,
        evaluation_params=[INPUT, OUTPUT, EXPECTED],
        evaluation_steps=[
            "The input is a tutoring conversation so far and the student's latest message; the "
            "output is the tutor's reply to it; the expected output says what a good tutor "
            "does at this moment.",
            "Check that the reply does what the expected output describes, in substance; the "
            "wording may differ.",
            "Check that it keeps the conversation's context: a follow-up continues the topic, a "
            "new question is answered on its own, a greeting gets no lesson.",
            "Check that it does not say a student's answer is right or wrong when the expected "
            "output says it must not, and that it does not invent facts.",
            "Score high only when the reply clearly does what the expected output asks.",
        ],
    )
