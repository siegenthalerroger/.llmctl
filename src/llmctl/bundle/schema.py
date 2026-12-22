"""Hold each bundle's Agent Plugins manifest and `mcp.json` to the schema it declares.

Offline, from the copies under `schemas/agent-plugins-1.0.0/`, taken unchanged
from agentplugins/agent-plugins-spec at 60180fb9e381d83ece886cdfd6cc312fb09ed95d
(`schemas/1.0.0/`, Apache-2.0). Their `$id` is the URL the constants below hold
into each file's `$schema`, so a layout that moves to another schema version has
no copy here and fails rather than passing unchecked.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Final

from jsonschema import Draft202012Validator

from llmctl.core.errors import LlmctlError

__all__ = [
    "AGENT_PLUGINS_MCP_SCHEMA",
    "AGENT_PLUGINS_SCHEMA",
    "SchemaError",
    "bundle_problems",
    "schema_for",
    "validate",
]

AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
SCHEMA_DIR: Final = "schemas/agent-plugins-1.0.0"
# The bundle file each schema governs, keyed by the `$id` the file declares.
FILES: Final = {
    AGENT_PLUGINS_SCHEMA: "plugin.json",
    AGENT_PLUGINS_MCP_SCHEMA: "mcp.json",
}


class SchemaError(LlmctlError):
    """No usable vendored schema for a `$schema` URL."""


def schema_for(schema_id: str) -> dict:
    """The vendored schema whose `$id` is `schema_id`, itself checked against 2020-12."""
    name = FILES.get(schema_id)
    if name is None:
        raise SchemaError(f"no vendored schema has $id {schema_id!r}")
    stem = name.removesuffix(".json")
    path = resources.files("llmctl").joinpath(f"{SCHEMA_DIR}/{stem}.schema.json")
    schema = json.loads(path.read_text(encoding="utf-8"))
    if schema.get("$id") != schema_id:
        raise SchemaError(f"{path} has $id {schema.get('$id')!r}, expected {schema_id!r}")
    Draft202012Validator.check_schema(schema)
    return schema


def validate(instance: object, schema: dict) -> list[str]:
    """Every way `instance` breaks `schema`, as `<json path>: <reason>` lines."""
    errors = Draft202012Validator(schema).iter_errors(instance)
    return [f"{error.json_path}: {error.message}" for error in errors]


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
