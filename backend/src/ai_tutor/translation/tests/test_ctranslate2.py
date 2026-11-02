"""The CTranslate2 provider: its settings, its health, and HPLT's real models when they are here."""

import os
from pathlib import Path

import pytest

from ai_tutor.common.errors import TranslationUnavailable
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.providers import ProviderContext
from ai_tutor.translation.providers.ctranslate2 import (
    MODEL_FILES,
    CTranslate2Translator,
    create_translator,
)
from ai_tutor.tutor.hindi import Glossary

CONTEXT = ProviderContext("translation")
MODELS = Path(os.environ.get("AITUTOR_MODELS_DIR") or Path(__file__).parents[4] / "models")
REAL = MODELS / "translation"


def provisioned(folder: Path, *directions: str) -> Path:
    for direction in directions:
        (folder / direction).mkdir(parents=True)
        for name in MODEL_FILES:
            (folder / direction / name).write_bytes(b"x")
    return folder


def test_the_models_are_looked_for_in_the_models_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AITUTOR_MODELS_DIR", str(tmp_path))
    provisioned(tmp_path / "translation", "hi-en", "en-hi")

    translator = create_translator({"provider": "ctranslate2"}, CONTEXT)

    assert translator.health().status == "ready"


def test_a_missing_direction_is_unavailable_and_says_what_to_do(tmp_path: Path) -> None:
    translator = CTranslate2Translator(provisioned(tmp_path, "hi-en"))

    health = translator.health()

    assert health.status == "unavailable"
    assert health.hint and "internet" in health.hint


def test_a_missing_file_is_unavailable(tmp_path: Path) -> None:
    folder = provisioned(tmp_path, "hi-en", "en-hi")
    (folder / "en-hi" / "model.bin").unlink()

    assert CTranslate2Translator(folder).health().status == "unavailable"


def test_a_typo_in_the_settings_is_an_error() -> None:
    with pytest.raises(ProfileError, match="translation.beam: unknown"):
        create_translator({"provider": "ctranslate2", "beam": 2}, CONTEXT)


async def test_a_broken_model_is_a_plain_error_not_a_crash(tmp_path: Path) -> None:
    translator = CTranslate2Translator(provisioned(tmp_path, "hi-en", "en-hi"))

    with pytest.raises(TranslationUnavailable):
        await translator.to_english("अपवर्तन क्या है?")


needs_models = pytest.mark.skipif(
    CTranslate2Translator(REAL).health().status != "ready",
    reason="run `uv run python -m ai_tutor.tools.fetch_translation_models` first",
)


@needs_models
@pytest.mark.model
@pytest.mark.parametrize(
    ("hindi", "expected"),
    [
        ("अपवर्तन क्या होता है?", "refraction"),
        ("पौधों में प्रकाश संश्लेषण कैसे होता है?", "photosynthesis"),
        ("ओम का नियम क्या है?", "ohm"),
        ("फ्रांसीसी क्रांति के क्या कारण थे?", "french revolution"),
        ("अम्ल और क्षार की अभिक्रिया से क्या होता है?", "acid"),
        ("माइटोकॉन्ड्रिया का क्या कार्य है?", "mitochondria"),
        ("गुरुत्वाकर्षण बल क्या होता है?", "gravitational"),
        ("Photosynthesis क्या होता है?", "photosynthesis"),
        ("रिफ्रैक्शन क्या होता है?", "refraction"),
        ("करंट और वोल्टेज में क्या फर्क है?", "voltage"),
    ],
)
async def test_real_hindi_questions_become_english_a_search_can_use(
    hindi: str, expected: str
) -> None:
    translator = CTranslate2Translator(REAL)

    assert expected in (await translator.to_english(hindi)).lower()
    await translator.aclose()


@needs_models
@pytest.mark.model
@pytest.mark.parametrize(
    ("english", "expected", "not_expected"),
    [
        ("Current is the flow of electrons through a conductor.", "विद्युत धारा", "वर्तमान"),
        ("An acid turns blue litmus red and a base turns red litmus blue.", "क्षारक", "आधार"),
        ("When an acid reacts with a base, salt and water are formed.", "लवण", "एसिड"),
        ("Mitochondria are the powerhouse of the cell.", "कोशिका", "सेल"),
        ("When light goes from air into glass it bends towards the normal.", "अभिलंब", "सामान्य"),
        ("The current situation in the country is difficult.", "वर्तमान", "धारा"),
    ],
)
async def test_real_english_becomes_school_hindi(
    english: str, expected: str, not_expected: str
) -> None:
    translator = CTranslate2Translator(REAL)

    hindi = Glossary.load().correct(english, await translator.to_hindi(english), english)

    assert expected in hindi
    assert not_expected not in hindi
    await translator.aclose()
