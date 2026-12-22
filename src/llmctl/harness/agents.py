"""Agents in a bundle, written once per harness: Copilot agents, Codex roles, Claude tool names."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from llmctl.agents import render as agent_render
from llmctl.agents import source as agent_source
from llmctl.core.cli_options import Log
from llmctl.core.errors import LayoutError
from llmctl.core.markdown_links import write_relinked_copy

from .mcp import McpServerOwners
from .names import CODEX_NAMESPACE, COPILOT_NAMESPACE

__all__ = [
    "AgentFile",
    "AgentTarget",
    "read_agents",
    "rewrite_claude_agent_tool_names",
    "write_agent_copies",
    "write_codex_agents",
    "write_copilot_agents",
]


@dataclass(frozen=True, slots=True)
class AgentFile:
    """One agent file in a bundle's `agents/`, parsed."""

    path: Path
    agent: agent_source.Agent

    @property
    def label(self) -> str:
        """`<bundle>: <file>`, which an error about the file starts with."""
        return f"{self.path.parent.parent.name}: {self.path.name}"


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentTarget:
    """Where one harness's copy of each agent goes, and how it is made."""

    directory: Path
    suffix: str
    render: Callable[[agent_source.Agent], agent_render.Rendered]
    rewrites_links: bool  # a Markdown copy; its relative links are rewritten for the new place


def read_agents(source_dir: Path) -> list[AgentFile]:
    """Every agent in a bundle's `agents/`, parsed once, in the order copies are written.

    Two files whose names reduce to one stem (`a.md`, `a.agent.md`) are refused:
    every copy is named by the stem, so one would overwrite the other.
    """
    if not source_dir.is_dir():
        return []
    found: list[AgentFile] = []
    by_stem: dict[str, Path] = {}
    for path in sorted(source_dir.glob("*.md")):
        stem = agent_source.agent_stem(path)
        if (other := by_stem.setdefault(stem, path)) != path:
            raise LayoutError(
                f"{source_dir.parent.name}: {other.name} and {path.name} are both agent "
                f"{stem!r}, and every harness names its copy by that; rename one"
            )
        try:
            agent = agent_source.parse_agent(path.read_text(encoding="utf-8"), stem=stem)
        except agent_source.RenderError as error:
            raise LayoutError(f"{source_dir.parent.name}: {path.name}: {error}") from error
        found.append(AgentFile(path, agent))
    return found


def write_agent_copies(
    agents: Sequence[AgentFile], target: AgentTarget, *, log: Log = print
) -> None:
    """Write one harness's copy of every agent, logging the files and what it cannot express."""
    if not agents:
        return
    target.directory.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for source in agents:
        try:
            rendered = target.render(source.agent)
        except agent_source.RenderError as error:
            raise LayoutError(f"{source.label}: {error}") from error
        for warning in rendered.warnings:
            log(f"       warning: {source.agent.stem}: {warning}")
        name = f"{source.agent.stem}{target.suffix}"
        write_relinked_copy(
            rendered.text,
            source_dir=source.path.parent,
            target=target.directory / name,
            rewrites_links=target.rewrites_links,
        )
        names.append(name)
    log(f"       {target.directory.parent.name}/{target.directory.name}: {', '.join(names)}")


def rewrite_claude_agent_tool_names(
    agents: Sequence[AgentFile], owners: McpServerOwners, *, log: Log = print
) -> None:
    """Add Claude Code's plugin name for each bundled MCP tool to APM's agent files, in place."""
    rewritten: list[str] = []
    for source in agents:
        try:
            rendered = agent_render.render_claude(
                source.agent, plugin_id_by_server=owners.plugin_id_by_server
            )
        except agent_source.RenderError as error:
            raise LayoutError(f"{source.label}: {error}") from error
        if rendered.text != source.agent.source:
            source.path.write_text(rendered.text, encoding="utf-8", newline="")
            rewritten.append(source.path.name)
    if rewritten:
        log(f"       agents: Claude plugin MCP tool names added to {', '.join(rewritten)}")


def write_copilot_agents(
    bundle_dir: Path, agents: Sequence[AgentFile], owners: McpServerOwners, *, log: Log = print
) -> None:
    """Write the Copilot copy of every packed agent."""
    target = AgentTarget(
        directory=bundle_dir / COPILOT_NAMESPACE / "agents",
        suffix=".agent.md",
        render=lambda agent: agent_render.render_copilot(agent, mcp_servers=owners.server_names),
        rewrites_links=True,
    )
    write_agent_copies(agents, target, log=log)


def write_codex_agents(
    bundle_dir: Path, agents: Sequence[AgentFile], owners: McpServerOwners, *, log: Log = print
) -> None:
    """Write each agent as a Codex role file.

    `com.openai/` is the Agent Plugins client-extension directory for Codex's
    namespace (Codex already reads `extensions.com.openai` from the manifest).
    Codex does not read agents from a plugin yet; the role files written to
    `com.openai/agents/` are there for when it does. Until then a user copies
    them into `.codex/agents/`.
    """
    target = AgentTarget(
        directory=bundle_dir / CODEX_NAMESPACE / "agents",
        suffix=".toml",
        render=lambda agent: agent_render.render_codex(
            agent, plugin_id_by_server=owners.plugin_id_by_server
        ),
        rewrites_links=False,
    )
    write_agent_copies(agents, target, log=log)
