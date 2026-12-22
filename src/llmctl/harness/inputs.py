"""What a bundle's agent copies are rendered against, read at a git ref or from the worktree.

The release planner compares these between a package's last tag and the
snapshot being released, so it reads them through the same functions the
packer renders with (`harness_mcp.McpServerOwners`, `agent_source`).
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from llmctl.agents import source as agent_source
from llmctl.core import workspace, yaml_io
from llmctl.core.errors import LayoutError, WorkspaceError
from llmctl.core.git import files_at

from .mcp import McpServerOwners

__all__ = ["McpServers", "ServerPlugin", "agent_copies_depend_on_servers", "mcp_servers_at"]


class ServerPlugin(NamedTuple):
    """An MCP server some package declares, and the plugin ID a Codex role files it under."""

    server: str
    plugin_id: str


McpServers = frozenset[ServerPlugin]


def _catalogue_at(repo: Path, ref: str | None) -> object:
    """The catalogue as committed at `ref`, or in the worktree when `ref` is None."""
    if ref is None:
        path = repo / workspace.CATALOGUE
        return yaml_io.read_yaml(path) if path.is_file() else None
    found = files_at(repo, ref, workspace.CATALOGUE)
    return yaml_io.yaml_rt().load(found[workspace.CATALOGUE]) if found else None


def mcp_servers_at(repo: Path | str, ref: str | None) -> McpServers:
    """Every MCP server some package declares at `ref` (None: the worktree), with its plugin ID.

    Renaming the marketplace changes the result just as adding a server does.
    """
    repo = Path(repo)
    where = ref or "the worktree"
    try:
        name = workspace.marketplace_name(_catalogue_at(repo, ref))
        owners = McpServerOwners.from_packages(workspace.packages(repo, ref=ref), name)
    except (LayoutError, WorkspaceError) as error:
        raise WorkspaceError(f"at {where}: {error}") from error
    return frozenset(ServerPlugin(*pair) for pair in owners.plugin_id_by_server.items())


def agent_copies_depend_on_servers(repo: Path | str, package: workspace.Package) -> bool:
    """Whether a copy of some agent in `package` names the marketplace's MCP servers.

    Any restricted agent does: a Copilot copy of a denylist-only agent lists
    every server, a Codex role switches off the ones an allowlist leaves out,
    and the Claude copy names each bundled server's plugin. The agents are read
    where `package` was (its `ref`).
    """
    for rel, text in workspace.package_files(repo, package, ".apm/agents/*.md").items():
        try:
            agent = agent_source.parse_agent(text, stem=agent_source.agent_stem(Path(rel)))
        except agent_source.RenderError:
            # Releasing it lets the pack report the error.
            return True
        if agent.restrictions.restricted:
            return True
    return False
