from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_tutor.speech.providers.sherpa.config import CanarySttConfig
from ai_tutor.tools.fetch_stt_model import _pin_path

PINS = Path(__file__).resolve().parents[5] / "packaging" / "pins"


def _write_pin(pins: Path, name: str, model_id: str, layout: str) -> Path:
    path = pins / name
    path.write_text(json.dumps({"model_id": model_id, "layout": layout}), encoding="utf-8")
    return path


def test_without_a_model_the_canary_pin_is_fetched(tmp_path: Path) -> None:
    assert _pin_path(tmp_path, None) == tmp_path / "stt-canary-model.json"


def test_a_model_is_found_by_its_id_among_the_stt_pins(tmp_path: Path) -> None:
    canary = _write_pin(tmp_path, "stt-canary-model.json", "canary", "backend/models/stt/canary/")

    assert _pin_path(tmp_path, "canary") == canary


def test_an_unknown_model_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="'nope'"):
        _pin_path(tmp_path, "nope")


def test_canary_pin_holds_the_files_and_revision_its_provider_checks() -> None:
    config = CanarySttConfig(model_dir=Path("m"))
    pin = json.loads(_pin_path(PINS, config.model_id).read_text(encoding="utf-8"))
    names = {path.name for path in (config.encoder, config.decoder, config.tokens, config.vad_model)}

    assert pin["model_id"] == config.model_id
    assert pin["revision"] == config.model_revision
    assert set(pin["files"]) == names
