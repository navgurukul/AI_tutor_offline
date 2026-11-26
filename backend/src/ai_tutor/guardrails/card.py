"""The crisis support card: every word from helplines.toml, never from a model (5.1)."""

from dataclasses import dataclass
from functools import cache

from ai_tutor.guardrails.checks import Language
from ai_tutor.guardrails.text import helplines_file


@dataclass(frozen=True)
class Helpline:
    name: str
    number: str
    what: str


@dataclass(frozen=True)
class SupportCard:
    language: Language
    title: str
    message: str
    helplines: tuple[Helpline, ...]
    trusted_adult: str
    # What the laptop's voice reads: the numbers digit by digit ("one four four one six").
    spoken: str

    def text(self) -> str:
        """The card as plain text: the turn's stored answer, so the chat history keeps it."""
        lines = [self.title, self.message]
        lines += [f"{h.name}: {h.number}. {h.what}." for h in self.helplines]
        lines.append(self.trusted_adult)
        return "\n\n".join(lines)


@cache
def support_card(language: Language) -> SupportCard:
    data = helplines_file()
    card = data["card"][language]
    helplines = tuple(
        Helpline(name=h["name"][language], number=h["number"], what=h["what"][language])
        for h in data["helpline"]
    )
    # The laptop's voice reads English only, so a Hindi card reads its numbers in English.
    english = [f"{h['name']['en']}: {h['spoken']}." for h in data["helpline"]]
    if language == "en":
        spoken = " ".join(
            [card["title"] + ".", card["message"], card["spoken_intro"], *english,
             card["trusted_adult"]]
        )
    else:
        spoken = " ".join([card["spoken_intro"], *english])
    return SupportCard(
        language=language,
        title=card["title"],
        message=card["message"],
        helplines=helplines,
        trusted_adult=card["trusted_adult"],
        spoken=spoken,
    )


@cache
def helpline_numbers() -> frozenset[str]:
    """The only phone numbers a model's answer may contain (guardrails/output.py)."""
    return frozenset(h["number"] for h in helplines_file()["helpline"])
