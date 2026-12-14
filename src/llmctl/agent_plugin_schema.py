"""Hold each bundle's Agent Plugins manifest and `mcp.json` to the schema it declares.

Offline, from the copies under `schemas/agent-plugins-1.0.0/`, taken unchanged
from agentplugins/agent-plugins-spec at 60180fb9e381d83ece886cdfd6cc312fb09ed95d
(`schemas/1.0.0/`, Apache-2.0). Their `$id` is the URL `harness_layout` writes
into each file's `$schema`, so a layout that moves to another schema version has
no copy here and fails rather than passing unchecked.

The validator implements only the JSON Schema 2020-12 keywords those two files
use, and raises on any other: a schema copy that gains a keyword this code
ignores would otherwise pass everything that keyword was meant to reject.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from importlib import resources
from pathlib import Path
from typing import Final

from .harness_layout import AGENT_PLUGINS_MCP_SCHEMA, AGENT_PLUGINS_SCHEMA

__all__ = ["SchemaError", "bundle_problems", "schema_for", "validate"]

SCHEMA_DIR: Final = "schemas/agent-plugins-1.0.0"
# The bundle file each schema governs, keyed by the `$id` the file declares.
FILES: Final = {
    AGENT_PLUGINS_SCHEMA: "plugin.json",
    AGENT_PLUGINS_MCP_SCHEMA: "mcp.json",
}

# Annotations and identifiers: they constrain nothing.
_ANNOTATIONS: Final = frozenset({"$schema", "$id", "$defs", "title", "description"})
_TYPES: Final = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


class SchemaError(Exception):
    """A vendored schema uses something this validator does not implement."""


def schema_for(schema_id: str) -> dict:
    """The vendored schema whose `$id` is `schema_id`."""
    name = FILES.get(schema_id)
    if name is None:
        raise SchemaError(f"no vendored schema has $id {schema_id!r}")
    stem = name.removesuffix(".json")
    path = resources.files("llmctl").joinpath(f"{SCHEMA_DIR}/{stem}.schema.json")
    schema = json.loads(path.read_text(encoding="utf-8"))
    if schema.get("$id") != schema_id:
        raise SchemaError(f"{path} has $id {schema.get('$id')!r}, expected {schema_id!r}")
    return schema


def validate(instance: object, schema: dict) -> list[str]:
    """Every way `instance` breaks `schema`, as `<json path>: <reason>` lines."""
    return list(_check(instance, schema, schema, "$"))


def bundle_problems(bundle: Path) -> list[str]:
    """Every schema violation in `bundle`'s root `plugin.json` and `mcp.json`.

    A file the packer did not write (no MCP servers, no `mcp.json`) is not a
    problem; one that exists is checked against the schema for its name, so a
    wrong `$schema` URL is reported by the schema's own `const`.
    """
    problems = []
    for schema_id, name in FILES.items():
        path = bundle / name
        if not path.is_file():
            continue
        instance = json.loads(path.read_text(encoding="utf-8"))
        problems += [f"{name} {line}" for line in validate(instance, schema_for(schema_id))]
    return problems


def _resolve(ref: str, root: dict) -> dict:
    if not ref.startswith("#/"):
        raise SchemaError(f"only local $ref is implemented, not {ref!r}")
    node: object = root
    for part in ref[2:].split("/"):
        if not isinstance(node, dict) or part not in node:
            raise SchemaError(f"$ref {ref!r} does not resolve")
        node = node[part]
    if not isinstance(node, dict):
        raise SchemaError(f"$ref {ref!r} does not name a schema")
    return node


def _is_type(instance: object, name: str) -> bool:
    if name == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if name == "number":
        return isinstance(instance, int | float) and not isinstance(instance, bool)
    expected = _TYPES.get(name)
    if expected is None:
        raise SchemaError(f"unknown type {name!r}")
    if expected is not bool and isinstance(instance, bool):
        return False
    return isinstance(instance, expected)


def _check(instance: object, schema: dict, root: dict, where: str) -> Iterator[str]:
    """One branch per keyword, in the order the schemas list them."""
    unknown = set(schema) - _ANNOTATIONS - _KEYWORDS
    if unknown:
        raise SchemaError(f"keyword(s) not implemented: {', '.join(sorted(unknown))}")
    if "$ref" in schema:
        yield from _check(instance, _resolve(schema["$ref"], root), root, where)
    if "type" in schema and not _is_type(instance, schema["type"]):
        yield f"{where}: expected {schema['type']}, got {type(instance).__name__}"
        return
    if "const" in schema and instance != schema["const"]:
        yield f"{where}: must be {schema['const']!r}, is {instance!r}"
    if "enum" in schema and instance not in schema["enum"]:
        yield f"{where}: must be one of {schema['enum']!r}, is {instance!r}"
    if "not" in schema and not list(_check(instance, schema["not"], root, where)):
        yield f"{where}: matches a schema it must not"
    if "oneOf" in schema:
        passing = [s for s in schema["oneOf"] if not list(_check(instance, s, root, where))]
        if len(passing) != 1:
            yield f"{where}: matches {len(passing)} of the oneOf alternatives, not exactly 1"
    if isinstance(instance, str):
        yield from _check_string(instance, schema, where)
    if isinstance(instance, list) and "items" in schema:
        for index, item in enumerate(instance):
            yield from _check(item, schema["items"], root, f"{where}[{index}]")
    if isinstance(instance, dict):
        yield from _check_object(instance, schema, root, where)


def _check_string(instance: str, schema: dict, where: str) -> Iterator[str]:
    if "minLength" in schema and len(instance) < schema["minLength"]:
        yield f"{where}: shorter than {schema['minLength']}"
    if "maxLength" in schema and len(instance) > schema["maxLength"]:
        yield f"{where}: longer than {schema['maxLength']}"
    # JSON Schema patterns are unanchored, hence search, not match.
    if "pattern" in schema and not re.search(schema["pattern"], instance):
        yield f"{where}: {instance!r} does not match {schema['pattern']!r}"


def _check_object(instance: dict, schema: dict, root: dict, where: str) -> Iterator[str]:
    for key in schema.get("required", []):
        if key not in instance:
            yield f"{where}: missing required {key!r}"
    properties = schema.get("properties", {})
    extra = schema.get("additionalProperties", True)
    for key, value in instance.items():
        if "propertyNames" in schema:
            for line in _check(key, schema["propertyNames"], root, where):
                yield f"{line} (property name {key!r})"
        if key in properties:
            yield from _check(value, properties[key], root, f"{where}.{key}")
        elif extra is False:
            yield f"{where}: unexpected property {key!r}"
        elif isinstance(extra, dict):
            yield from _check(value, extra, root, f"{where}.{key}")


_KEYWORDS: Final = frozenset(
    {
        "$ref",
        "type",
        "const",
        "enum",
        "not",
        "oneOf",
        "minLength",
        "maxLength",
        "pattern",
        "items",
        "required",
        "properties",
        "additionalProperties",
        "propertyNames",
    }
)
