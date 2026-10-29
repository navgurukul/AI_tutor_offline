import hashlib
import io
import json
import urllib.error
from pathlib import Path
from urllib.request import Request

import pytest

from ai_tutor.common.errors import EmbeddingModelUnavailable
from ai_tutor.rag.config import RagSettings
from ai_tutor.tools import fetch_rag_model, model_assets

REPO = "https://huggingface.co/intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
ASSETS = {
    "config.json": b'{"model_type":"bert"}',
    "tokenizer.json": b'{"version":"1.0"}',
    "model.onnx": b"test ONNX graph",
}


@pytest.fixture
def pin(tmp_path: Path) -> Path:
    path = tmp_path / "rag-e5-model.json"
    path.write_text(
        json.dumps({
            "upstream": REPO,
            "revision": REVISION,
            "files": {
                name: {
                    "path": "onnx/model.onnx" if name == "model.onnx" else name,
                    "size": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
                for name, content in ASSETS.items()
            },
        }),
        encoding="utf-8",
    )
    return path


def response(request: Request, *, timeout: int) -> io.BytesIO:
    assert timeout == 120
    return io.BytesIO(ASSETS[request.full_url.rsplit("/", 1)[-1]])


def no_download(*args: object, **kwargs: object) -> io.BytesIO:
    pytest.fail("No download should be attempted")


def test_downloads_all_runtime_assets_from_the_pinned_revision(tmp_path: Path, pin: Path) -> None:
    destination = tmp_path / "models" / "e5-small"
    requested: list[str] = []

    def record(request: Request, *, timeout: int) -> io.BytesIO:
        requested.append(request.full_url)
        return response(request, timeout=timeout)

    assert fetch_rag_model.provision(destination, pin_path=pin, open_url=record) == destination
    assert requested == [
        f"{REPO}/resolve/{REVISION}/config.json",
        f"{REPO}/resolve/{REVISION}/tokenizer.json",
        f"{REPO}/resolve/{REVISION}/onnx/model.onnx",
    ]
    assert {path.name: path.read_bytes() for path in destination.iterdir()} == ASSETS


def test_repeated_provisioning_is_offline(tmp_path: Path, pin: Path) -> None:
    destination = tmp_path / "models"
    fetch_rag_model.provision(destination, pin_path=pin, open_url=response)

    fetch_rag_model.provision(destination, pin_path=pin, open_url=no_download)


def test_downloads_only_missing_files(tmp_path: Path, pin: Path) -> None:
    destination = tmp_path / "models"
    destination.mkdir()
    for name in ("config.json", "model.onnx"):
        (destination / name).write_bytes(ASSETS[name])
    requested: list[str] = []

    def record(request: Request, *, timeout: int) -> io.BytesIO:
        requested.append(request.full_url)
        return response(request, timeout=timeout)

    fetch_rag_model.provision(destination, pin_path=pin, open_url=record)

    assert requested == [f"{REPO}/resolve/{REVISION}/tokenizer.json"]


@pytest.mark.parametrize("name", ASSETS)
def test_rejects_existing_corrupt_files_without_overwriting(
    tmp_path: Path, pin: Path, name: str,
) -> None:
    destination = tmp_path / "models"
    destination.mkdir()
    for filename, content in ASSETS.items():
        (destination / filename).write_bytes(content)
    corrupt = b"x" * len(ASSETS[name])
    (destination / name).write_bytes(corrupt)

    with pytest.raises(ValueError, match="Move it aside and rerun setup"):
        fetch_rag_model.provision(destination, pin_path=pin, open_url=no_download)

    assert (destination / name).read_bytes() == corrupt


@pytest.mark.parametrize("corrupt", [b"partial", b"x" * len(ASSETS["config.json"])])
def test_corrupt_download_is_not_installed(tmp_path: Path, pin: Path, corrupt: bytes) -> None:
    destination = tmp_path / "models"

    with pytest.raises(ValueError, match="failed integrity verification"):
        fetch_rag_model.provision(
            destination, pin_path=pin, open_url=lambda *_a, **_kw: io.BytesIO(corrupt)
        )

    assert list(destination.iterdir()) == []


def test_interrupted_download_cleans_up_and_can_be_retried(tmp_path: Path, pin: Path) -> None:
    destination = tmp_path / "models"

    class Interrupted(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell():
                raise OSError("connection interrupted")
            return super().read(3)

    with pytest.raises(OSError, match="connection interrupted"):
        fetch_rag_model.provision(
            destination, pin_path=pin, open_url=lambda *_a, **_kw: Interrupted(b"partial")
        )
    assert list(destination.iterdir()) == []

    fetch_rag_model.provision(destination, pin_path=pin, open_url=response)
    assert {path.name: path.read_bytes() for path in destination.iterdir()} == ASSETS


def test_destination_uses_backend_settings_not_working_directory(
    tmp_path: Path, pin: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AITUTOR_EMBEDDING_MODEL_PATH", str(tmp_path / "custom"))

    destination = fetch_rag_model.provision(pin_path=pin, open_url=response)

    assert destination == RagSettings.from_env().model_path == tmp_path / "custom"


def test_default_destination_matches_the_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AITUTOR_EMBEDDING_MODEL_PATH", raising=False)
    expected = (
        Path(__file__).resolve().parents[4] / "models" / "rag" / "embeddings" / "e5-small"
    )
    assert RagSettings.from_env().model_path == expected


def test_main_checks_real_adapter_before_reporting_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(fetch_rag_model, "provision", lambda: tmp_path)
    warmed: list[Path] = []
    monkeypatch.setattr(
        fetch_rag_model.E5Embedding, "warm", lambda self: warmed.append(self.path)
    )

    assert fetch_rag_model.main() == 0
    assert warmed == [tmp_path]
    assert "ready for offline use" in capsys.readouterr().out


@pytest.mark.parametrize(
    "error", [urllib.error.URLError("offline"), ValueError("bad hash"), OSError("disk full")]
)
def test_main_reports_provisioning_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception,
) -> None:
    def fail() -> Path:
        raise error

    monkeypatch.setattr(fetch_rag_model, "provision", fail)

    assert fetch_rag_model.main() == 1
    captured = capsys.readouterr()
    assert "E5 RAG model setup failed" in captured.err
    assert "ready for offline use" not in captured.out


def test_main_reports_inference_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(fetch_rag_model, "provision", lambda: tmp_path)

    def fail(self: fetch_rag_model.E5Embedding) -> None:
        raise EmbeddingModelUnavailable("Invalid graph")

    monkeypatch.setattr(fetch_rag_model.E5Embedding, "warm", fail)

    assert fetch_rag_model.main() == 1
    captured = capsys.readouterr()
    assert "Invalid graph" in captured.err
    assert "ready for offline use" not in captured.out


def test_atomic_install_preserves_a_concurrent_valid_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    destination = tmp_path / "model.onnx"
    content = ASSETS["model.onnx"]

    def concurrent_download(source: str, target: Path) -> None:
        target.write_bytes(content)
        raise FileExistsError

    monkeypatch.setattr(model_assets.os, "link", concurrent_download)

    downloaded = model_assets.download_asset(
        "https://example.invalid/model.onnx", destination, len(content),
        hashlib.sha256(content).hexdigest(), open_url=lambda *_a, **_kw: io.BytesIO(content),
    )

    assert not downloaded
    assert destination.read_bytes() == content
    assert list(tmp_path.iterdir()) == [destination]


def test_checked_in_pin_contains_only_the_verified_runtime_assets() -> None:
    path = Path(__file__).resolve().parents[5] / "packaging" / "pins" / "rag-e5-model.json"
    lock = json.loads(path.read_text(encoding="utf-8"))
    assert lock["upstream"] == REPO
    assert lock["revision"] == REVISION
    assert lock["model_id"] == "intfloat/multilingual-e5-small"
    assert set(lock["files"]) == set(ASSETS)
    assert lock["files"]["config.json"] == {
        "path": "config.json",
        "size": 655,
        "sha256": "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959",
    }
    assert lock["files"]["tokenizer.json"] == {
        "path": "tokenizer.json",
        "size": 17_082_730,
        "sha256": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    }
    assert lock["files"]["model.onnx"] == {
        "path": "onnx/model.onnx",
        "size": 470_268_510,
        "sha256": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
    }
