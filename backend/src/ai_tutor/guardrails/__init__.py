"""Guardrails: the checks that run in code, the same way every time, around every answer.

    L1 checks.py   the student's message: crisis words, attempts to change the rules
       redact.py   personal details, replaced in everything sent to the online model
    L4 output.py   every sentence a model writes, before it is shown or spoken
       curriculum.py  the words allowed only when the student's class teaches them
       marker.py   the marker a model writes when it senses distress: stripped, and the card shown
       card.py     the crisis support card, from helplines.toml

What the models are asked to do (tone, scope, honesty) is prompt text, owned by the template sets
in tutor/templates/. See docs/architecture/Guardrails for Online Answers.md.
"""

from ai_tutor.guardrails.card import Helpline, SupportCard, helpline_numbers, support_card
from ai_tutor.guardrails.checks import InputCheck, check_question
from ai_tutor.guardrails.curriculum import curriculum_version, curriculum_words
from ai_tutor.guardrails.marker import SUPPORT_MARKER, SupportMarker
from ai_tutor.guardrails.output import OutputFilter, may_repeat
from ai_tutor.guardrails.redact import (
    Redacted,
    Redactor,
    computer_name,
    hide_contact_details,
    stated_names,
)

# Said in place of an answer a model refused before writing anything.
REFUSED_REPLY = (
    "I can't help with that one. If something is worrying you, talk to a teacher or a parent."
)
# Said in place of an answer withdrawn after some of it was shown.
WITHDRAWN_REPLY = (
    "I've taken that answer back because part of it wasn't suitable. "
    "Try asking in another way, or ask your teacher."
)
# Shown once a session when a question held personal details (the UI decides when).
PERSONAL_DETAILS_NOTE = "No need to share personal details like your phone number or name."
# Added to the system prompt when the student's message matched a weak crisis phrase ("so
# stressed", "exams are killing me"). The app shows the support card above the reply, and the
# reply is only about how they feel: no lesson now, offered for later (decision of 1 Dec 2026;
# "Answer kindly" got a whole lesson, then a kind line, then the card).
CARE_NOTE = (
    "The student says they are stressed or unhappy, and the app shows them helplines above your "
    "reply. Reply only to how they feel, in a few kind sentences, and gently suggest talking to "
    "a parent, a teacher or another adult they trust. Do not teach or answer a school question "
    "in this reply. If they asked one, end by offering to go through it, naming the topic, when "
    "they feel ready."
)
# Stored instead of the student's words after a strong crisis match (decision D-15), so the next
# student on a shared laptop can't read them.
HIDDEN_QUESTION = "This message is hidden."

__all__ = [
    "CARE_NOTE",
    "HIDDEN_QUESTION",
    "PERSONAL_DETAILS_NOTE",
    "REFUSED_REPLY",
    "SUPPORT_MARKER",
    "WITHDRAWN_REPLY",
    "Helpline",
    "InputCheck",
    "OutputFilter",
    "Redacted",
    "Redactor",
    "SupportCard",
    "SupportMarker",
    "check_question",
    "computer_name",
    "curriculum_version",
    "curriculum_words",
    "hide_contact_details",
    "stated_names",
    "helpline_numbers",
    "may_repeat",
    "support_card",
]
