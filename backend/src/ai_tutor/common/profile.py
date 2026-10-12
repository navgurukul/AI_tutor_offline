"""Profiles: which provider runs each port, and every tuning value, as TOML (14 §5)."""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENV_PREFIX = "AITUTOR__"


class ProfileError(ValueError):
    """A profile that cannot run. The message starts with the key path at fault."""


@dataclass(frozen=True)
class Profile:
    name: str
    sections: Mapping[str, Mapping[str, Any]]

    def section(self, key: str, *, required: bool = True) -> Mapping[str, Any]:
        value = self.sections.get(key)
        if value is None:
            if required:
                raise ProfileError(f"{key}: missing from profile {self.name!r}")
            return {}
        return value


def load_profile(path: Path, environ: Mapping[str, str] = os.environ) -> Profile:
    """Reads a profile, then applies the overrides in `environ`.

    An override is named after the key path it replaces, such as
    AITUTOR__CHAT_MODEL__MODEL=qwen2.5:1.5b for `model` in `[chat_model]`.
    """
    try:
        data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ProfileError(f"{path}: cannot read the profile ({error.strerror})") from error
    except tomllib.TOMLDecodeError as error:
        raise ProfileError(f"{path}: not valid TOML ({error})") from error

    for variable, raw in environ.items():
        if variable.startswith(ENV_PREFIX):
            *tables, key = variable[len(ENV_PREFIX) :].lower().split("__")
            target = data
            for table in tables:
                target = target.setdefault(table, {})
                if not isinstance(target, dict):
                    raise ProfileError(f"{variable}: {table} is a value, not a section")
            target[key] = _toml_value(raw)

    name = str(data.pop("profile", path.stem))
    for key, value in data.items():
        if not isinstance(value, dict):
            raise ProfileError(f"{key}: expected a [{key}] section")
    return Profile(name=name, sections=data)


def _toml_value(raw: str) -> Any:
    """`0.5` is a number and `true` a boolean, as they would be in the file; the rest is text."""
    try:
        return tomllib.loads(f"value = {raw}")["value"]
    except tomllib.TOMLDecodeError:
        return raw
