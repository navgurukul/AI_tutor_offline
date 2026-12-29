from __future__ import annotations

import base64
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import configure_release_trust as trust_config


def test_payload_trust_configuration_is_embedded_and_has_no_private_material(tmp_path: Path) -> None:
    public_key = base64.b64encode(b"p" * 32).decode("ascii")
    target = trust_config.configure(tmp_path, key_id="approved-release-1", public_key_b64=public_key)
    source = target.read_text(encoding="utf-8")
    assert "approved-release-1" in source
    assert public_key in source
    assert "PRIVATE" not in source


@pytest.mark.parametrize(
    ("key_id", "public_key", "message"),
    [
        ("approved-release-1", "", "configured together"),
        ("bad key id", base64.b64encode(b"p" * 32).decode("ascii"), "malformed"),
        ("approved-release-1", base64.b64encode(b"short").decode("ascii"), "32 bytes"),
    ],
)
def test_payload_trust_configuration_fails_closed(
    tmp_path: Path, key_id: str, public_key: str, message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        trust_config.configure(tmp_path, key_id=key_id, public_key_b64=public_key)
