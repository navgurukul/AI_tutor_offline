from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Self
import pytest

from ai_tutor.tools.fetch_stt_case_model import _asset_url, _download

REPO = "https://huggingface.co/MihaiPopa-1/ReCasePunct-1.1-Flash-Lite"
REVISION = "b800b95745db1612c5dced5766915fb3244fb99c"


class Response(io.BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def test_download_verifies_and_saves_the_pinned_asset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    content = b"verified casing weights"
    from urllib import request

    monkeypatch.setattr(request, "urlopen", lambda *_args, **_kwargs: Response(content))
    destination = tmp_path / "model.safetensors"

    _download(
        f"{REPO}/resolve/{REVISION}/model.safetensors",
        destination,
        len(content),
        hashlib.sha256(content).hexdigest(),
    )

    assert destination.read_bytes() == content


def test_valid_existing_asset_is_reused_and_invalid_asset_is_preserved(tmp_path: Path) -> None:
    content = b"known model"
    digest = hashlib.sha256(content).hexdigest()
    destination = tmp_path / "model.safetensors"
    destination.write_bytes(content)

    _download("unused", destination, len(content), digest)
    destination.write_bytes(b"user file")
    with pytest.raises(ValueError, match="failed integrity check"):
        _download("unused", destination, len(content), digest)
    assert destination.read_bytes() == b"user file"


def test_corrupt_download_is_removed_and_can_be_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from urllib import request

    destination = tmp_path / "model.safetensors"
    expected = b"complete weights"
    url = f"{REPO}/resolve/{REVISION}/model.safetensors"
    monkeypatch.setattr(request, "urlopen", lambda *_args, **_kwargs: Response(b"partial"))
    with pytest.raises(ValueError, match="failed integrity verification"):
        _download(url, destination, len(expected), hashlib.sha256(expected).hexdigest())
    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []

    monkeypatch.setattr(request, "urlopen", lambda *_args, **_kwargs: Response(expected))
    _download(url, destination, len(expected), hashlib.sha256(expected).hexdigest())
    assert destination.read_bytes() == expected


def test_urls_use_the_pinned_repositories_and_revisions() -> None:
    lock = {"upstream": REPO, "revision": REVISION}
    assert _asset_url(lock, "model.safetensors", {}) == (
        f"{REPO}/resolve/{REVISION}/model.safetensors"
    )
    assert _asset_url(
        lock,
        "config.json",
        {
            "upstream": "https://huggingface.co/albert/albert-base-v2",
            "revision": "ada8cde1d4486a2de1a5a1a242d43251074bf415",
        },
    ) == (
        "https://huggingface.co/albert/albert-base-v2/resolve/"
        "ada8cde1d4486a2de1a5a1a242d43251074bf415/config.json"
    )


def test_checked_in_pin_matches_the_downloaded_model_assets() -> None:
    pin_path = Path(__file__).resolve().parents[5] / "packaging" / "pins" / "stt-case-restorer.json"
    pin = json.loads(pin_path.read_text(encoding="utf-8"))

    assert pin["upstream"] == REPO
    assert pin["revision"] == REVISION
    assert pin["files"]["model.safetensors"] == {
        "sha256": "6b0593de29e7a6c178e88a9363450ae261bb62f4a2270ded7bb19bc2611f14a9",
        "size": 46_781_032,
    }
    assert pin["files"]["tokenizer.json"] == {
        "sha256": "bc54dd3bf4c63116a94084d78dc3c7d1827910c46dd4ef5c22f1854de38853fe",
        "size": 1_957_837,
    }
    assert pin["runtime_files"]["model.onnx"] == {
        "sha256": "1e37869102287ab10d24f451cfd51f654e4394f9151200cbadad0d860c2e5b7a",
        "size": 44_667_801,
    }
