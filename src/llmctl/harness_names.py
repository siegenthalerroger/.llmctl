"""The names a bundle's files are filed under: Agent Plugins schemas and client namespaces."""

from __future__ import annotations

__all__ = [
    "AGENT_PLUGINS_MCP_SCHEMA",
    "AGENT_PLUGINS_SCHEMA",
    "CODEX_NAMESPACE",
    "COPILOT_NAMESPACE",
]

AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
# The Agent Plugins client namespaces: each client's `extensions` key in the
# manifest, and the bundle directory holding its own files.
COPILOT_NAMESPACE = "com.github.copilot"
CODEX_NAMESPACE = "com.openai"
