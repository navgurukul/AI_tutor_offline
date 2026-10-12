"""Finds a provider by the name a profile gives it (14 §6).

A provider is a folder in its component's providers/, so adding one edits no central list.
"""

import importlib
from collections.abc import Callable
from typing import Any

from ai_tutor.common.profile import ProfileError


def load_factory(
    component: str, provider: str, factory: str, *, section: str
) -> Callable[..., Any]:
    """The factory named `factory` in ai_tutor.<component>.providers.<provider>."""
    module_name = f"ai_tutor.{component}.providers.{provider.replace('-', '_')}"
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name and module_name.startswith(error.name):
            raise ProfileError(f"{section}.provider: no {component} provider named {provider!r}")
        # The provider exists but its engine library is an extra that is not installed.
        raise ProfileError(
            f"{section}.provider: {provider!r} needs the {error.name!r} package. "
            "Install the extras with `uv sync --all-extras`."
        ) from error
    try:
        found: Callable[..., Any] = getattr(module, factory)
    except AttributeError as error:
        raise ProfileError(f"{section}.provider: {provider!r} has no {factory}()") from error
    return found
