"""What identifies a run: the settings, the code and the label every turn row carries (15 §6.2)."""

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from ai_tutor.common.profile import Profile

BACKEND_DIR = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class RunIdentity:
    profile: str
    profile_hash: str
    app_version: str
    run_label: str
    packaged: bool

    @classmethod
    def of(cls, profile: Profile, environ: Mapping[str, str] = os.environ) -> "RunIdentity":
        packaged = is_packaged(environ)
        label = re.sub(r"[^A-Za-z0-9._-]", "", environ.get("AITUTOR_RUN_LABEL", ""))[:40]
        return cls(profile.name, profile_hash(profile), app_version(packaged), label, packaged)


def is_packaged(environ: Mapping[str, str] = os.environ) -> bool:
    """PACKAGED is set by the launcher (02 §8)."""
    return environ.get("PACKAGED", "").strip().lower() not in ("", "0", "false", "no")


def profile_hash(profile: Profile) -> str:
    """The first 12 hex digits of the settings' SHA-256. Logging is left out: turning on DEBUG
    does not make two runs' numbers incomparable."""
    settings = {key: value for key, value in profile.sections.items() if key != "logging"}
    text = json.dumps(settings, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def app_version(packaged: bool, environ: Mapping[str, str] = os.environ) -> str:
    """The backend's version. In development it adds the commit, and `.dirty` when the backend
    has changes not yet committed, such as `0.1.0+27fe940.dirty`. A packaged test build adds the
    commit its payload was built from, which the launcher passes as AITUTOR_BUILD_ID."""
    try:
        version = metadata.version("ai-tutor-backend")
    except metadata.PackageNotFoundError:
        version = "0"
    if packaged:
        build = environ.get("AITUTOR_BUILD_ID", "").strip().replace("-", ".")  # e612ab0-dirty
        return f"{version}+{build}" if build else version
    commit = _git("rev-parse", "--short", "HEAD")
    if not commit:
        return version
    dirty = _git("status", "--porcelain", "--untracked-files=no", "--", ".")
    return f"{version}+{commit}{'.dirty' if dirty else ''}"


def _git(*args: str) -> str:
    try:
        done = subprocess.run(
            ["git", *args], cwd=BACKEND_DIR, capture_output=True, text=True, timeout=2, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip()
