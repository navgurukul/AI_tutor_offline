"""Focused build identity contract tests; no payload downloads are performed."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend" / "tools" / "payload"))
sys.path.insert(0, str(ROOT / "packaging" / "installer" / "launcher"))
import build_payload
import aitutor_updates


@pytest.mark.parametrize(
    ("target", "variant", "platform", "architecture"),
    [
        ("windows", "online", "windows", "x86_64"),
        ("windows", "lite", "windows", "x86_64"),
        ("macos", "standard", "macos", "arm64"),
        ("macos-intel", "standard", "macos", "x86_64"),
    ],
)
def test_payload_identity_is_explicit_and_runtime_valid(
    target: str, variant: str, platform: str, architecture: str,
) -> None:
    identity = build_payload.build_update_identity(
        target=target, variant=variant, channel="pilot", version="1.2.3",
    )
    assert identity == {
        "app_version": "1.2.3",
        "update_channel": "pilot",
        "install_variant": variant,
        "platform": platform,
        "architecture": architecture,
    }
    validated = aitutor_updates.validate_build_identity(
        identity, expected_platform=platform, expected_architecture=architecture,
    )
    assert validated.install_variant == variant


@pytest.mark.parametrize(
    ("target", "variant", "channel", "version"),
    [
        ("windows", "online", "", "1.2.3"),
        ("windows", "online", "beta", "1.2.3"),
        ("windows", "standard", "all", "1.2.3"),
        ("macos", "online", "all", "1.2.3"),
        ("macos-intel", "lite", "pilot", "1.2.3"),
        ("linux", "standard", "all", "1.2.3"),
        ("windows", "online", "all", "01.2.3"),
    ],
)
def test_payload_identity_rejects_invalid_inputs(
    target: str, variant: str, channel: str, version: str,
) -> None:
    with pytest.raises(SystemExit):
        build_payload.build_update_identity(
            target=target, variant=variant, channel=channel, version=version,
        )


def test_final_build_metadata_combines_identity_and_payload_metrics_once() -> None:
    metadata = build_payload.payload_build_metadata(
        target="windows", variant="lite", channel="all", version="1.2.3",
        commit="abc123", built_at="2026-12-28T00:00:00+00:00", python_version="3.12",
        ollama_version="0.1.0", chat_model="qwen:test", embedding_model="e5@revision",
        vc_crt="14.0", textbook_library="release: 100 books", payload_mb=100, models_mb=2500,
    )
    assert {key: metadata[key] for key in build_payload.UPDATE_IDENTITY_FIELDS} == {
        "app_version": "1.2.3", "update_channel": "all", "install_variant": "lite",
        "platform": "windows", "architecture": "x86_64",
    }
    assert metadata["payload_mb"] == 100
    assert metadata["models_mb"] == 2500


@pytest.mark.parametrize(
    ("target", "expected_platform"),
    [
        ("windows", ["--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.12"]),
        ("macos", ["--python-platform", "aarch64-apple-darwin", "--python-version", "3.12"]),
        ("macos-intel", ["--python-platform", "x86_64-apple-darwin", "--python-version", "3.12"]),
    ],
)
def test_payload_target_runtime_configuration_remains_available(
    target: str, expected_platform: list[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_payload.Target, "name", target)
    assert build_payload.Target.uv_platform() == expected_platform
    assert isinstance(build_payload.Target.runtime("python"), dict)


@pytest.mark.parametrize("arguments", [["--out", "/tmp/payload-cli-test"], ["--variant", "online", "--out", "/tmp/payload-cli-test"], ["--channel", "all", "--out", "/tmp/payload-cli-test"]])
def test_payload_cli_rejects_omitted_variant_or_channel(arguments: list[str]) -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "backend" / "tools" / "payload" / "build_payload.py"), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "--variant" in result.stderr or "--channel" in result.stderr
