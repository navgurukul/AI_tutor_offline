"""Explicit provisioning command for the Hindi translation models (ADR-0013).

    uv run python -m ai_tutor.tools.fetch_translation_models

HPLT publishes these models as Marian weights, which no laptop should have to fetch or convert:
308 MB each, against 82 MB as CTranslate2 int8. So the int8 files are built once with this command
and published where packaging/pins/translation-models.json says, which is where it fetches them
from. Until they are published, or with --from-source, it builds them here from HPLT's own files.
The conversion takes a second and needs no PyTorch.

Every file is checked against the pin, whichever way it arrived.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from ai_tutor.tools.model_assets import download_asset, verify_asset

_BACKEND = Path(__file__).resolve().parents[3]


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def default_target() -> Path:
    models = os.environ.get("AITUTOR_MODELS_DIR") or str(_BACKEND / "models")
    return Path(models) / "translation"


def provision(
    target: Path | None = None,
    *,
    pin_path: Path | None = None,
    from_source: bool = False,
    open_url: Callable[..., BinaryIO] | None = None,
) -> Path:
    """Makes every pinned file present and verified under `target`, and returns `target`."""
    target = target or default_target()
    pin_path = pin_path or _repo_root() / "packaging" / "pins" / "translation-models.json"
    pin = json.loads(pin_path.read_text(encoding="utf-8"))
    published = pin.get("revision") and not from_source
    for direction, model in pin["models"].items():
        folder = target / direction
        print(f"Verifying/provisioning {folder}")
        if published:
            _download(pin, direction, model, folder, open_url)
        elif not _complete(model, folder):
            _build(pin, model, folder, open_url)
        _verify(model, folder)
    _write_model_card(pin, target)
    print(f"The translation models are ready: {target}")
    return target


def _complete(model: dict[str, Any], folder: Path) -> bool:
    return all((folder / name).is_file() for name in model["files"])


def _verify(model: dict[str, Any], folder: Path) -> None:
    for name, asset in model["files"].items():
        verify_asset(folder / name, int(asset["size"]), str(asset["sha256"]))


def _download(
    pin: dict[str, Any],
    direction: str,
    model: dict[str, Any],
    folder: Path,
    open_url: Callable[..., BinaryIO] | None,
) -> None:
    upstream = pin["upstream"].rstrip("/")
    for name, asset in model["files"].items():
        url = f"{upstream}/resolve/{pin['revision']}/{direction}/{name}"
        download_asset(
            url, folder / name, int(asset["size"]), str(asset["sha256"]), open_url=open_url
        )


def _build(
    pin: dict[str, Any],
    model: dict[str, Any],
    folder: Path,
    open_url: Callable[..., BinaryIO] | None,
) -> None:
    """HPLT's weights and tokenizer, verified, then converted: nothing else goes in."""
    source = model["source"]
    upstream = source["upstream"].rstrip("/")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=f".{folder.name}.") as work:
        fetched = {}
        for role in ("weights", "tokenizer"):
            asset = source[role]
            fetched[role] = Path(work) / asset["path"]
            print(f"Downloading {asset['path']} from {upstream} ({asset['size'] / 1e6:.0f} MB)")
            download_asset(
                f"{upstream}/resolve/{source['revision']}/{asset['path']}",
                fetched[role],
                int(asset["size"]),
                str(asset["sha256"]),
                open_url=open_url,
            )
        built = Path(work) / "built"
        _convert(fetched["weights"], fetched["tokenizer"], built, pin["converter"]["quantization"])
        shutil.copyfile(fetched["tokenizer"], built / "model.spm")
        if folder.exists():
            shutil.rmtree(folder)
        built.replace(folder)


def _convert(weights: Path, tokenizer: Path, out: Path, quantization: str) -> None:
    """Marian reads the tokenizer's own ids, so its vocabulary is the tokenizer's pieces in order."""
    import sentencepiece
    from ctranslate2.converters import MarianConverter

    pieces = sentencepiece.SentencePieceProcessor(model_file=str(tokenizer))
    vocabulary = out.with_name("vocabulary.yml")
    with vocabulary.open("w", encoding="utf-8", newline="\n") as lines:
        for index in range(pieces.get_piece_size()):
            piece = pieces.id_to_piece(index).replace("\\", "\\\\").replace('"', '\\"')
            lines.write(f'"{piece}": {index}\n')
    MarianConverter(str(weights), [str(vocabulary), str(vocabulary)]).convert(
        str(out), quantization=quantization, force=True
    )


def _write_model_card(pin: dict[str, Any], target: Path) -> None:
    """What the published copy says about where the models came from, as CC BY 4.0 requires."""
    sources = "\n".join(
        f"- `{direction}`: [{model['source']['upstream'].rsplit('/', 1)[1]}]"
        f"({model['source']['upstream']}), revision `{model['source']['revision']}`"
        for direction, model in pin["models"].items()
    )
    converter = pin["converter"]
    (target / "README.md").write_text(
        "---\n"
        f"license: {pin['license'].lower()}\n"
        "language: [hi, en]\n"
        "tags: [translation, ctranslate2]\n"
        "---\n\n"
        "# HPLT Hindi and English translation models, for CTranslate2\n\n"
        f"{pin['attribution']} Converted to CTranslate2 {converter['version']} with "
        f"{converter['quantization']} quantization, with no other change, by the offline AI "
        "Tutor's `fetch_translation_models` command.\n\n"
        f"{sources}\n",
        encoding="utf-8",
        newline="\n",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--from-source",
        action="store_true",
        help="build from HPLT's files even when the converted ones are published",
    )
    arguments = parser.parse_args(argv)
    try:
        provision(from_source=arguments.from_source)
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as exc:
        print(f"Translation model setup failed: {exc}", file=sys.stderr)
        print(
            "Check your network connection, then rerun "
            "`uv run python -m ai_tutor.tools.fetch_translation_models`.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
