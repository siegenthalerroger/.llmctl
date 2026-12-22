"""The names a bundle's files are filed under: client namespaces and Codex's role directory."""

from __future__ import annotations

from pathlib import Path

__all__ = [
    "CODEX_NAMESPACE",
    "CODEX_ROLES_DIR",
    "COPILOT_NAMESPACE",
]

# The Agent Plugins client namespaces: each client's `extensions` key in the
# manifest, and the bundle directory holding its own files.
COPILOT_NAMESPACE = "com.github.copilot"
CODEX_NAMESPACE = "com.openai"
# One stable path at the marketplace root, so a refresh is the same command every release.
CODEX_ROLES_DIR = Path("codex") / "agents"
