"""Languages the interface is translated into; static/locales has one catalog per language."""
from __future__ import annotations

from collections.abc import Mapping

#: Interface languages. The first is the default and the language the interface is written in.
LANGUAGES = ("vi", "en")
DEFAULT = LANGUAGES[0]


def validate(value: object) -> str:
    """value as a setting to save. Raises ValueError for a language the interface does not have."""
    if not isinstance(value, str) or value not in LANGUAGES:
        raise ValueError(f"ui_language phải là một trong: {', '.join(LANGUAGES)}.")
    return value


def saved(config: Mapping[str, object]) -> str:
    """The saved interface language; a missing or unknown value reads as the default."""
    value = config.get("ui_language")
    return value if isinstance(value, str) and value in LANGUAGES else DEFAULT


def choose(requested: str | None, config: Mapping[str, object]) -> str:
    """The language to render a page in: a valid ?lang= (a switch in progress) first, else the saved one."""
    if requested is not None and requested in LANGUAGES:
        return requested
    return saved(config)
