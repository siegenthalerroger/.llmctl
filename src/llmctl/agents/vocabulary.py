"""The names and values each harness accepts in an agent file.

One `*.agent.md` reaches every harness, but its model, effort and tool
restriction are spelled differently on each. These tables are what the parser
(`agent_source`), the renderers (`agent_render`) and the frontmatter gate
(`agent_lint`) all read, so none of them can disagree about a value.

Every "observed" below was established by running the harness, not from its
documentation alone: Claude Code 2.1.332 and 2.1.337, Copilot CLI 1.0.117,
Codex 0.172.0, Pi 1.7.0 with pi-subagents 0.90.0. The meta-steering skill's
deploy matrix (frontmatter-deploy.md) records the runs.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal, TypeAlias

__all__ = [
    "CLAUDE_MODEL",
    "CLAUDE_PLUGIN_TOOL_PREFIX",
    "CLAUDE_TOOLS",
    "COPILOT_GITHUB_MCP",
    "COPILOT_GROUPS",
    "COPILOT_IGNORED_KEY_REPLACEMENTS",
    "COPILOT_KEEP",
    "EFFORTS",
    "HARNESS_KEYS",
    "MCP_TOOL_NAME",
    "MODEL_ID",
    "ClaudeTool",
    "Harness",
    "HarnessKeys",
]

Harness: TypeAlias = Literal["claude", "copilot", "pi", "codex"]


@dataclass(frozen=True, slots=True, kw_only=True)
class HarnessKeys:
    """How one harness's copy spells the settings that differ per harness."""

    model_source: str | None  # the source key its model comes from; None: the session's
    effort_key: str  # the key its copy carries the effort level under
    efforts: tuple[str, ...]  # the levels it accepts


# Copilot's and Pi's effort levels are their CLIs' closed lists. Codex takes any
# level the model advertises; this is the union over its bundled catalogue, and
# meta-update-models checks the chosen model's own list. Pi model IDs depend on
# the provider the user signed into, so a Pi copy has no model.
HARNESS_KEYS: Final[Mapping[Harness, HarnessKeys]] = {
    "claude": HarnessKeys(
        model_source="model",
        effort_key="effort",
        efforts=("low", "medium", "high", "xhigh", "max"),
    ),
    "copilot": HarnessKeys(
        model_source="metadata.models.copilot",
        effort_key="reasoning-effort",
        efforts=("none", "minimal", "low", "medium", "high", "xhigh", "max"),
    ),
    "pi": HarnessKeys(
        model_source=None,
        effort_key="thinking",
        efforts=("off", "minimal", "low", "medium", "high", "xhigh", "max"),
    ),
    "codex": HarnessKeys(
        model_source="metadata.models.codex",
        effort_key="model_reasoning_effort",
        efforts=("low", "medium", "high", "xhigh", "max", "ultra"),
    ),
}

EFFORTS: Final[Mapping[Harness, tuple[str, ...]]] = {
    harness: keys.efforts for harness, keys in HARNESS_KEYS.items()
}

# What Claude Code accepts in a subagent's `model`. Anything else -- a Copilot
# `claude-sonnet-5.5`, an OpenAI slug -- is sent to the API as written and the
# subagent fails with model_not_found; there is no fallback (observed). Copilot
# reads the same key, so the source keeps the Claude value.
CLAUDE_MODEL: Final = re.compile(
    r"^(?:sonnet|opus|haiku|fable|inherit|claude-[a-z0-9]+(?:-[a-z0-9]+)*)(?:\[1m\])?$"
)

# A Copilot or Codex model identifier: no display names, so no spaces and no
# "(copilot)" suffix.
MODEL_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._/:-]*$")


@dataclass(frozen=True, slots=True)
class ClaudeTool:
    """What one Claude Code tool is on the other harnesses."""

    copilot_group: str  # the Copilot alias group that covers it
    pi_tools: tuple[str, ...]  # pi-subagents' names for it; () when Pi has none
    listable: bool = True  # Copilot aliases it, so a source's `tools:` may name it


# The Copilot groups and their Claude aliases are Copilot's documented table.
# `Agent` is Claude's current name for `Task` and is not in that table: a source
# may deny it (translated here) but not list it (Copilot would ignore it).
CLAUDE_TOOLS: Final[Mapping[str, ClaudeTool]] = {
    "Read": ClaudeTool("read", ("read",)),
    "NotebookRead": ClaudeTool("read", ()),
    "Edit": ClaudeTool("edit", ("edit",)),
    "MultiEdit": ClaudeTool("edit", ("edit",)),
    "Write": ClaudeTool("edit", ("write",)),
    "NotebookEdit": ClaudeTool("edit", ()),
    "Grep": ClaudeTool("search", ("grep",)),
    "Glob": ClaudeTool("search", ("find",)),
    "Bash": ClaudeTool("execute", ("bash",)),
    "WebFetch": ClaudeTool("web", ("fetch_content",)),
    "WebSearch": ClaudeTool("web", ("web_search",)),
    "TodoWrite": ClaudeTool("todo", ()),
    "Task": ClaudeTool("agent", ("subagent",)),
    "Agent": ClaudeTool("agent", ("subagent",), listable=False),
}

COPILOT_GROUPS: Final = ("read", "search", "edit", "execute", "web", "todo", "agent")

# Keys Copilot CLI logs as "unknown field ignored" -> the key to write instead.
# reasoningEffort and modelPolicy are documented spellings the CLI does not
# read; models belongs under metadata.models.copilot, which the packer renders
# as Copilot's model list.
COPILOT_IGNORED_KEY_REPLACEMENTS: Final[Mapping[str, str]] = {
    "models": "metadata.models.copilot",
    "reasoningEffort": "reasoning-effort",
    "modelPolicy": "model-policy",
}

# Keys the Copilot copy keeps verbatim. Everything else is Claude's, VS Code's
# (no longer a target) or this repository's.
COPILOT_KEEP: Final = (
    "name",
    "description",
    "include-custom-instructions",
    "infer",
    "user-invocable",
    "disable-model-invocation",
    "mcp-servers",
    "model-policy",
)

# Copilot's built-in GitHub server, present in every session.
COPILOT_GITHUB_MCP: Final = "github-mcp-server"

# `mcp__<server>`, `mcp__<server>__*` or `mcp__<server>__<tool>`, with the
# server named as its package's `dependencies.mcp` declares it. The first `__`
# after the prefix ends the server name.
MCP_TOOL_NAME: Final = re.compile(
    r"^mcp__(?P<server>[A-Za-z0-9._-]+?)(?:__(?P<tool>[A-Za-z0-9._*-]+))?$"
)

# Claude Code names a plugin's MCP server `plugin:<plugin>:<server>`, so its
# tools are `mcp__plugin_<plugin>_<server>__<tool>`, every character outside
# [A-Za-z0-9_-] written as `_`; only that name restricts them (observed). The
# source writes `mcp__<server>`, the server's name when it is installed through
# `apm install`, and the packer adds the plugin name to the bundle's Claude copy
# (`render_claude`). No other harness has these names.
CLAUDE_PLUGIN_TOOL_PREFIX: Final = "mcp__plugin_"
