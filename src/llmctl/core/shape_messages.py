"""The wording the frontmatter parsers share when a value or a key has the wrong shape."""

from __future__ import annotations

import difflib

__all__ = ["allowed_names", "did_you_mean", "kind_of"]


def kind_of(value: object) -> str:
    """How a value that is not the expected type reads in a message."""
    if value is None:
        return "empty"
    for types, name in (
        (bool, "a boolean"),  # before int: bool is an int
        ((int, float), "a number"),
        (str, "a string"),
        (list, "a list"),
        (dict, "a mapping"),
    ):
        if isinstance(value, types):
            return name
    return f"a {type(value).__name__}"


def did_you_mean(name: object, allowed: tuple[str, ...]) -> str:
    folded = {a.lower(): a for a in allowed}
    close = difflib.get_close_matches(str(name).lower(), folded, n=1)
    return f"; did you mean `{folded[close[0]]}`?" if close else ""


def allowed_names(names: tuple[str, ...]) -> str:
    return ", ".join(f"`{n}`" for n in names)
