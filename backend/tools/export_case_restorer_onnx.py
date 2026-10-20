"""Export the pinned ReCasePunct safetensors model for the PyTorch-free runtime."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import onnx
import torch
from safetensors.torch import load_file
from transformers import AlbertConfig, AlbertModel


class ReCaseModel(torch.nn.Module):
    def __init__(self, config: AlbertConfig) -> None:
        super().__init__()
        self.albert = AlbertModel(config)
        self.dropout = torch.nn.Dropout(config.classifier_dropout_prob)
        self.punctuation_classifier = torch.nn.Linear(config.hidden_size, 11)
        self.casing_classifier = torch.nn.Linear(config.hidden_size, 3)

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor,
        token_type_ids: torch.Tensor,
    ) -> torch.Tensor:
        outputs = self.albert(
            input_ids,
            attention_mask=attention_mask,
            token_type_ids=token_type_ids,
        )
        return self.casing_classifier(self.dropout(outputs.last_hidden_state))


def export(model_dir: Path) -> tuple[int, str]:
    source = model_dir / "model.safetensors"
    config_path = model_dir / "config.json"
    if not source.is_file() or not config_path.is_file():
        raise FileNotFoundError(
            f"Expected the pinned model.safetensors and config.json in {model_dir}; "
            "run `uv run python -m ai_tutor.tools.fetch_stt_case_model` first."
        )

    config = AlbertConfig.from_pretrained(str(model_dir), local_files_only=True)
    model = ReCaseModel(config)
    model.load_state_dict(load_file(str(source), device="cpu"))
    model.eval()

    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=model_dir, prefix="model.", suffix=".onnx", delete=False,
        ) as temporary:
            temporary_name = temporary.name
        torch.onnx.export(
            model,
            (
                torch.ones((1, 2), dtype=torch.long),
                torch.ones((1, 2), dtype=torch.long),
                torch.zeros((1, 2), dtype=torch.long),
            ),
            temporary_name,
            input_names=["input_ids", "attention_mask", "token_type_ids"],
            output_names=["casing_logits"],
            dynamic_axes={
                "input_ids": {0: "batch_size", 1: "sequence_length"},
                "attention_mask": {0: "batch_size", 1: "sequence_length"},
                "token_type_ids": {0: "batch_size", 1: "sequence_length"},
                "casing_logits": {0: "batch_size", 1: "sequence_length"},
            },
            opset_version=17,
            dynamo=False,
        )
        onnx.checker.check_model(temporary_name)
        target = model_dir / "model.onnx"
        os.replace(temporary_name, target)
        temporary_name = None
    finally:
        if temporary_name is not None:
            Path(temporary_name).unlink(missing_ok=True)

    with target.open("rb") as exported:
        digest = hashlib.file_digest(exported, "sha256").hexdigest()
    manifest_path = model_dir / "model-manifest.json"
    if manifest_path.is_file():
        manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("sha256", {})["model.onnx"] = digest
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target.stat().st_size, digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "models" / "stt" / "case-restorer",
    )
    args = parser.parse_args()
    size, digest = export(args.model_dir.resolve())
    print(f"Exported {args.model_dir / 'model.onnx'} ({size} bytes, SHA-256 {digest})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
