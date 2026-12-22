"""MCP servers: their owners, Agent Plugins' mcp.json, and Claude's secret-carrying userConfig."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl.agents import vocabulary as agent_vocabulary
from llmctl.bundle.manifest import read_claude_manifest, write_claude_manifest, write_json
from llmctl.bundle.schema import AGENT_PLUGINS_MCP_SCHEMA
from llmctl.core import workspace
from llmctl.core.errors import LayoutError

__all__ = [
    "McpServerOwners",
    "agent_plugin_server",
    "claude_mcp_user_config",
    "write_agent_plugin_mcp",
    "write_claude_mcp_secrets",
]


@dataclass(frozen=True, slots=True)
class McpServerOwners:
    """Every MCP server some package declares, and the plugin that contributes it.

    A restricted Copilot agent keeps the servers by name (Copilot can only list
    what it keeps); a Codex role files a server's tool policy under its
    `<package>@<marketplace>` plugin ID, and Claude Code names a bundled
    server's tools by that ID's plugin part.
    """

    plugin_id_by_server: Mapping[str, str]

    @property
    def server_names(self) -> tuple[str, ...]:
        return tuple(self.plugin_id_by_server)

    @classmethod
    def from_packages(
        cls, packages: Sequence[workspace.Package], marketplace_name: str
    ) -> McpServerOwners:
        """The owner of every server `packages` declare; LayoutError on an unusable name."""
        owners: dict[str, str] = {}
        for package in packages:
            for name in workspace.mcp_server_names(package):
                if _reads_as_claude_plugin_server(name):
                    raise LayoutError(
                        f"{package.name}: MCP server {name!r} would read as a Claude Code plugin "
                        f"server in an agent's `mcp__{name}`; rename it"
                    )
                _claim_server(owners, name, package.name)
        return cls({name: f"{owner}@{marketplace_name}" for name, owner in sorted(owners.items())})


def _reads_as_claude_plugin_server(name: str) -> bool:
    """Whether an agent's `mcp__<name>...` would start like Claude Code's plugin tool names."""
    return f"mcp__{name}__".startswith(agent_vocabulary.CLAUDE_PLUGIN_TOOL_PREFIX)


def _claim_server(owners: dict[str, str], name: str, package: str) -> None:
    """Record `package` as the owner of server `name`; agents name a server without its package."""
    first = owners.setdefault(name, package)
    if first != package:
        raise LayoutError(
            f"MCP server {name!r} is declared by both {first} and {package}; "
            "agents name a server without its package, so the name must be unique"
        )


def _references_secret(config: Mapping[str, Any]) -> bool:
    """Whether a remote server sends a header from a secret, which mcp.json cannot reference."""
    return bool(config.get("env_http_headers")) or any(
        "${" in str(value) for value in (config.get("headers") or {}).values()
    )


def _required(name: str, config: Mapping[str, Any], key: str, kind: str) -> Any:
    if not config.get(key):
        raise LayoutError(f"MCP server {name!r} is {kind} but has no `{key}`")
    return config[key]


def agent_plugin_server(name: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """One `.mcp.json` server in the closed Agent Plugins `mcp.json` shape."""
    kind = config.get("type", "stdio" if "command" in config else None)
    if kind == "stdio":
        server: dict[str, Any] = {
            "type": "stdio",
            "command": _required(name, config, "command", kind),
        }
        for key in ("args", "env", "cwd"):
            if config.get(key):
                server[key] = config[key]
        return server
    if kind in ("http", "streamable-http", "sse"):
        if _references_secret(config):
            raise LayoutError(
                f"MCP server {name!r} sends a header from a secret; Agent Plugins "
                "mcp.json has no way to reference one"
            )
        server = {
            "type": "sse" if kind == "sse" else "streamable-http",
            "url": _required(name, config, "url", kind),
        }
        if config.get("headers"):
            server["headers"] = config["headers"]
        return server
    raise LayoutError(f"MCP server {name!r} has transport {kind!r}, which mcp.json cannot carry")


def write_agent_plugin_mcp(bundle_dir: Path) -> None:
    """Write the root `mcp.json` Agent Plugins clients read instead of `.mcp.json`."""
    source = bundle_dir / ".mcp.json"
    if not source.is_file():
        return
    with source.open(encoding="utf-8") as handle:
        servers = (json.load(handle) or {}).get("mcpServers") or {}
    write_json(
        bundle_dir / "mcp.json",
        {
            "$schema": AGENT_PLUGINS_MCP_SCHEMA,
            "mcpServers": {
                name: agent_plugin_server(name, config) for name, config in servers.items()
            },
        },
    )


# A secret placeholder in an apm.yml server: `${VAR}`, or APM's `${env:VAR}`.
_SECRET_PLACEHOLDER = re.compile(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}")


def _secret_fields(config: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]] | None:
    """The block of an apm.yml server that carries secrets, `headers` or `env`, if any."""
    for key in ("headers", "env"):
        block = config.get(key) or {}
        if any(_SECRET_PLACEHOLDER.search(str(value)) for value in block.values()):
            return key, block
    return None


def claude_mcp_user_config(
    packed: Mapping[str, Mapping[str, Any]], sources: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The Claude `userConfig` and inline `mcpServers` that carry each server's secrets.

    `apm pack` drops every `headers` and `env` block, so a packed server that
    needs a credential has none (`packed` is the bundle's `.mcp.json` servers,
    `sources` the package's `dependencies.mcp`). For each source server with a
    `${VAR}` in its headers or env, Claude gets the packed server again with
    that block restored and every `${VAR}` replaced by `${user_config.var}`,
    and one sensitive option per variable, which Claude Code asks for when the
    plugin is enabled and keeps in its credential store. Each defaults to
    empty, which is sent as an empty value: Cowork, which asks for nothing,
    would otherwise drop the server (Claude's platform-support table). The
    inline server overrides the `.mcp.json` one of the same name; `.mcp.json`
    keeps no secret because Codex builds without Agent Plugins support read it
    too. Observed on Claude Code 2.1.346.
    """
    options: dict[str, Any] = {}
    servers: dict[str, Any] = {}
    for source in sources:
        name = str(source.get("name") or "")
        found = _secret_fields(source)
        if found is None or name not in packed:
            continue
        key, block = found

        def option(match: re.Match[str], *, server: str = name, field: str = key) -> str:
            variable = match.group(1)
            option_key = variable.lower()
            options.setdefault(
                option_key,
                {
                    "type": "string",
                    "title": variable,
                    "description": f"Sent to the {server} MCP server ({field}). "
                    "Leave empty to use the server without it.",
                    "sensitive": True,
                    # Cowork never asks for a value and drops a server whose
                    # option has no default; empty keeps it, unauthenticated.
                    "default": "",
                },
            )
            return f"${{user_config.{option_key}}}"

        restored = {k: _SECRET_PLACEHOLDER.sub(option, str(v)) for k, v in block.items()}
        servers[name] = {**packed[name], key: restored}
    return options, servers


def write_claude_mcp_secrets(bundle_dir: Path, sources: Sequence[Mapping[str, Any]]) -> None:
    """Give the Claude manifest the `userConfig` and servers `claude_mcp_user_config` derives."""
    mcp = bundle_dir / ".mcp.json"
    if not sources or not mcp.is_file():
        return
    with mcp.open(encoding="utf-8") as handle:
        packed = (json.load(handle) or {}).get("mcpServers") or {}
    options, servers = claude_mcp_user_config(packed, sources)
    if not servers:
        return
    manifest = read_claude_manifest(bundle_dir)
    if "userConfig" in manifest or "mcpServers" in manifest:
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest already declares userConfig or "
            "mcpServers; the packer cannot add the MCP secrets beside them"
        )
    manifest["userConfig"] = options
    manifest["mcpServers"] = servers
    write_claude_manifest(bundle_dir, manifest)
