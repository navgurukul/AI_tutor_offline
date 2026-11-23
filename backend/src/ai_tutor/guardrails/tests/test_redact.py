import pytest

from ai_tutor.guardrails import Redactor, stated_names


def test_the_profile_name_and_a_mobile_number_are_replaced() -> None:
    redacted = Redactor(["Riya Sharma"])(
        "I'm Riya Sharma, my number is 98765 43210, explain photosynthesis"
    )

    assert redacted.text == "I'm [name], my number is [phone], explain photosynthesis"
    assert redacted.kinds == {"name", "phone"}


def test_the_first_name_alone_is_replaced_too() -> None:
    assert Redactor(["Riya Sharma"])("riya here").text == "[name] here"


@pytest.mark.parametrize(
    ("text", "expected", "kind"),
    [
        ("call me on +91 98765-43210", "call me on [phone]", "phone"),
        ("call 09876543210", "call [phone]", "phone"),
        ("mail me at riya.s@example.com", "mail me at [email]", "email"),
        ("see https://example.com/x", "see [link]", "link"),
        ("my insta is @riya_2010", "my insta is [handle]", "link"),
        ("my aadhaar is 2345 6789 0123", "my aadhaar is [id number]", "id"),
        ("village Pimpri, pin 411018", "village Pimpri, pin [pin code]", "address"),
    ],
)
def test_personal_details_are_replaced(text: str, expected: str, kind: str) -> None:
    redacted = Redactor()(text)

    assert redacted.text == expected
    assert kind in redacted.kinds


@pytest.mark.parametrize(
    "text",
    [
        "What is 2 + 2?",
        "The speed of light is 300000000 m/s",
        "India became independent in 1947",
        "Find the area of a field 120 m by 45 m",
        "The PIN of a pressure cooker",  # "pin" without a number
    ],
)
def test_lessons_are_left_alone(text: str) -> None:
    redacted = Redactor(["Riya Sharma"])(text)

    assert (redacted.text, redacted.kinds) == (text, frozenset())


def test_the_computer_name_is_replaced_but_not_its_machine_words() -> None:
    redact = Redactor(["Riyas-MacBook-Air"])

    assert redact("this is Riya's laptop").text == "this is [name]'s laptop"
    assert redact("Is a MacBook Air good for school?").text == "Is a MacBook Air good for school?"


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("My name is Amit and my phone number is 8122573782.", ["Amit"]),
        ("my name is amit kumar from class 10", ["amit kumar"]),
        ("Hi, my name's Riya.", ["Riya"]),
        ("call me Raju, please", ["Raju"]),
        ("Mera naam Amit Kumar hai aur main class 10 me hu", ["Amit Kumar"]),
        ("मेरा नाम अमित कुमार है।", ["अमित कुमार"]),
        ("My name is not important", []),
        ("Which name is given to H2SO4?", []),
        ("I am stressed", []),  # "I am X" says how a student feels, far more often than a name
    ],
)
def test_names_the_student_gives_are_found(text: str, names: list[str]) -> None:
    assert stated_names(text) == names


def test_a_stated_name_is_replaced_in_later_text() -> None:
    redact = Redactor(["Lucky Penguin", *stated_names("My name is Amit and I study in class 10")])

    assert redact("I'm glad you told me this, Amit.").text == "I'm glad you told me this, [name]."
    assert redact("Amitabh Bachchan").text == "Amitabh Bachchan"  # whole words only


def test_a_hindi_name_is_replaced_as_a_whole_word() -> None:
    redact = Redactor(stated_names("मेरा नाम अमित है"))

    assert redact("अमित, यह सुनो।").text == "[name], यह सुनो।"
    assert redact("अमिता").text == "अमिता"  # a vowel sign after it makes another name
