from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from ai_tutor.speech.providers.sherpa.config import CanarySttConfig, IndicConformerSttConfig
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


def test_indic_conformer_pin_holds_the_files_and_revision_its_provider_checks() -> None:
    config = IndicConformerSttConfig(model_dir=Path("m"))
    pin = json.loads(_pin_path(PINS, config.model_id).read_text(encoding="utf-8"))
    names = {path.name for path in config.assets}

    assert pin["model_id"] == config.model_id
    assert pin["revision"] == config.model_revision
    # The MIT licence travels with the model, which is what it asks for.
    assert set(pin["files"]) == names | {"LICENSE"}
    assert pin["layout"] == f"backend/models/stt/{config.model_id}/"


def test_the_payload_lists_the_hindi_model_with_the_manifest_its_provider_checks() -> None:
    path = PINS.parents[1] / "backend" / "tools" / "payload" / "build_payload.py"
    spec = importlib.util.spec_from_file_location("build_payload", path)
    assert spec and spec.loader
    payload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(payload)
    config = IndicConformerSttConfig(model_dir=Path("m"))
    folder = f"stt/{config.model_id}"

    group = payload.hindi_stt_group()

    assert group["id"] == "stt_hindi"
    dests = {file["dest"]: file["url"] for file in group["files"]}
    assert set(dests) >= {f"{folder}/{path.name}" for path in config.assets}
    assert f"/resolve/{config.model_revision}/model.int8.onnx" in dests[f"{folder}/model.int8.onnx"]
    [manifest] = group["writes"]
    assert manifest["dest"] == f"{folder}/{config.manifest_name}"
    listed = json.loads(manifest["text"])
    assert listed["model_id"] == config.model_id
    assert listed["revision"] == config.model_revision
    assert payload.stt_group()["id"] == "stt"
