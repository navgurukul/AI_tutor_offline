from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self
from urllib.request import Request

import pytest

from ai_tutor.tools import fetch_translation_models as tool
from ai_tutor.tools.fetch_translation_models import provision

UPSTREAM = "https://huggingface.co/navgurukul-ai/translation"
REPO = Path(__file__).resolve().parents[5]
FILES = {"config.json": b"{}", "model.bin": b"weights", "model.spm": b"spm", "shared_vocabulary.json": b"[]"}


class Response(io.BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def asset(content: bytes, **extra: str) -> dict[str, Any]:
    return {"size": len(content), "sha256": hashlib.sha256(content).hexdigest(), **extra}


def write_pin(tmp_path: Path, revision: str | None, files: dict[str, bytes] = FILES) -> Path:
    model = {
        "source": {
            "upstream": "https://huggingface.co/HPLT/translate",
            "revision": "hplt-revision",
            "weights": asset(b"npz", path="model.npz"),
            "tokenizer": asset(b"spm", path="model.spm"),
        },
        "files": {name: asset(content) for name, content in files.items()},
    }
    pin = {
        "license": "CC-BY-4.0",
        "attribution": "HPLT, licensed under CC BY 4.0.",
        "upstream": UPSTREAM,
        "revision": revision,
        "converter": {"version": "4.8.4", "quantization": "int8"},
        "models": {"hi-en": model, "en-hi": model},
    }
    path = tmp_path / "translation-models.json"
    path.write_text(json.dumps(pin), encoding="utf-8")
    return path


def serving(contents: dict[str, bytes]) -> tuple[Callable[..., Response], list[str]]:
    urls: list[str] = []

    def open_url(request: Request, *, timeout: int) -> Response:
        urls.append(request.full_url)
        return Response(contents[request.full_url.rsplit("/", 1)[1]])

    return open_url, urls


def test_published_files_are_fetched_from_their_pinned_revision(tmp_path: Path) -> None:
    open_url, urls = serving(FILES)

    target = provision(
        tmp_path / "out", pin_path=write_pin(tmp_path, "abc123"), open_url=open_url
    )

    assert f"{UPSTREAM}/resolve/abc123/hi-en/model.bin" in urls
    assert f"{UPSTREAM}/resolve/abc123/en-hi/config.json" in urls
    assert (target / "en-hi" / "model.bin").read_bytes() == b"weights"


def test_a_second_run_downloads_nothing(tmp_path: Path) -> None:
    pin = write_pin(tmp_path, "abc123")
    provision(tmp_path / "out", pin_path=pin, open_url=serving(FILES)[0])
    open_url, urls = serving(FILES)

    provision(tmp_path / "out", pin_path=pin, open_url=open_url)

    assert urls == []


def test_a_file_that_is_not_the_pinned_one_is_refused(tmp_path: Path) -> None:
    open_url, _ = serving({**FILES, "model.bin": b"something else"})

    with pytest.raises(ValueError, match="integrity"):
        provision(tmp_path / "out", pin_path=write_pin(tmp_path, "abc123"), open_url=open_url)


def fake_conversion(monkeypatch: pytest.MonkeyPatch, files: dict[str, bytes] = FILES) -> list[Path]:
    converted: list[Path] = []

    def convert(weights: Path, tokenizer: Path, out: Path, quantization: str) -> None:
        assert weights.read_bytes() == b"npz" and quantization == "int8"
        converted.append(out)
        out.mkdir()
        for name, content in files.items():
            if name != "model.spm":
                (out / name).write_bytes(content)

    monkeypatch.setattr(tool, "_convert", convert)
    return converted


def test_with_nothing_published_it_builds_from_hplts_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    converted = fake_conversion(monkeypatch)
    open_url, urls = serving({"model.npz": b"npz", "model.spm": b"spm"})

    target = provision(tmp_path / "out", pin_path=write_pin(tmp_path, None), open_url=open_url)

    assert len(converted) == 2
    assert all(url.startswith("https://huggingface.co/HPLT/") for url in urls)
    assert "/resolve/hplt-revision/" in urls[0]
    assert (target / "hi-en" / "model.spm").read_bytes() == b"spm"
    assert sorted(path.name for path in (target / "hi-en").iterdir()) == sorted(FILES)
    assert sorted(path.name for path in target.iterdir()) == ["README.md", "en-hi", "hi-en"]


def test_from_source_builds_even_when_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    converted = fake_conversion(monkeypatch)
    open_url, urls = serving({"model.npz": b"npz", "model.spm": b"spm"})

    provision(
        tmp_path / "out",
        pin_path=write_pin(tmp_path, "abc123"),
        from_source=True,
        open_url=open_url,
    )

    assert len(converted) == 2
    assert not any(url.startswith(UPSTREAM) for url in urls)


def test_a_build_that_differs_from_the_pin_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_conversion(monkeypatch, {**FILES, "model.bin": b"different"})
    open_url, _ = serving({"model.npz": b"npz", "model.spm": b"spm"})

    with pytest.raises(ValueError, match="integrity"):
        provision(tmp_path / "out", pin_path=write_pin(tmp_path, None), open_url=open_url)


def test_the_model_card_credits_hplt_as_its_license_requires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_conversion(monkeypatch)
    open_url, _ = serving({"model.npz": b"npz", "model.spm": b"spm"})

    target = provision(tmp_path / "out", pin_path=write_pin(tmp_path, None), open_url=open_url)

    card = (target / "README.md").read_text(encoding="utf-8")
    assert "license: cc-by-4.0" in card
    assert "HPLT, licensed under CC BY 4.0." in card
    assert "`hplt-revision`" in card


def test_the_real_pin_covers_both_directions_and_every_file_the_provider_needs() -> None:
    from ai_tutor.translation.providers.ctranslate2 import MODEL_FILES

    pin = json.loads(
        (REPO / "packaging" / "pins" / "translation-models.json").read_text(encoding="utf-8")
    )

    assert set(pin["models"]) == {"hi-en", "en-hi"}
    for model in pin["models"].values():
        assert set(model["files"]) == set(MODEL_FILES)
        assert model["source"]["revision"]


def _payload_module() -> Any:
    path = REPO / "backend" / "tools" / "payload" / "build_payload.py"
    spec = importlib.util.spec_from_file_location("build_payload", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_payload_refuses_models_a_laptop_could_not_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _payload_module()
    write_pin(tmp_path, None)
    monkeypatch.setattr(payload, "PINS", tmp_path)

    with pytest.raises(SystemExit, match="publish the converted models"):
        payload.translation_group()


def test_the_payload_lists_each_published_file_where_the_tutor_looks_for_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _payload_module()
    write_pin(tmp_path, "abc123")
    monkeypatch.setattr(payload, "PINS", tmp_path)

    group = payload.translation_group()

    assert group["id"] == "translation"
    urls = {file["dest"]: file["url"] for file in group["files"]}
    assert len(urls) == 8
    assert urls["translation/hi-en/model.bin"] == f"{UPSTREAM}/resolve/abc123/hi-en/model.bin"
