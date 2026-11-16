from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Self
from urllib.request import Request

import pytest

from ai_tutor.speech.providers.piper import PiperConfig
from ai_tutor.tools.fetch_tts_model import provision

REPO = "https://huggingface.co/navgurukul-ai-labs/text-to-speech-en-IN-piper"
REVISION = "d03619e7f66f245ba8d115782d0d0089dd7a030c"
MODEL_FILENAME = "en_IN-dataset=spicor-english-base=ljspeech-epochs=1089.onnx"
CONFIG_FILENAME = f"{MODEL_FILENAME}.json"
LOCAL_ASSET_KEY_BY_PINNED_FILENAME = {
    MODEL_FILENAME: "model.onnx",
    CONFIG_FILENAME: "model.onnx.json",
}
PINNED_FILENAME_BY_LOCAL_ASSET_KEY = {
    asset_key: filename for filename, asset_key in LOCAL_ASSET_KEY_BY_PINNED_FILENAME.items()
}


class Response(io.BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _pin(tmp_path: Path, assets: dict[str, bytes]) -> Path:
    files = {}
    for name, content in assets.items():
        try:
            pinned_filename = PINNED_FILENAME_BY_LOCAL_ASSET_KEY[name]
        except KeyError:
            pytest.fail(f"Unexpected local TTS asset key: {name!r}")
        files[name] = {
            "path": pinned_filename,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    path = tmp_path / "tts-model.json"
    path.write_text(
        json.dumps(
            {"upstream": REPO, "revision": REVISION, "files": files},
        ),
        encoding="utf-8",
    )
    return path


def _asset_key_for_request(request: Request) -> str:
    filename = request.full_url.rsplit("/", 1)[-1]
    try:
        return LOCAL_ASSET_KEY_BY_PINNED_FILENAME[filename]
    except KeyError:
        pytest.fail(f"Unexpected pinned Hugging Face filename: {filename!r}")


def _asset_for_request(request: Request, assets: dict[str, bytes]) -> bytes:
    filename = request.full_url.rsplit("/", 1)[-1]
    asset_key = _asset_key_for_request(request)
    try:
        return assets[asset_key]
    except KeyError:
        pytest.fail(f"No local test asset for pinned filename: {filename!r}")


def _config(tmp_path: Path) -> PiperConfig:
    return PiperConfig(
        model_path=tmp_path / "models" / "model.onnx",
        config_path=tmp_path / "models" / "model.onnx.json",
    )


def test_download_mock_rejects_unmapped_pinned_filename() -> None:
    request = Request(f"{REPO}/resolve/{REVISION}/unexpected-model.bin")

    with pytest.raises(pytest.fail.Exception, match="Unexpected pinned Hugging Face filename"):
        _asset_for_request(request, {})


def test_downloads_exact_pinned_assets_to_configured_paths(tmp_path: Path) -> None:
    assets = {"model.onnx": b"onnx test bytes", "model.onnx.json": b'{"audio":{}}'}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    requests: list[Request] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        assert timeout == 120
        requests.append(request)
        return Response(_asset_for_request(request, assets))

    model_path, config_path = provision(config, pin_path=pin, open_url=open_url)

    assert (model_path, config_path) == (config.model_path, config.config_path)
    assert model_path.read_bytes() == assets["model.onnx"]
    assert config_path.read_bytes() == assets["model.onnx.json"]
    assert [request.full_url for request in requests] == [
        f"{REPO}/resolve/{REVISION}/{MODEL_FILENAME}",
        f"{REPO}/resolve/{REVISION}/{CONFIG_FILENAME}",
    ]


def test_skips_download_when_both_existing_assets_are_valid(tmp_path: Path) -> None:
    assets = {"model.onnx": b"verified model", "model.onnx.json": b"verified config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    config.model_path.parent.mkdir(parents=True)
    config.model_path.write_bytes(assets["model.onnx"])
    config.config_path.write_bytes(assets["model.onnx.json"])

    def no_download(*_: object, **__: object) -> Response:
        pytest.fail("valid existing assets should not be downloaded")

    provision(config, pin_path=pin, open_url=no_download)


def test_downloads_only_the_missing_asset(tmp_path: Path) -> None:
    assets = {"model.onnx": b"already downloaded", "model.onnx.json": b"still needed"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    config.model_path.parent.mkdir(parents=True)
    config.model_path.write_bytes(assets["model.onnx"])
    requested: list[str] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        requested.append(request.full_url)
        return Response(_asset_for_request(request, assets))

    provision(config, pin_path=pin, open_url=open_url)

    assert requested == [f"{REPO}/resolve/{REVISION}/{CONFIG_FILENAME}"]
    assert config.model_path.read_bytes() == assets["model.onnx"]
    assert config.config_path.read_bytes() == assets["model.onnx.json"]


def test_reports_invalid_existing_asset_without_overwriting_it(tmp_path: Path) -> None:
    assets = {"model.onnx": b"good model", "model.onnx.json": b"good config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    config.model_path.parent.mkdir(parents=True)
    config.model_path.write_bytes(b"old or incomplete model")

    with pytest.raises(ValueError, match="Move it aside and rerun setup"):
        provision(config, pin_path=pin, open_url=lambda *_args, **_kwargs: pytest.fail())

    assert config.model_path.read_bytes() == b"old or incomplete model"
    assert not config.config_path.exists()


def test_failed_or_corrupt_download_leaves_no_partial_destination(tmp_path: Path) -> None:
    assets = {"model.onnx": b"correct model", "model.onnx.json": b"correct config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)

    def corrupt_download(request: Request, *, timeout: int) -> Response:
        asset_key = _asset_key_for_request(request)
        if asset_key == "model.onnx":
            return Response(b"partial/corrupt")
        return Response(_asset_for_request(request, assets))

    with pytest.raises(ValueError, match="failed integrity verification"):
        provision(config, pin_path=pin, open_url=corrupt_download)

    assert not config.model_path.exists()
    assert not list(config.model_path.parent.glob("*.part"))


def test_retry_after_interrupted_download_succeeds_cleanly(tmp_path: Path) -> None:
    assets = {"model.onnx": b"retry model", "model.onnx.json": b"retry config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)

    class InterruptedResponse(Response):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell() > 0:
                raise OSError("connection interrupted")
            return super().read(3)

    def interrupted(request: Request, *, timeout: int) -> Response:
        return InterruptedResponse(_asset_for_request(request, assets))

    with pytest.raises(OSError, match="connection interrupted"):
        provision(config, pin_path=pin, open_url=interrupted)
    assert not config.model_path.exists()
    assert not list(config.model_path.parent.glob("*.part"))

    def recovered(request: Request, *, timeout: int) -> Response:
        return Response(_asset_for_request(request, assets))

    provision(config, pin_path=pin, open_url=recovered)
    assert config.model_path.read_bytes() == assets["model.onnx"]
    assert config.config_path.read_bytes() == assets["model.onnx.json"]


def test_provision_uses_exact_upstream_paths_and_revision_from_pin(tmp_path: Path) -> None:
    assets = {"model.onnx": b"onnx", "model.onnx.json": b"json"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    requested: list[str] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        requested.append(request.full_url)
        return Response(_asset_for_request(request, assets))

    provision(config, pin_path=pin, open_url=open_url)

    assert requested == [
        f"{REPO}/resolve/{REVISION}/{MODEL_FILENAME}",
        f"{REPO}/resolve/{REVISION}/{CONFIG_FILENAME}",
    ]


def test_checked_in_pin_matches_the_verified_hugging_face_assets() -> None:
    pin_path = Path(__file__).resolve().parents[5] / "packaging" / "pins" / "tts-model.json"
    pin = json.loads(pin_path.read_text(encoding="utf-8"))

    assert pin["upstream"] == REPO
    assert pin["revision"] == REVISION
    assert pin["files"]["model.onnx"] == {
        "path": MODEL_FILENAME,
        "size": 63_516_050,
        "sha256": "e19debae94b70ecc9d22603820373c4dc9bfceb4de8675e1138d2072fca11494",
    }
    assert pin["files"]["model.onnx.json"] == {
        "path": CONFIG_FILENAME,
        "size": 4_858,
        "sha256": "108c16883ad72e74f8c1894dd75b045fc955d4c3b338e4a501737cf6c85ce99e",
    }
