"""Render one agent source file into the copies Copilot CLI, Pi and Codex read.

One `*.agent.md` reaches every harness, and three of its keys mean different
things to each: `model` (a Claude alias, a Copilot model list, a Pi
`provider/model`, an OpenAI slug), the tool restriction (Claude tool names,
Copilot alias groups, Pi tool names, a Codex sandbox) and the effort level
(`effort`, `reasoning-effort`, `thinking`, `model_reasoning_effort`). APM copies
the file verbatim and has declined to translate it (microsoft/apm#3324,
#2483), so the packer writes a per-harness copy into the bundle and points only
that harness's manifest at it.

Everything here is pure: text in, text out, plus the warnings a pack should
print where a harness cannot express a restriction. The packer owns the files.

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

from . import toml_writer

__all__ = [
    "CLAUDE_EFFORTS",
    "CLAUDE_MODEL",
    "CLAUDE_TO_COPILOT",
    "CLAUDE_TO_PI",
    "COPILOT_ALIASED",
    "COPILOT_EFFORTS",
    "COPILOT_IGNORED",
    "MODEL_ID",
    "Agent",
    "McpRef",
    "RenderError",
    "Rendered",
    "Restrictions",
    "codex_model",
    "codex_sandbox",
    "copilot_models",
    "copilot_tools",
    "parse_agent",
    "pi_warnings",
    "relink",
    "render_codex",
    "render_copilot",
    "render_pi",
    "restrictions",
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

# A Copilot or Codex model identifier: no display names, so no spaces and no
# "(copilot)" suffix.
MODEL_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._/:-]*$")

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

# The Claude tools whose denial makes an agent read-only, which is the one
# restriction Codex can enforce (`sandbox_mode`). It has no per-tool switch
# for the others.
FILE_WRITERS: Final = frozenset({"Edit", "Write"})
CODEX_SANDBOXED: Final = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit"})
CODEX_SANDBOXES: Final = ("read-only", "workspace-write", "danger-full-access")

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

# `mcp__<server>`, `mcp__<server>__*` or `mcp__<server>__<tool>`, with the
# server named as its package's `dependencies.mcp` declares it. The first `__`
# after the prefix ends the server name.
_MCP: Final = re.compile(r"^mcp__(?P<server>[A-Za-z0-9._-]+?)(?:__(?P<tool>[A-Za-z0-9._*-]+))?$")
_PI_UNSAFE: Final = re.compile(r"[^A-Za-z0-9_]")
_LINK: Final = re.compile(r"(\]\s*)\(([^)\s]+)\)")
_FENCE: Final = re.compile(r"^---[ \t]*$", re.MULTILINE)


# --- Parsing ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Agent:
    """One agent source: its file stem, parsed frontmatter and verbatim body."""

    stem: str
    meta: Mapping[str, object]
    body: str


@dataclass(frozen=True, slots=True)
class Rendered:
    """One harness copy, and what it could not carry over."""

    text: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, order=True)
class McpRef:
    """An MCP server, or one tool of it when `tool` is set."""

    server: str
    tool: str | None = None


@dataclass(frozen=True, slots=True)
class Restrictions:
    """An agent's tool restriction in Claude terms: an allowlist, a denylist, or both."""

    allowed: tuple[str, ...] = ()
    allowed_mcp: tuple[McpRef, ...] = ()
    denied: frozenset[str] = frozenset()
    denied_mcp: tuple[McpRef, ...] = ()

    @property
    def allowlist(self) -> bool:
        return bool(self.allowed or self.allowed_mcp)

    @property
    def restricted(self) -> bool:
        return self.allowlist or bool(self.denied or self.denied_mcp)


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


def _mcp_ref(name: str) -> McpRef | None:
    match = _MCP.match(name)
    if not match:
        return None
    tool = match.group("tool")
    return McpRef(match.group("server"), None if tool in (None, "*") else tool)


def restrictions(meta: Mapping[str, object]) -> Restrictions:
    """Parse `tools` and `disallowedTools` into Claude tool names and MCP references.

    `tools` may name only Claude tools Copilot aliases, plus MCP tools: any
    other name means one thing on one harness and nothing on another.
    """
    allowed: list[str] = []
    allowed_mcp: list[McpRef] = []
    for name in tool_names(meta.get("tools")):
        if name in COPILOT_ALIASED:
            allowed.append(name)
        elif ref := _mcp_ref(name):
            allowed_mcp.append(ref)
        else:
            raise RenderError(
                f"`tools` lists {name!r}, which Copilot does not alias; such a list strips "
                "the agent's tools on one harness or the other"
            )
    denied: set[str] = set()
    denied_mcp: list[McpRef] = []
    for name in tool_names(meta.get("disallowedTools")):
        if name in CLAUDE_TO_COPILOT:
            denied.add(name)
        elif ref := _mcp_ref(name):
            denied_mcp.append(ref)
        else:
            raise RenderError(f"`disallowedTools` names {name!r}, which has no mapping")
    return Restrictions(tuple(allowed), tuple(allowed_mcp), frozenset(denied), tuple(denied_mcp))


def copilot_models(meta: Mapping[str, object]) -> list[str]:
    """`metadata.models.copilot`, the resolved Copilot model list, or []."""
    value = _metadata_model(meta, "copilot")
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RenderError("`metadata.models.copilot` must be a list of model IDs")
    return list(value)


def codex_model(meta: Mapping[str, object]) -> str | None:
    """`metadata.models.codex`, one OpenAI slug for the role, or None.

    Never a Claude value: Codex accepts any string here unchecked and would
    send it to OpenAI (observed on 0.172.0).
    """
    value = _metadata_model(meta, "codex")
    if value is None:
        return None
    if not isinstance(value, str) or not MODEL_ID.match(value) or CLAUDE_MODEL.match(value):
        raise RenderError(f"`metadata.models.codex` must be one OpenAI model slug, not {value!r}")
    return value


def codex_sandbox(meta: Mapping[str, object]) -> str | None:
    """The role's `sandbox_mode`: the source's own value, else read-only for a no-write agent.

    An agent writes nothing when it denies both file writers, or when its
    allowlist names neither. Codex cannot take any narrower restriction.
    """
    value = meta.get("sandbox_mode")
    if value is not None:
        if value not in CODEX_SANDBOXES:
            raise RenderError(f"`sandbox_mode` must be one of {', '.join(CODEX_SANDBOXES)}")
        return str(value)
    limits = restrictions(meta)
    if limits.denied >= FILE_WRITERS:
        return "read-only"
    if limits.allowlist and not CODEX_SANDBOXED & set(limits.allowed):
        return "read-only"
    return None


def _metadata_model(meta: Mapping[str, object], harness: str) -> object:
    metadata = meta.get("metadata")
    models = metadata.get("models") if isinstance(metadata, dict) else None
    return models.get(harness) if isinstance(models, dict) else None


def _effort(meta: Mapping[str, object]) -> str | None:
    value = meta.get("reasoning-effort", meta.get("effort"))
    return None if value is None else str(value)


# --- Copilot ---------------------------------------------------------------


def copilot_tools(
    meta: Mapping[str, object], servers: Iterable[str]
) -> tuple[list[str] | None, list[str]]:
    """The Copilot `tools` list for an agent (None to leave it unrestricted), and warnings.

    Copilot has no denylist, so a `disallowedTools` agent gets an allowlist:
    every alias group it keeps plus every MCP server known at pack time. A
    server the user added themselves is therefore missing from a restricted
    agent on Copilot, and a single denied MCP tool can only drop its whole
    server. No `strict-tools-list`: probed on Copilot CLI 1.0.117, a list
    without it already withholds every group it leaves out.
    """
    limits = restrictions(meta)
    if not limits.restricted:
        return None, []
    warnings: list[str] = []
    if limits.allowlist:
        groups = {CLAUDE_TO_COPILOT[name] for name in limits.allowed}
        mcp = set(limits.allowed_mcp)
    else:
        groups = set(COPILOT_GROUPS)
        mcp = {McpRef(server) for server in {*servers, COPILOT_GITHUB_MCP}}
    groups -= {CLAUDE_TO_COPILOT[name] for name in limits.denied}
    # A Copilot subagent can hand work to another agent; one that may not edit
    # or run commands must not be able to delegate the edit instead. An agent
    # that names its subagents (`agents:`) or allows `Task` is delegating on
    # purpose.
    delegates = bool(meta.get("agents")) or "agent" in {
        CLAUDE_TO_COPILOT[n] for n in limits.allowed
    }
    if not {"edit", "execute"} <= groups and not delegates:
        groups.discard("agent")

    for ref in limits.denied_mcp:
        if ref.tool is None:
            mcp = {kept for kept in mcp if kept.server != ref.server}
        elif ref in mcp:
            mcp.discard(ref)
        elif McpRef(ref.server) in mcp:
            mcp.discard(McpRef(ref.server))
            warnings.append(
                f"Copilot cannot deny one MCP tool; `{ref.server}/{ref.tool}` is denied by "
                f"dropping the whole `{ref.server}` server from the agent's allowlist"
            )
    entries = [f"{ref.server}/{ref.tool or '*'}" for ref in sorted(mcp)]
    return [group for group in COPILOT_GROUPS if group in groups] + entries, warnings


def render_copilot(agent: Agent, *, servers: Iterable[str]) -> Rendered:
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
    tools, warnings = copilot_tools(meta, servers)
    if tools is not None:
        pairs.append(("tools", tools))
    return Rendered(_emit_yaml(pairs) + agent.body, _named(agent.stem, warnings))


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


def _named(stem: str, warnings: Iterable[str]) -> tuple[str, ...]:
    return tuple(f"{stem}: {warning}" for warning in warnings)


# --- Pi --------------------------------------------------------------------


def _pi_mcp_name(server: str, tool: str) -> str:
    """The name Pi registers an MCP tool under, which `excludeTools` matches exactly."""
    return f"mcp__{_PI_UNSAFE.sub('_', server)}__{_PI_UNSAFE.sub('_', tool)}"


def pi_warnings(meta: Mapping[str, object]) -> list[str]:
    """What a Pi copy cannot carry: `excludeTools` takes exact names, not a whole server.

    This matters only with pi-mcp-adapter, which hands a subagent without
    `tools` its configured MCP tools; Pi's built-in MCP gives a subagent only
    the tools its `mcp:` selectors name (pi-subagents 0.90.0, observed).
    """
    return [
        f"Pi cannot exclude a whole MCP server; with pi-mcp-adapter, `{ref.server}` "
        "stays available to the agent"
        for ref in restrictions(meta).denied_mcp
        if ref.tool is None
    ]


def render_pi(agent: Agent) -> Rendered:
    """The pi-subagents copy of an agent.

    No `model`: Pi model IDs depend on the provider the user is signed into, so
    the agent inherits the session model unless the user sets
    `agentOverrides.<name>.model`. An MCP allowlist entry is pi-subagents'
    `mcp:server/tool` selector; an MCP denial is the exact name Pi registers.
    pi-subagents reads frontmatter line by line and strips outer quotes
    without unescaping, hence the string check.
    """
    meta = agent.meta
    limits = restrictions(meta)
    pairs: list[tuple[str, str]] = [
        ("name", agent.stem),
        ("description", _pi_string(agent.stem, str(meta.get("description", "")))),
    ]
    effort = _effort(meta)
    if effort is not None:
        pairs.append(("thinking", effort))
    if limits.allowlist:
        denied_servers = {ref.server for ref in limits.denied_mcp if ref.tool is None}
        tools = {tool for name in limits.allowed for tool in CLAUDE_TO_PI[name]}
        tools |= {
            f"mcp:{ref.server}/{ref.tool}" if ref.tool else f"mcp:{ref.server}"
            for ref in limits.allowed_mcp
            if ref.server not in denied_servers
        }
        pairs.append(("tools", ", ".join(sorted(tools))))
    excluded = {tool for name in limits.denied for tool in CLAUDE_TO_PI[name]}
    excluded |= {_pi_mcp_name(ref.server, ref.tool) for ref in limits.denied_mcp if ref.tool}
    if excluded:
        pairs.append(("excludeTools", ", ".join(sorted(excluded))))
    skills = tool_names(meta.get("skills"))
    if skills:
        pairs.append(("skills", ", ".join(skills)))
        pairs.append(("inheritSkills", "true"))
    if "include-custom-instructions" in meta:
        inherit = bool(meta["include-custom-instructions"])
        pairs.append(("inheritProjectContext", "true" if inherit else "false"))
    lines = ["---", *(f"{key}: {value}" for key, value in pairs), "---"]
    text = "\n".join(lines) + "\n" + agent.body
    return Rendered(text, _named(agent.stem, pi_warnings(meta)))


def _pi_string(stem: str, value: str) -> str:
    if any(char in value for char in '"\\\n'):
        raise RenderError(
            f"{stem}: pi-subagents cannot read a quote, backslash or newline in {value[:40]!r}"
        )
    return f'"{value}"'


# --- Codex -----------------------------------------------------------------


def render_codex(agent: Agent, *, plugin_of: Mapping[str, str]) -> Rendered:
    """The Codex role TOML for an agent.

    Codex plugins carry no agents yet (openai/codex#18988), so this copy waits
    in the bundle for that; until then it is what a user copies into
    `.codex/agents/`. Keys are Codex's own (`codex-rs` config schema): the role
    file takes `name`, `description` and any config key, and rejects unknown
    ones. `plugin_of` maps an MCP server to the `<plugin>@<marketplace>` that
    contributes it: a bundled server's tool policy lives under that plugin.
    """
    meta = agent.meta
    limits = restrictions(meta)
    instructions = agent.body.strip()
    if not instructions:
        raise RenderError(
            f"{agent.stem}: Codex requires a non-empty body as developer_instructions"
        )
    role: dict[str, object] = {
        "name": agent.stem,
        "description": str(meta.get("description", "")),
        "developer_instructions": instructions,
    }
    model = codex_model(meta)
    if model:
        role["model"] = model
    effort = _effort(meta)
    if effort is not None:
        role["model_reasoning_effort"] = effort
    warnings: list[str] = []
    lost = set(limits.denied)
    sandbox = codex_sandbox(meta)
    if sandbox is not None:
        role["sandbox_mode"] = sandbox
    if sandbox == "read-only":
        lost -= CODEX_SANDBOXED
    if lost:
        names = ", ".join(sorted(lost))
        warnings.append(f"Codex has no per-tool switch, so the role keeps {names}")
    if limits.allowed:
        warnings.append(
            "Codex cannot limit built-in tools to an allowlist; only the MCP part applies"
        )

    policies = _codex_mcp_policies(limits, plugin_of, warnings)
    if policies:
        role["plugins"] = policies
    return Rendered(toml_writer.dumps(role), _named(agent.stem, warnings))


def _codex_server_policies(
    limits: Restrictions, known: Iterable[str]
) -> dict[str, dict[str, object]]:
    """Each restricted MCP server's Codex policy: `enabled`, `enabled_tools`, `disabled_tools`."""
    disabled: set[str] = set()
    enabled_tools: dict[str, set[str]] = {}
    disabled_tools: dict[str, set[str]] = {}
    if limits.allowlist:
        whole = {ref.server for ref in limits.allowed_mcp if ref.tool is None}
        for ref in limits.allowed_mcp:
            if ref.tool and ref.server not in whole:
                enabled_tools.setdefault(ref.server, set()).add(ref.tool)
        # Claude's allowlist removes every MCP server it does not name.
        disabled |= {
            server for server in known if server not in whole and server not in enabled_tools
        }
    for ref in limits.denied_mcp:
        if ref.tool is None:
            disabled.add(ref.server)
        else:
            disabled_tools.setdefault(ref.server, set()).add(ref.tool)
    policies: dict[str, dict[str, object]] = {}
    for server in sorted({*disabled, *enabled_tools, *disabled_tools}):
        policy: dict[str, object] = {}
        if server in disabled:
            policy["enabled"] = False
        if server in enabled_tools:
            policy["enabled_tools"] = sorted(enabled_tools[server])
        if server in disabled_tools:
            policy["disabled_tools"] = sorted(disabled_tools[server])
        policies[server] = policy
    return policies


def _codex_mcp_policies(
    limits: Restrictions, plugin_of: Mapping[str, str], warnings: list[str]
) -> dict[str, object]:
    """The role's `plugins.<plugin>.mcp_servers.<server>` tables.

    A bundled MCP server is contributed by a plugin, and Codex keeps its tool
    policy under that plugin rather than under a top-level `mcp_servers` entry,
    which would have to define the server's transport.
    """
    by_plugin: dict[str, dict[str, object]] = {}
    for server, policy in _codex_server_policies(limits, plugin_of).items():
        plugin = plugin_of.get(server)
        if plugin is None:
            warnings.append(
                f"MCP server `{server}` is not declared by any package; Codex policy skipped"
            )
            continue
        by_plugin.setdefault(plugin, {})[server] = policy
    return {plugin: {"mcp_servers": servers} for plugin, servers in by_plugin.items()}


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
