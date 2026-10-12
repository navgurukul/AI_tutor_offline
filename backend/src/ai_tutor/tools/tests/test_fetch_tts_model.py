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

REPO = "https://huggingface.co/navgurukul-ai/Indian_accent_60"
REVISION = "757ef5fff0f95d39d9d3d89efd271f31b9c73d3c"


class Response(io.BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _pin(tmp_path: Path, assets: dict[str, bytes]) -> Path:
    files = {}
    for name, content in assets.items():
        files[name] = {
            "path": name,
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


def _config(tmp_path: Path) -> PiperConfig:
    return PiperConfig(
        model_path=tmp_path / "models" / "model.onnx",
        config_path=tmp_path / "models" / "model.json",
    )


def test_downloads_exact_pinned_assets_to_configured_paths(tmp_path: Path) -> None:
    assets = {"model.onnx": b"onnx test bytes", "model.json": b'{"audio":{}}'}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    requests: list[Request] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        assert timeout == 120
        requests.append(request)
        filename = request.full_url.rsplit("/", 1)[-1]
        return Response(assets[filename])

    model_path, config_path = provision(config, pin_path=pin, open_url=open_url)

    assert (model_path, config_path) == (config.model_path, config.config_path)
    assert model_path.read_bytes() == assets["model.onnx"]
    assert config_path.read_bytes() == assets["model.json"]
    assert [request.full_url for request in requests] == [
        f"{REPO}/resolve/{REVISION}/model.onnx",
        f"{REPO}/resolve/{REVISION}/model.json",
    ]


def test_skips_download_when_both_existing_assets_are_valid(tmp_path: Path) -> None:
    assets = {"model.onnx": b"verified model", "model.json": b"verified config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    config.model_path.parent.mkdir(parents=True)
    config.model_path.write_bytes(assets["model.onnx"])
    config.config_path.write_bytes(assets["model.json"])

    def no_download(*_: object, **__: object) -> Response:
        pytest.fail("valid existing assets should not be downloaded")

    provision(config, pin_path=pin, open_url=no_download)


def test_downloads_only_the_missing_asset(tmp_path: Path) -> None:
    assets = {"model.onnx": b"already downloaded", "model.json": b"still needed"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    config.model_path.parent.mkdir(parents=True)
    config.model_path.write_bytes(assets["model.onnx"])
    requested: list[str] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        requested.append(request.full_url)
        return Response(assets[request.full_url.rsplit("/", 1)[-1]])

    provision(config, pin_path=pin, open_url=open_url)

    assert requested == [f"{REPO}/resolve/{REVISION}/model.json"]
    assert config.model_path.read_bytes() == assets["model.onnx"]
    assert config.config_path.read_bytes() == assets["model.json"]


def test_reports_invalid_existing_asset_without_overwriting_it(tmp_path: Path) -> None:
    assets = {"model.onnx": b"good model", "model.json": b"good config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    config.model_path.parent.mkdir(parents=True)
    config.model_path.write_bytes(b"old or incomplete model")

    with pytest.raises(ValueError, match="Move it aside and rerun setup"):
        provision(config, pin_path=pin, open_url=lambda *_args, **_kwargs: pytest.fail())

    assert config.model_path.read_bytes() == b"old or incomplete model"
    assert not config.config_path.exists()


def test_failed_or_corrupt_download_leaves_no_partial_destination(tmp_path: Path) -> None:
    assets = {"model.onnx": b"correct model", "model.json": b"correct config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)

    def corrupt_download(request: Request, *, timeout: int) -> Response:
        filename = request.full_url.rsplit("/", 1)[-1]
        if filename == "model.onnx":
            return Response(b"partial/corrupt")
        return Response(assets[filename])

    with pytest.raises(ValueError, match="failed integrity verification"):
        provision(config, pin_path=pin, open_url=corrupt_download)

    assert not config.model_path.exists()
    assert not list(config.model_path.parent.glob("*.part"))


def test_retry_after_interrupted_download_succeeds_cleanly(tmp_path: Path) -> None:
    assets = {"model.onnx": b"retry model", "model.json": b"retry config"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)

    class InterruptedResponse(Response):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell() > 0:
                raise OSError("connection interrupted")
            return super().read(3)

    def interrupted(request: Request, *, timeout: int) -> Response:
        return InterruptedResponse(assets[request.full_url.rsplit("/", 1)[-1]])

    with pytest.raises(OSError, match="connection interrupted"):
        provision(config, pin_path=pin, open_url=interrupted)
    assert not config.model_path.exists()
    assert not list(config.model_path.parent.glob("*.part"))

    def recovered(request: Request, *, timeout: int) -> Response:
        return Response(assets[request.full_url.rsplit("/", 1)[-1]])

    provision(config, pin_path=pin, open_url=recovered)
    assert config.model_path.read_bytes() == assets["model.onnx"]
    assert config.config_path.read_bytes() == assets["model.json"]


def test_provision_uses_exact_upstream_paths_and_revision_from_pin(tmp_path: Path) -> None:
    assets = {"model.onnx": b"onnx", "model.json": b"json"}
    pin = _pin(tmp_path, assets)
    config = _config(tmp_path)
    requested: list[str] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        requested.append(request.full_url)
        return Response(assets[request.full_url.rsplit("/", 1)[-1]])

    provision(config, pin_path=pin, open_url=open_url)

    assert requested == [
        f"{REPO}/resolve/{REVISION}/model.onnx",
        f"{REPO}/resolve/{REVISION}/model.json",
    ]


def test_checked_in_pin_matches_the_verified_hugging_face_assets() -> None:
    pin_path = Path(__file__).resolve().parents[5] / "packaging" / "pins" / "tts-model.json"
    pin = json.loads(pin_path.read_text(encoding="utf-8"))

    assert pin["upstream"] == REPO
    assert pin["revision"] == REVISION
    assert pin["files"]["model.onnx"] == {
        "path": "model.onnx",
        "size": 63_516_050,
        "sha256": "5fa27435a7759c77a9b10c1ef7ce6a0bb14e3f10c1c1b2d2ee9c008a673a6ca7",
    }
    assert pin["files"]["model.json"] == {
        "path": "model.json",
        "size": 7_091,
        "sha256": "fc1c99f3a7f2aa00e1986de5ab3203787007aa6e63bef406674d605448f9e1a6",
    }
