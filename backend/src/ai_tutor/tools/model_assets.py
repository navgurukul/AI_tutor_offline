"""Verified, atomic downloads shared by explicit model provisioning commands."""

import hashlib
import os
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

CHUNK_SIZE = 1024 * 1024


def verify_asset(path: Path, expected_size: int, expected_sha256: str) -> None:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(CHUNK_SIZE):
            size += len(chunk)
            digest.update(chunk)
    if size != expected_size or digest.hexdigest() != expected_sha256:
        raise ValueError(
            f"Existing model asset failed integrity verification: {path} "
            f"(size={size}, sha256={digest.hexdigest()}). Move it aside and rerun setup."
        )


def download_asset(
    url: str,
    destination: Path,
    expected_size: int,
    expected_sha256: str,
    *,
    open_url: Callable[..., BinaryIO] | None = None,
) -> bool:
    """Return True for a download, False for reuse; never replace an existing file."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        verify_asset(destination, expected_size, expected_sha256)
        return False

    request = urllib.request.Request(url, headers={"User-Agent": "offline-ai-tutor-setup/0.1"})
    opener = open_url or urllib.request.urlopen
    digest = hashlib.sha256()
    size = 0
    temporary_name: str | None = None
    try:
        with opener(request, timeout=120) as response, tempfile.NamedTemporaryFile(
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".part",
            delete=False,
        ) as temporary:
            temporary_name = temporary.name
            while chunk := response.read(CHUNK_SIZE):
                size += len(chunk)
                digest.update(chunk)
                temporary.write(chunk)
            temporary.flush()
            os.fsync(temporary.fileno())

        if size != expected_size or digest.hexdigest() != expected_sha256:
            raise ValueError(
                f"Downloaded {destination.name} failed integrity verification "
                f"(size={size}, sha256={digest.hexdigest()})."
            )

        try:
            # A sibling hard link installs atomically without overwriting a concurrent download.
            os.link(temporary_name, destination)
        except FileExistsError:
            verify_asset(destination, expected_size, expected_sha256)
            return False
        return True
    finally:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)
