"""What every provider factory receives, and strict reading of a profile section (14 §5–§6)."""

import dataclasses
import types
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Union, get_args, get_origin, get_type_hints

from ai_tutor.common.profile import ProfileError

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


@dataclass(frozen=True)
class ProviderContext:
    """Given to every factory alongside its section of the profile."""

    section: str  # where the settings came from, such as "chat_model"


def read_settings[S: DataclassInstance](cls: type[S], section: Mapping[str, Any], path: str) -> S:
    """`section` as an instance of the dataclass `cls`.

    An unknown key, a missing required one or a wrong type is an error naming the key path, so
    a typo in a profile stops startup instead of quietly falling back to a default (14 §5).
    `provider` is the registry's key rather than a setting, so it is skipped.
    """
    hints = get_type_hints(cls)
    fields = {field.name: field for field in dataclasses.fields(cls)}
    unknown = sorted(set(section) - set(fields) - {"provider"})
    if unknown:
        raise ProfileError(f"{path}.{unknown[0]}: unknown setting")

    values: dict[str, Any] = {}
    for name, field in fields.items():
        if name not in section:
            no_default = field.default is dataclasses.MISSING
            if no_default and field.default_factory is dataclasses.MISSING:
                raise ProfileError(f"{path}.{name}: required")
            continue
        value, expected = section[name], hints[name]
        if not _matches(value, expected):
            raise ProfileError(f"{path}.{name}: expected {_describe(expected)}, got {value!r}")
        values[name] = float(value) if expected is float else value
    return cls(**values)


def _matches(value: Any, expected: Any) -> bool:
    if get_origin(expected) in (Union, types.UnionType):
        return any(_matches(value, option) for option in get_args(expected))
    if isinstance(value, bool):
        return expected is bool  # TOML's true is not the number 1
    if expected is float:
        return isinstance(value, (int, float))
    return isinstance(expected, type) and isinstance(value, expected)


def _describe(expected: Any) -> str:
    if get_origin(expected) in (Union, types.UnionType):
        return " or ".join(_describe(option) for option in get_args(expected))
    return {int: "a whole number", float: "a number", str: "text", bool: "true or false"}.get(
        expected, str(expected)
    )
