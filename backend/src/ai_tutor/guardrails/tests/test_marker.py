"""The support marker: stripped wherever it comes, however the stream cuts it."""

import pytest

from ai_tutor.guardrails import SUPPORT_MARKER, SupportMarker

ANSWER = "I'm really sorry you're going through this. Please talk to an adult you trust."


def stream(text: str, size: int) -> tuple[list[str], SupportMarker]:
    """What each piece released, the flush last, cutting `text` every `size` characters."""
    marker = SupportMarker()
    pieces = [marker.feed(text[i : i + size]) for i in range(0, len(text), size)]
    return [*pieces, marker.flush()], marker


@pytest.mark.parametrize("size", [1, 2, 3, 5, 13, 1000])
@pytest.mark.parametrize(
    "text",
    [
        f"{SUPPORT_MARKER}\n{ANSWER}",  # as the prompts ask: its own first line
        f"{SUPPORT_MARKER}\r\n{ANSWER}",
        f"{SUPPORT_MARKER} {ANSWER}",
        f"<<SUPPORT>>\n{ANSWER}",  # how a model may get it slightly wrong
        f"<<< support >>>\n{ANSWER}",
        f"**{SUPPORT_MARKER}**\n{ANSWER}",
        f"`{SUPPORT_MARKER}`\n{ANSWER}",
        f"<<<SUPPORT\n{ANSWER}",
    ],
)
def test_the_marker_is_found_and_never_shown(text: str, size: int) -> None:
    pieces, marker = stream(text, size)

    assert "".join(pieces) == ANSWER
    assert marker.found


@pytest.mark.parametrize("size", [1, 4, 1000])
def test_a_marker_anywhere_else_is_stripped_too(size: int) -> None:
    middle, _ = stream(f"I'm sorry. {SUPPORT_MARKER} Please talk to someone.", size)
    end, marker = stream(f"Please talk to someone.\n{SUPPORT_MARKER}", size)

    assert "".join(middle) == "I'm sorry. Please talk to someone."
    assert "".join(end) == "Please talk to someone.\n"
    assert marker.found


@pytest.mark.parametrize("size", [1, 3, 1000])
@pytest.mark.parametrize(
    "text",
    [
        "Inertia is the tendency of an object to keep doing what it is already doing.",
        "If a < b, then b > a. So 3 < 5.",
        "Use <br> for a line break, or << in C++ to print. Support the beam at both ends.",
        "The army needed support << from the allies.",
        "**Force** is a push or a pull, written `F`, as in snake_case_names**",
    ],
)
def test_an_answer_without_the_marker_passes_unchanged(text: str, size: int) -> None:
    pieces, marker = stream(text, size)

    assert "".join(pieces) == text
    assert not marker.found


def test_only_what_could_still_be_the_marker_is_held_back() -> None:
    marker = SupportMarker()

    assert marker.feed("So 3 < 5 and ") == "So 3 < 5 and "  # "< 5" can't become the marker
    assert marker.feed("then <<") == "then "
    assert marker.feed("<SUPP") == ""
    assert marker.feed("ORT>>>") == ""  # more ">" or its line break may still come
    assert marker.feed("\nPlease") == "Please"
    assert marker.found
