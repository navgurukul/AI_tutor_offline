"""Configuration and cross-platform model asset resolution for sherpa-onnx."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

_HASH_CHUNK_BYTES = 1024 * 1024


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as model_file:
        while chunk := model_file.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_assets(
    *,
    model_dir: Path,
    assets: Sequence[Path],
    model_id: str,
    revision: str,
    manifest_name: str,
    fetch_command: str,
) -> None:
    """Check every asset is present and matches the hashes of the pinned revision's manifest."""
    missing = [path.name for path in assets if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            f"STT model files missing from {model_dir}: {', '.join(missing)}. "
            f"Run `{fetch_command}` during setup; assets are never "
            "downloaded automatically at runtime."
        )
    manifest_path = model_dir / manifest_name
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"STT model manifest missing: {manifest_path}. Reinstall the pinned assets "
            "with the setup tool so their revision and hashes can be verified."
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read STT model manifest {manifest_path}: {exc}") from exc
    if manifest.get("model_id") != model_id:
        raise ValueError(
            f"STT model manifest identifies {manifest.get('model_id')!r}, expected "
            f"{model_id!r}."
        )
    if manifest.get("revision") != revision:
        raise ValueError(
            f"STT model manifest revision is {manifest.get('revision')!r}, expected "
            f"{revision!r}. Reinstall the pinned assets."
        )
    hashes = manifest.get("sha256")
    if not isinstance(hashes, dict):
        raise ValueError(f"STT model manifest has no sha256 map: {manifest_path}")
    for path in assets:
        expected = hashes.get(path.name)
        if not isinstance(expected, str) or len(expected) != 64:
            raise ValueError(f"STT model manifest has no valid SHA-256 for {path.name}")
        digest = _sha256_file(path)
        if digest != expected.lower():
            raise ValueError(
                f"STT model asset hash mismatch for {path.name}: expected {expected}, "
                f"found {digest}. Reinstall the pinned assets."
            )


@dataclass(frozen=True, slots=True)
class SherpaSttConfig:
    model_dir: Path
    threads: int = 2
    sample_rate: int = 16000
    feature_dim: int = 80
    max_utterance_s: int = 30
    vad_min_silence_ms: int = 1200
    model_id: str = "indian-english-zipformer-int8"
    model_revision: str = "cacf6b88ddc98ac5d3b785e7e050726a35f0c81b"
    manifest_name: str = "model-manifest.json"

    @property
    def encoder(self) -> Path:
        return self.model_dir / "encoder-epoch-10-avg-5-chunk-64-left-256.int8.onnx"

    @property
    def decoder(self) -> Path:
        return self.model_dir / "decoder-epoch-10-avg-5-chunk-64-left-256.int8.onnx"

    @property
    def joiner(self) -> Path:
        return self.model_dir / "joiner-epoch-10-avg-5-chunk-64-left-256.int8.onnx"

    @property
    def tokens(self) -> Path:
        return self.model_dir / "tokens.txt"

    @property
    def vad_model(self) -> Path:
        return self.model_dir / "silero_vad.onnx"

    def validate(self) -> None:
        if self.sample_rate != 16000:
            raise ValueError("speech_to_text.sample_rate must be 16000")
        if self.threads < 1 or self.max_utterance_s < 1:
            raise ValueError("speech_to_text.threads and max_utterance_s must be positive")
        _verify_assets(
            model_dir=self.model_dir,
            assets=(self.encoder, self.decoder, self.joiner, self.tokens, self.vad_model),
            model_id=self.model_id,
            revision=self.model_revision,
            manifest_name=self.manifest_name,
            fetch_command="python -m ai_tutor.tools.fetch_stt_model",
        )


@dataclass(frozen=True, slots=True)
class CanarySttConfig:
    """NeMo Canary-180M-Flash, int8, as exported for sherpa-onnx (packaging/pins)."""

    model_dir: Path
    threads: int = 2
    sample_rate: int = 16000
    max_utterance_s: int = 30
    # The profile's vad_min_silence_ms: silence after speech that ends the dictation.
    end_silence_ms: int = 1200
    model_id: str = "canary-180m-flash-int8"
    model_revision: str = "9077164e0d3dd1d5353743e89ceaa1d3a770838c"
    manifest_name: str = "model-manifest.json"

    @property
    def encoder(self) -> Path:
        return self.model_dir / "encoder.int8.onnx"

    @property
    def decoder(self) -> Path:
        return self.model_dir / "decoder.int8.onnx"

    @property
    def tokens(self) -> Path:
        return self.model_dir / "tokens.txt"

    @property
    def vad_model(self) -> Path:
        return self.model_dir / "silero_vad.onnx"

    def validate(self) -> None:
        if self.sample_rate != 16000:
            raise ValueError("speech_to_text.sample_rate must be 16000")
        if self.threads < 1 or self.max_utterance_s < 1 or self.end_silence_ms < 1:
            raise ValueError(
                "speech_to_text.threads, max_utterance_s and vad_min_silence_ms must be positive"
            )
        _verify_assets(
            model_dir=self.model_dir,
            assets=(self.encoder, self.decoder, self.tokens, self.vad_model),
            model_id=self.model_id,
            revision=self.model_revision,
            manifest_name=self.manifest_name,
            fetch_command=f"python -m ai_tutor.tools.fetch_stt_model {self.model_id}",
        )
