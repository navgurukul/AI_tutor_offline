"""The one place where folder paths, OS user names and credentials are taken out of text.

Everything bound for a log file, telemetry.db, an export or an upload goes through `redact_text`
(or `redact_value` for a structure). A path under the app keeps only the part below it, such as
`backend\\data\\user-library.db`; any other path keeps only its file name. The separator the text
used (`\\`, `\\\\` as in JSON, or `/`) is kept, so redacting a value never breaks the JSON around it.
"""

import functools
import getpass
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# A path's separator may be doubled, as in JSON text.
_SEP = r"[\\/]+"
_SEGMENT = r"[^\\/:\"'<>|*?\r\n]+"
_LAST = r"[^\\/\s:\"'<>|*?,;()\[\]{}]*"
_WINDOWS = rf"[A-Za-z]:{_SEP}(?:{_SEGMENT}{_SEP})*{_LAST}"
_UNC = rf"(?<![\w\\])\\\\+[^\\/\s\"'<>|]+(?:{_SEP}{_SEGMENT})*"
_POSIX = (
    r"(?<![\w/:.~-])/(?:home|Users|root|var|tmp|opt|mnt|private|Volumes|usr|etc|srv|run)"
    r"(?:/[^/\s\"'<>|*?:,;()\[\]{}]+)+"
)
_HOME = rf"(?<![\w])~{_SEP}(?:{_SEGMENT}{_SEP})*{_LAST}"
_PATH = re.compile("|".join((_WINDOWS, _UNC, _POSIX, _HOME)))
_SEPARATOR = re.compile(_SEP)

_SECRET_SHAPES = re.compile(
    r"tut_[A-Za-z0-9_-]{16,}"
    r"|sk-[A-Za-z0-9_-]{16,}"
    r"|sb_secret_[A-Za-z0-9_-]{8,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]*"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{8,}"
)
SECRET_VARIABLES = (
    "AITUTOR_LLM_API_KEY", "AITUTOR_CONTROL_TOKEN", "AITUTOR_ADMIN_TOKEN", "SUPABASE_SERVICE_ROLE_KEY",
    "AITUTOR_PUBLISH_SECRET",
)
_ROOT_VARIABLES = ("AITUTOR_PROFILE", "AITUTOR_TUTOR_DB_PATH", "AITUTOR_DB_PATH", "AITUTOR_LOG_DIR", "AITUTOR_TELEMETRY_DIR")
_COMMON_NAMES = frozenset({"root", "user", "users", "admin", "test", "default", "public", "guest", "system"})
REDACTED = "[redacted]"
USER = "<user>"

_REPO_ROOT = Path(__file__).resolve().parents[4]
_extra_roots: list[Path] = []


def add_root(path: Path) -> None:
    """Names another folder the app lives in; a path below it keeps its part below it."""
    if path not in _extra_roots:
        _extra_roots.append(path)


def _parts(path: str | Path) -> list[str]:
    return [part for part in _SEPARATOR.split(str(path)) if part]


@functools.lru_cache(maxsize=32)
def _roots(environ: tuple[str, ...], extra: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    candidates: list[Path] = [_REPO_ROOT, *map(Path, extra)]
    for value in environ:
        if value:
            path = Path(value)
            candidates.append(path.parent.parent if path.suffix else path.parent)
    return tuple(tuple(part.casefold() for part in _parts(c)) for c in candidates)


def _current_roots() -> tuple[tuple[str, ...], ...]:
    return _roots(tuple(os.environ.get(name, "") for name in _ROOT_VARIABLES), tuple(map(str, _extra_roots)))


def _shorten(match: re.Match[str]) -> str:
    text = match.group(0)
    tail = ""
    while text and text[-1] in ".!?":  # a sentence's full stop is not part of the path
        text, tail = text[:-1], text[-1] + tail
    parts = _parts(text)
    if text.startswith("~") and parts:
        parts = parts[1:]
    elif text.startswith("\\\\") and parts:
        parts = parts[1:]  # the server name goes
    separator = _SEPARATOR.search(text)
    separator_text = separator.group(0) if separator else "\\"
    if "~" == text[:1] or not parts:
        return (parts[-1] if parts else "") + tail
    folded = [part.casefold() for part in parts]
    best: tuple[str, ...] | None = None
    for root in _current_roots():
        if root and len(root) < len(folded) and tuple(folded[:len(root)]) == root and (best is None or len(root) > len(best)):
            best = root
    if best is not None:
        return separator_text.join(parts[len(best):]) + tail
    return parts[-1] + tail


@functools.lru_cache(maxsize=4)
def _names(*sources: str) -> re.Pattern[str] | None:
    found = {name for name in sources if len(name) >= 3 and name.casefold() not in _COMMON_NAMES}
    if not found:
        return None
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in sorted(found, key=len, reverse=True)) + r")(?![\w-])", re.IGNORECASE)


def _user_pattern() -> re.Pattern[str] | None:
    try:
        login = getpass.getuser()
    except Exception:  # noqa: BLE001 - no user database entry in some containers
        login = ""
    return _names(
        login, os.environ.get("USERNAME", ""), os.environ.get("USER", ""), os.environ.get("LOGNAME", ""),
        Path.home().name if os.environ.get("USERPROFILE") or os.environ.get("HOME") else "",
    )


def redact_paths(text: str) -> str:
    """Paths and the OS user's name; see the module docstring."""
    text = _PATH.sub(_shorten, text)
    pattern = _user_pattern()
    return pattern.sub(USER, text) if pattern else text


def redact_secrets(text: str) -> str:
    for name in SECRET_VARIABLES:
        value = os.environ.get(name, "")
        if len(value) >= 8:
            text = text.replace(value, REDACTED)
    return _SECRET_SHAPES.sub(REDACTED, text)


def redact_text(text: str) -> str:
    """Paths, user names and credentials."""
    return redact_secrets(redact_paths(text))


def redact_path(path: str | Path) -> str:
    """One path, as a value to show: below the app, or just the file name."""
    return redact_text(str(path))


def redact_value(value: Any) -> Any:
    """`redact_text` over every string inside a value; other types pass through."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {key: redact_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    if isinstance(value, Path):
        return redact_path(value)
    return value
