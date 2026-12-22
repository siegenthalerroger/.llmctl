"""A minimal TOML emitter for the files the packer writes.

The standard library reads TOML (`tomllib`) but cannot write it, and the
packer needs only a small subset: strings, booleans, integers, string arrays
and nested tables. Every string value, and every key that is not a bare key, is
written as a basic (double-quoted) string with every control character escaped,
so no input can end a string early or start a new key. The tests round-trip
each value through `tomllib`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from typing import Final

from .errors import LlmctlError

__all__ = ["TomlError", "dumps"]


class TomlError(LlmctlError):
    """A value this emitter does not support."""


_BARE_KEY: Final = re.compile(r"^[A-Za-z0-9_-]+$")
_ESCAPES: Final = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def _basic_string(value: str) -> str:
    """`value` as a TOML basic (double-quoted) string, every control character escaped."""
    out = []
    for char in value:
        if char in _ESCAPES:
            out.append(_ESCAPES[char])
        elif unicodedata.category(char) == "Cc":
            out.append(f"\\u{ord(char):04X}")
        else:
            out.append(char)
    return '"' + "".join(out) + '"'


def _key(key: str) -> str:
    if not key:
        raise TomlError("empty key")
    return key if _BARE_KEY.match(key) else _basic_string(key)


def _inline_value(value: object, dotted_path: str) -> str:
    """A value written on its key's line; `dotted_path` names the key in an error."""
    if isinstance(value, bool):  # before int, which it subclasses
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _basic_string(value)
    if isinstance(value, Sequence):
        items = list(value)
        if not all(isinstance(item, str) for item in items):
            raise TomlError(f"{dotted_path}: only arrays of strings are supported")
        return "[" + ", ".join(_basic_string(item) for item in items) + "]"
    raise TomlError(f"{dotted_path}: unsupported value type {type(value).__name__}")


def _table_header_needed(
    path: tuple[str, ...], inline_entries: Sequence[object], tables: Sequence[object]
) -> bool:
    """Whether a table gets a `[header]` line.

    The root has none, and neither does a table holding only sub-tables, whose
    headers imply it; an empty table keeps its header so it still exists.
    """
    return bool(path) and (bool(inline_entries) or not tables)


def _table_lines(data: Mapping[str, object], path: tuple[str, ...]) -> Iterator[str]:
    """The lines of the table at `path`, then of each table nested in it."""
    inline_entries = [(key, value) for key, value in data.items() if not isinstance(value, Mapping)]
    tables = [(key, value) for key, value in data.items() if isinstance(value, Mapping)]
    if _table_header_needed(path, inline_entries, tables):
        yield ""
        yield "[" + ".".join(_key(part) for part in path) + "]"
    for key, value in inline_entries:
        yield f"{_key(key)} = {_inline_value(value, '.'.join((*path, key)))}"
    for key, table in tables:
        yield from _table_lines(table, (*path, key))


def dumps(data: Mapping[str, object]) -> str:
    """`data` as a TOML document: top-level keys first, then each table."""
    lines = list(_table_lines(data, ()))
    # A document that opens with a table has no blank line above its first header.
    if lines and lines[0] == "":
        lines = lines[1:]
    return "\n".join(lines) + "\n"
