"""Generate the small synthetic package used by native release-auth tests.

This is test data, not an installer or release artifact. Keep the bytes and
digest aligned with the signed envelope fixture files in this directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_NAME = "native-release-package.bin"
PAYLOAD = b"MITRA native test package fixture v2\n"
EXPECTED_SIZE = 37
EXPECTED_SHA256 = "d14030d0933e275bd2d347427db40e369ec4c59276111753cb1dadad45474d96"


def verify_payload(path: Path) -> None:
    if not path.is_file():
        raise SystemExit(f"native release test payload is missing: {path}")
    actual = path.read_bytes()
    size = len(actual)
    digest = hashlib.sha256(actual).hexdigest()
    if size != EXPECTED_SIZE or digest != EXPECTED_SHA256 or actual != PAYLOAD:
        raise SystemExit(
            f"native release test payload mismatch: size={size}, sha256={digest}; "
            f"expected size={EXPECTED_SIZE}, sha256={EXPECTED_SHA256}"
        )


def verify_envelopes() -> int:
    envelope_paths = sorted(FIXTURES.glob("native-release-envelope*.json"))
    if not envelope_paths:
        raise SystemExit(f"no native release envelope fixtures found under {FIXTURES}")
    for envelope_path in envelope_paths:
        try:
            document = json.loads(envelope_path.read_text(encoding="utf-8"))
            envelope = document["envelope"]
            size = envelope["size_bytes"]
            digest = envelope["sha256"]
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise SystemExit(f"invalid native release fixture {envelope_path}: {error}") from error
        if size != EXPECTED_SIZE or digest != EXPECTED_SHA256:
            raise SystemExit(
                f"native release fixture {envelope_path.name} expects size={size}, "
                f"sha256={digest}; expected size={EXPECTED_SIZE}, sha256={EXPECTED_SHA256}"
            )
    return len(envelope_paths)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify an existing fixture without writing it",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="write or check a temporary fixture path instead of the repository fixture path",
    )
    args = parser.parse_args()

    fixture_path = args.output or FIXTURES / FIXTURE_NAME
    if not args.check:
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        fixture_path.write_bytes(PAYLOAD)
    verify_payload(fixture_path)
    envelope_count = verify_envelopes()
    print(
        f"Verified {fixture_path}: {EXPECTED_SIZE} bytes, sha256={EXPECTED_SHA256}; "
        f"{envelope_count} signed envelope fixtures agree"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
