"""Language servers: Claude's inline lspServers, and Copilot's lsp.json from APM's .lsp.json."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llmctl.bundle.manifest import read_claude_manifest, write_claude_manifest, write_json
from llmctl.core.errors import LayoutError

from .names import COPILOT_NAMESPACE

__all__ = [
    "copilot_lsp_server",
    "write_lsp_servers",
]


def copilot_lsp_server(name: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """One `lsp.json` server in Copilot CLI's shape, from an APM `.lsp.json` entry."""
    for key in ("command", "extensionToLanguage"):
        if not config.get(key):
            raise LayoutError(f"language server {name!r} has no `{key}`")
    server: dict[str, Any] = {
        "command": config["command"],
        "fileExtensions": config["extensionToLanguage"],
    }
    for key in ("args", "env", "initializationOptions"):
        if config.get(key):
            server[key] = config[key]
    return server


def write_lsp_servers(bundle_dir: Path) -> None:
    """Move APM's root `.lsp.json` into the Claude manifest and write Copilot's `lsp.json`.

    Claude Code reads `lspServers` inline from plugin.json, where its validator
    checks every key. Copilot reads only `com.github.copilot/lsp.json` once the
    root plugin.json declares the Agent Plugins schema, and it warns about a root
    `.lsp.json` it cannot read, so the Claude file goes.
    """
    source = bundle_dir / ".lsp.json"
    if not source.is_file():
        return
    with source.open(encoding="utf-8") as handle:
        servers = json.load(handle) or {}
    source.unlink()
    manifest = read_claude_manifest(bundle_dir)
    if "lspServers" in manifest:
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest already declares lspServers; "
            "the packer cannot move APM's .lsp.json beside them"
        )
    manifest["lspServers"] = servers
    write_claude_manifest(bundle_dir, manifest)
    write_json(
        bundle_dir / COPILOT_NAMESPACE / "lsp.json",
        {
            "lspServers": {
                name: copilot_lsp_server(name, config) for name, config in servers.items()
            },
        },
    )
