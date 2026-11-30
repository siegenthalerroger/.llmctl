"""Render one agent source file into the copies Copilot CLI and Pi read.

One `*.agent.md` reaches every harness, and three of its keys mean different
things to each: `model` (a Claude alias, a Copilot model list, a Pi
`provider/model`), the tool restriction (Claude tool names, Copilot alias
groups, Pi tool names) and the effort level (`effort`, `reasoning-effort`,
`thinking`). APM copies the file verbatim and has declined to translate it
(microsoft/apm#3324, #2483), so the packer writes a per-harness copy into the
bundle and points only that harness's manifest at it.

Everything here is pure: text in, text out. The packer owns the files.

Which key does what on which harness was established by running each one, not
from documentation alone -- see the deploy matrix in the meta-steering skill.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

__all__ = [
    "CLAUDE_EFFORTS",
    "CLAUDE_MODEL",
    "CLAUDE_TO_COPILOT",
    "CLAUDE_TO_PI",
    "COPILOT_ALIASED",
    "COPILOT_EFFORTS",
    "COPILOT_IGNORED",
    "COPILOT_MODEL_ID",
    "Agent",
    "RenderError",
    "copilot_models",
    "denied_tools",
    "parse_agent",
    "relink",
    "render_copilot",
    "render_pi",
    "tool_names",
]


class RenderError(Exception):
    """A source agent that cannot be rendered faithfully for some harness."""


# --- Vocabulary ------------------------------------------------------------

# What Claude Code accepts in a subagent's `model`. Anything else -- a Copilot
# `claude-sonnet-5.5`, an OpenAI slug -- is sent to the API as written and the
# subagent fails with model_not_found; there is no fallback (observed on
# 2.1.332). Copilot reads the same key, so the source keeps the Claude value.
CLAUDE_MODEL: Final = re.compile(
    r"^(?:sonnet|opus|haiku|fable|inherit|claude-[a-z0-9]+(?:-[a-z0-9]+)*)(?:\[1m\])?$"
)

# A Copilot model identifier as `model:` takes it: no display names, so no
# spaces and no "(copilot)" suffix. Dotted versions are what tells it apart
# from a Claude ID.
COPILOT_MODEL_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._/:-]*$")

CLAUDE_EFFORTS: Final = ("low", "medium", "high", "xhigh", "max")
COPILOT_EFFORTS: Final = ("none", "minimal", "low", "medium", "high", "xhigh", "max")

# Claude tool name -> the Copilot alias group that covers it. The groups and
# their Claude aliases are Copilot's documented table; `Agent` is Claude's
# current name for `Task` and is not in that table, so a source may deny it
# (translated here) but may not list it in `tools:` (Copilot would ignore it).
CLAUDE_TO_COPILOT: Final[Mapping[str, str]] = {
    "Read": "read",
    "NotebookRead": "read",
    "Edit": "edit",
    "MultiEdit": "edit",
    "Write": "edit",
    "NotebookEdit": "edit",
    "Grep": "search",
    "Glob": "search",
    "Bash": "execute",
    "WebFetch": "web",
    "WebSearch": "web",
    "TodoWrite": "todo",
    "Task": "agent",
    "Agent": "agent",
}
COPILOT_ALIASED: Final = frozenset(CLAUDE_TO_COPILOT) - {"Agent"}
COPILOT_GROUPS: Final = ("read", "search", "edit", "execute", "web", "todo", "agent")

# Claude tool name -> the Pi tool names pi-subagents uses for the same thing.
CLAUDE_TO_PI: Final[Mapping[str, tuple[str, ...]]] = {
    "Read": ("read",),
    "NotebookRead": (),
    "Edit": ("edit",),
    "MultiEdit": ("edit",),
    "Write": ("write",),
    "NotebookEdit": (),
    "Grep": ("grep",),
    "Glob": ("find",),
    "Bash": ("bash",),
    "WebFetch": ("fetch_content",),
    "WebSearch": ("web_search",),
    "TodoWrite": (),
    "Task": ("subagent",),
    "Agent": ("subagent",),
}

# Copilot CLI logs these as "unknown field ignored": the documented spelling
# and the one the CLI reads differ.
COPILOT_IGNORED: Final[Mapping[str, str]] = {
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
)

# Copilot's built-in GitHub server, present in every session.
COPILOT_GITHUB_MCP: Final = "github-mcp-server"

_MCP_SERVER: Final = re.compile(r"^mcp__([A-Za-z0-9_.-]+?)(?:__\*)?$")
_MCP_TOOL: Final = re.compile(r"^mcp__[A-Za-z0-9_.-]+__[A-Za-z0-9_.-]+$")
_LINK: Final = re.compile(r"(\]\s*)\(([^)\s]+)\)")
_FENCE: Final = re.compile(r"^---[ \t]*$", re.MULTILINE)


# --- Parsing ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Agent:
    """One agent source: its file stem, parsed frontmatter and verbatim body."""

    stem: str
    meta: Mapping[str, object]
    body: str


def parse_agent(text: str, *, stem: str) -> Agent:
    """Split an agent file into frontmatter and body; the body is kept byte-exact."""
    if not text.startswith("---"):
        raise RenderError(f"{stem}: no frontmatter")
    fences = _FENCE.finditer(text)
    opening, closing = next(fences, None), next(fences, None)
    if opening is None or closing is None or opening.start() != 0:
        raise RenderError(f"{stem}: frontmatter is not closed")
    raw = text[opening.end() : closing.start()]
    body = text[closing.end() :].removeprefix("\n")
    try:
        meta = YAML(typ="safe").load(raw) or {}
    except YAMLError as error:
        raise RenderError(f"{stem}: frontmatter is not valid YAML: {error}") from error
    if not isinstance(meta, dict):
        raise RenderError(f"{stem}: frontmatter is not a mapping")
    return Agent(stem=stem, meta=meta, body=body)


def tool_names(value: object) -> list[str]:
    """A tool list as Claude accepts it: a YAML list or a comma-separated string."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        return [str(part).strip() for part in value if str(part).strip()]
    raise RenderError(f"tool list must be a string or a list, not {type(value).__name__}")


def copilot_models(meta: Mapping[str, object]) -> list[str]:
    """`metadata.models.copilot`, the resolved Copilot model list, or []."""
    metadata = meta.get("metadata")
    models = metadata.get("models") if isinstance(metadata, dict) else None
    value = models.get("copilot") if isinstance(models, dict) else None
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RenderError("`metadata.models.copilot` must be a list of model IDs")
    return list(value)


def denied_tools(meta: Mapping[str, object]) -> tuple[set[str], set[str]]:
    """(Claude tool names, whole MCP servers) that `disallowedTools` removes."""
    tools: set[str] = set()
    servers: set[str] = set()
    for name in tool_names(meta.get("disallowedTools")):
        if name in CLAUDE_TO_COPILOT:
            tools.add(name)
        elif _MCP_TOOL.match(name) and not name.endswith("__*"):
            raise RenderError(
                f"`disallowedTools` denies the single MCP tool {name!r}; Copilot and "
                "Pi can only restrict a whole server -- deny `mcp__<server>` instead"
            )
        elif match := _MCP_SERVER.match(name):
            servers.add(match.group(1))
        else:
            raise RenderError(f"`disallowedTools` names {name!r}, which has no mapping")
    return tools, servers


def _allowed_tools(meta: Mapping[str, object]) -> list[str]:
    names = tool_names(meta.get("tools"))
    foreign = [name for name in names if name not in COPILOT_ALIASED]
    if foreign:
        raise RenderError(
            "`tools` lists {}, which Copilot does not alias; such a list strips the "
            "agent's tools on one harness or the other".format(", ".join(map(repr, foreign)))
        )
    return names


def _effort(meta: Mapping[str, object]) -> str | None:
    value = meta.get("reasoning-effort", meta.get("effort"))
    return None if value is None else str(value)


# --- Copilot ---------------------------------------------------------------


def copilot_tools(meta: Mapping[str, object], servers: Iterable[str]) -> list[str] | None:
    """The Copilot `tools` list for an agent, or None to leave it unrestricted.

    No `strict-tools-list`: probed on Copilot CLI 1.0.117, a list without it
    already withholds every group it leaves out, and strict mode adds nothing.
    """
    allowed = _allowed_tools(meta)
    denied, denied_servers = denied_tools(meta)
    if not allowed and not denied and not denied_servers:
        return None

    groups = {CLAUDE_TO_COPILOT[name] for name in allowed} if allowed else set(COPILOT_GROUPS)
    groups -= {CLAUDE_TO_COPILOT[name] for name in denied}
    # A Copilot subagent can hand work to another agent; one that may not edit
    # or run commands must not be able to delegate the edit instead. An agent
    # that names its subagents (`agents:`) or allows `Task` is delegating on
    # purpose.
    delegates = bool(meta.get("agents")) or "agent" in {CLAUDE_TO_COPILOT[n] for n in allowed}
    if not {"edit", "execute"} <= groups and not delegates:
        groups.discard("agent")

    result = [group for group in COPILOT_GROUPS if group in groups]
    if allowed:
        return result
    mcp = sorted({*servers, COPILOT_GITHUB_MCP} - denied_servers)
    return result + [f"{server}/*" for server in mcp]


def render_copilot(agent: Agent, *, servers: Iterable[str]) -> str:
    """The Copilot CLI copy of an agent, frontmatter rewritten, body unchanged."""
    meta = agent.meta
    pairs: list[tuple[str, object]] = [(key, meta[key]) for key in COPILOT_KEEP if key in meta]
    models = copilot_models(meta)
    if models:
        pairs.append(("model", models))
    effort = _effort(meta)
    if effort is not None:
        if effort not in COPILOT_EFFORTS:
            raise RenderError(f"{agent.stem}: effort {effort!r} is not a Copilot level")
        pairs.append(("reasoning-effort", effort))
    tools = copilot_tools(meta, servers)
    if tools is not None:
        pairs.append(("tools", tools))
    return _emit_yaml(pairs) + agent.body


def _emit_yaml(pairs: Sequence[tuple[str, object]]) -> str:
    """Frontmatter with every string JSON-quoted, which is valid YAML as written."""
    lines = ["---"]
    for key, value in pairs:
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, list):
            lines.append(f"{key}:")
            lines.extend(f"  - {json.dumps(str(item), ensure_ascii=False)}" for item in value)
        elif isinstance(value, dict):
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            lines.append(f"{key}: {json.dumps(str(value), ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


# --- Pi --------------------------------------------------------------------


def render_pi(agent: Agent) -> str:
    """The pi-subagents copy of an agent.

    No `model`: Pi model IDs depend on the provider the user is signed into, so
    the agent inherits the session model unless the user sets
    `agentOverrides.<name>.model`. pi-subagents reads frontmatter line by line
    and strips outer quotes without unescaping, hence the string check.
    """
    meta = agent.meta
    pairs: list[tuple[str, str]] = [
        ("name", agent.stem),
        ("description", _pi_string(agent.stem, str(meta.get("description", "")))),
    ]
    effort = _effort(meta)
    if effort is not None:
        pairs.append(("thinking", effort))
    allowed = _allowed_tools(meta)
    if allowed:
        pi_tools = sorted({tool for name in allowed for tool in CLAUDE_TO_PI[name]})
        pairs.append(("tools", ", ".join(pi_tools)))
    denied, _ = denied_tools(meta)
    excluded = sorted({tool for name in denied for tool in CLAUDE_TO_PI[name]})
    if excluded:
        pairs.append(("excludeTools", ", ".join(excluded)))
    skills = tool_names(meta.get("skills"))
    if skills:
        pairs.append(("skills", ", ".join(skills)))
        pairs.append(("inheritSkills", "true"))
    if "include-custom-instructions" in meta:
        inherit = bool(meta["include-custom-instructions"])
        pairs.append(("inheritProjectContext", "true" if inherit else "false"))
    lines = ["---", *(f"{key}: {value}" for key, value in pairs), "---"]
    return "\n".join(lines) + "\n" + agent.body


def _pi_string(stem: str, value: str) -> str:
    if any(char in value for char in '"\\\n'):
        raise RenderError(
            f"{stem}: pi-subagents cannot read a quote, backslash or newline in {value[:40]!r}"
        )
    return f'"{value}"'


# --- Links -----------------------------------------------------------------


def relink(text: str, *, source_dir: Path, target_dir: Path) -> str:
    """Rewrite relative Markdown links so they resolve from `target_dir`.

    A copy one level deeper (`com.github.copilot/commands/`) would otherwise
    point its `../skills/...` links at a directory that does not exist.
    URLs, anchors and absolute paths are left alone.
    """

    def fix(match: re.Match[str]) -> str:
        target = match.group(2)
        if re.match(r"^(?:[a-z][a-z0-9+.-]*:|#|/)", target):
            return match.group(0)
        path, sep, fragment = target.partition("#")
        resolved = os.path.normpath(source_dir / path)
        moved = Path(os.path.relpath(resolved, target_dir)).as_posix()
        return f"{match.group(1)}({moved}{sep}{fragment})"

    return _LINK.sub(fix, text)
