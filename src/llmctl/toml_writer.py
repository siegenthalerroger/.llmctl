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
from collections.abc import Mapping, Sequence
from typing import Final

__all__ = ["TomlError", "dumps"]


class TomlError(Exception):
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


def _string(value: str) -> str:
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
    return key if _BARE_KEY.match(key) else _string(key)


def _value(value: object, where: str) -> str:
    # bool before int: bool is an int subclass.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, Sequence):
        items = list(value)
        if not all(isinstance(item, str) for item in items):
            raise TomlError(f"{where}: only arrays of strings are supported")
        return "[" + ", ".join(_string(item) for item in items) + "]"
    raise TomlError(f"{where}: unsupported value type {type(value).__name__}")


def _append_table(data: Mapping[str, object], path: tuple[str, ...], lines: list[str]) -> None:
    scalars: list[tuple[str, object]] = []
    tables: list[tuple[str, Mapping[str, object]]] = []
    for key, value in data.items():
        if isinstance(value, Mapping):
            tables.append((key, value))
        else:
            scalars.append((key, value))
    # No header for the root, or for a table holding only sub-tables (their headers imply it);
    # an empty table keeps its header so it still exists in the output.
    if path and (scalars or not tables):
        if lines:
            lines.append("")
        lines.append("[" + ".".join(_key(part) for part in path) + "]")
    for key, value in scalars:
        lines.append(f"{_key(key)} = {_value(value, '.'.join((*path, key)))}")
    for key, table in tables:
        _append_table(table, (*path, key), lines)


def dumps(data: Mapping[str, object]) -> str:
    """`data` as a TOML document: top-level keys first, then each table."""
    lines: list[str] = []
    _append_table(data, (), lines)
    return "\n".join(lines) + "\n"
