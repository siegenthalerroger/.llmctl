"""Render one agent source file into the copies Copilot CLI, Pi and Codex read.

One `*.agent.md` reaches every harness, but three of its settings are spelled
differently on each:

| Harness | `model` written from      | effort key               | tool restriction               |
|---------|---------------------------|--------------------------|--------------------------------|
| Claude  | `model` (an alias)        | `effort`                 | `tools` / `disallowedTools`    |
| Copilot | `metadata.models.copilot` | `reasoning-effort`       | `tools`: groups, `server/tool` |
| Pi      | nothing: session model    | `thinking`               | `tools` / `excludeTools`       |
| Codex   | `metadata.models.codex`   | `model_reasoning_effort` | `sandbox_mode`, MCP policy     |

APM copies the file verbatim and has declined to translate it (microsoft/apm#3324,
#2483), so the packer writes a per-harness copy into the bundle and points only
that harness's manifest at it. The Claude row is the source, which APM ships
as is but for the plugin names of MCP tools (`render_claude`); the other three
each have a section below.

Each harness accessor (`_copilot_models`, `_effort`, `_codex_role_sandbox_mode`,
...) checks the values it reads against that harness's vocabulary and raises
`RenderError`. The frontmatter gate calls `lint`, which runs the renderers
themselves, so the gate and the packer cannot disagree about a value.

Everything here is pure: text in, text out, plus the warnings a pack should
print where a harness cannot express a restriction. The packer owns the files.
Which key does what on which harness was established by running each one, not
from documentation alone -- see the deploy matrix in the meta-steering skill.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Final, Literal, TypeAlias

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from . import toml_writer

__all__ = [
    "CLAUDE_MODEL",
    "CLAUDE_PLUGIN_TOOL_PREFIX",
    "COPILOT_IGNORED_KEY_REPLACEMENTS",
    "EFFORTS",
    "Agent",
    "Harness",
    "McpRef",
    "RenderError",
    "Rendered",
    "Restrictions",
    "agent_stem",
    "copilot_tools",
    "lint",
    "parse_agent",
    "parse_restrictions",
    "render_claude",
    "render_codex",
    "render_copilot",
    "render_pi",
]


class RenderError(Exception):
    """A source agent that cannot be rendered faithfully for some harness."""


# --- Vocabulary ------------------------------------------------------------

Harness: TypeAlias = Literal["claude", "copilot", "pi", "codex"]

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

# The effort levels each harness accepts. Copilot's and Pi's are their CLIs'
# closed lists (Copilot CLI 1.0.117, pi-subagents 0.90.0). Codex takes any
# level the model advertises; this is the union over Codex 0.172.0's bundled
# catalogue, and meta-update-models checks the chosen model's own list.
EFFORTS: Final[Mapping[Harness, tuple[str, ...]]] = {
    "claude": ("low", "medium", "high", "xhigh", "max"),
    "copilot": ("none", "minimal", "low", "medium", "high", "xhigh", "max"),
    "pi": ("off", "minimal", "low", "medium", "high", "xhigh", "max"),
    "codex": ("low", "medium", "high", "xhigh", "max", "ultra"),
}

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
# An empty tuple means Pi has no equivalent tool, so allowing or denying it
# changes nothing on Pi.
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

# A Codex role's only switch for built-in tools is `sandbox_mode`. Denying these
# two renders `read-only`. MultiEdit and NotebookEdit need not be denied as well:
# `read-only` is the stricter outcome, so a source that keeps them loses them on
# Codex, never the reverse, while requiring all four would leave an agent denied
# Edit and Write in `workspace-write`, able to change any file.
CODEX_READ_ONLY_DENIALS: Final = frozenset({"Edit", "Write"})
# Every Claude tool that writes a file. An allowlist naming none of them also
# renders `read-only`, and a `read-only` role needs no warning for denying any
# of them, since that mode covers all of them.
CODEX_FILE_WRITE_TOOLS: Final = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit"})
CODEX_SANDBOX_MODES: Final = ("read-only", "workspace-write", "danger-full-access")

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
_MCP_TOOL_NAME: Final = re.compile(
    r"^mcp__(?P<server>[A-Za-z0-9._-]+?)(?:__(?P<tool>[A-Za-z0-9._*-]+))?$"
)
_PI_NAME_UNSAFE_CHAR: Final = re.compile(r"[^A-Za-z0-9_]")

# Claude Code names a plugin's MCP server `plugin:<plugin>:<server>`, so its
# tools are `mcp__plugin_<plugin>_<server>__<tool>`, every character outside
# [A-Za-z0-9_-] written as `_`; only that name restricts them (2.1.337,
# observed). The source writes `mcp__<server>`, the server's name when it is
# installed through `apm install`, and the packer adds the plugin name to the
# bundle's Claude copy (`render_claude`). No other harness has these names.
CLAUDE_PLUGIN_TOOL_PREFIX: Final = "mcp__plugin_"
_CLAUDE_NAME_UNSAFE_CHAR: Final = re.compile(r"[^A-Za-z0-9_-]")
_FRONTMATTER_FENCE: Final = re.compile(r"^---[ \t]*$", re.MULTILINE)


# --- Parsing ---------------------------------------------------------------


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


@dataclass(frozen=True, slots=True, kw_only=True)
class Restrictions:
    """An agent's tool restriction in Claude terms: an allowlist, a denylist, or both.

    An allowlist is `allowed_builtin_tools` and `allowed_mcp` together: one that
    names only MCP tools still withholds every built-in tool.
    `claude_plugin_tools` are the `mcp__plugin_` names in either list, which
    only Claude Code has and every other renderer skips.
    """

    allowed_builtin_tools: tuple[str, ...] = ()
    allowed_mcp: tuple[McpRef, ...] = ()
    denied_builtin_tools: frozenset[str] = frozenset()
    denied_mcp: tuple[McpRef, ...] = ()
    claude_plugin_tools: tuple[str, ...] = ()

    @property
    def has_allowlist(self) -> bool:
        return bool(self.allowed_builtin_tools or self.allowed_mcp)

    @property
    def restricted(self) -> bool:
        return self.has_allowlist or bool(self.denied_builtin_tools or self.denied_mcp)


@dataclass(frozen=True, slots=True, kw_only=True)
class Agent:
    """One agent source: its file stem, frontmatter, verbatim body and tool restriction.

    Build it with `Agent.from_meta` (or `parse_agent`): the restriction is
    parsed there, once, so the frontmatter gate and every renderer read the
    same interpretation of `tools` and `disallowedTools`.
    """

    stem: str
    meta: Mapping[str, object]
    body: str
    restrictions: Restrictions

    @classmethod
    def from_meta(cls, meta: Mapping[str, object], *, stem: str, body: str) -> Agent:
        """An agent with its restriction parsed from `meta`; RenderError if that fails."""
        return cls(stem=stem, meta=meta, body=body, restrictions=parse_restrictions(meta))


# What an allowlist grants one MCP server: every tool, or only the named ones.
_ALL_TOOLS: Final = "*"
_McpAllowance: TypeAlias = Literal["*"] | frozenset[str]


def _mcp_allowances(refs: Iterable[McpRef]) -> dict[str, _McpAllowance]:
    """Each server once: all its tools if any ref names the whole server, else the named ones."""
    allowances: dict[str, _McpAllowance] = {}
    for ref in refs:
        current = allowances.get(ref.server, frozenset())
        if ref.tool is None or not isinstance(current, frozenset):
            allowances[ref.server] = _ALL_TOOLS
        else:
            allowances[ref.server] = current | {ref.tool}
    return allowances


def agent_stem(path: Path) -> str:
    """The agent's name as every harness copy is named: the file name minus `.agent.md`/`.md`."""
    return path.name.removesuffix(".md").removesuffix(".agent")


def _frontmatter_span(text: str) -> tuple[int, int, int]:
    """Where the YAML between `text`'s two `---` fences starts and ends, and the body starts."""
    if not text.startswith("---"):
        raise RenderError("no frontmatter")
    fences = _FRONTMATTER_FENCE.finditer(text)
    opening, closing = next(fences, None), next(fences, None)
    if opening is None or closing is None or opening.start() != 0:
        raise RenderError("frontmatter is not closed")
    body_start = closing.end() + 1 if text.startswith("\n", closing.end()) else closing.end()
    return opening.end(), closing.start(), body_start


def parse_agent(text: str, *, stem: str) -> Agent:
    """Split an agent file into frontmatter and body; the body is kept byte-exact.

    CRLF line endings are read as LF, so a checkout with `core.autocrlf` parses
    the same. The packer and the frontmatter gate both read agents through
    this, and both name the file in front of the error.
    """
    text = text.replace("\r\n", "\n")
    start, end, body_start = _frontmatter_span(text)
    raw, body = text[start:end], text[body_start:]
    try:
        meta = YAML(typ="safe").load(raw) or {}
    except YAMLError as error:
        raise RenderError(f"frontmatter is not valid YAML: {error}") from error
    if not isinstance(meta, dict):
        raise RenderError("frontmatter is not a YAML mapping")
    return Agent.from_meta(meta, stem=stem, body=body)


def _parse_name_list(value: object, *, field: str) -> list[str]:
    """A list of names as Claude accepts it: a YAML list or a comma-separated string.

    `field` is the frontmatter key the value came from, for the error.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        return [str(part).strip() for part in value if str(part).strip()]
    raise RenderError(f"`{field}` must be a string or a list, not {type(value).__name__}")


def _mcp_ref(name: str) -> McpRef | None:
    match = _MCP_TOOL_NAME.match(name)
    if not match:
        return None
    tool = match.group("tool")
    return McpRef(match.group("server"), None if tool in (None, "*") else tool)


def parse_restrictions(meta: Mapping[str, object]) -> Restrictions:
    """Parse `tools` and `disallowedTools` into Claude tool names and MCP references.

    `tools` may name only Claude tools Copilot aliases, plus MCP tools: any
    other name means one thing on one harness and nothing on another. A
    `tools` key that names nothing is refused rather than read as absent: Claude
    Code refuses to spawn an agent with zero tools, a bare `tools:` fails to load
    on Copilot CLI 1.0.117, and `tools: []` there means no tools (agent-tools.md).
    Claude Code's `mcp__plugin_` names are set aside, and a `tools` naming only
    those is refused too: every other harness would read it as no allowlist.
    """
    allowed: list[str] = []
    allowed_mcp: list[McpRef] = []
    plugin_tools: list[str] = []
    listed = _parse_name_list(meta.get("tools"), field="tools")
    if "tools" in meta and not listed:
        raise RenderError(
            "`tools` is present but names no tool; omit it to keep every tool, or list "
            "the tools the agent may use"
        )
    for name in listed:
        if name.startswith(CLAUDE_PLUGIN_TOOL_PREFIX):
            plugin_tools.append(name)
        elif name in COPILOT_ALIASED:
            allowed.append(name)
        elif ref := _mcp_ref(name):
            allowed_mcp.append(ref)
        else:
            raise RenderError(
                f"`tools` lists {name!r}, which Copilot does not alias; such a list strips "
                "the agent's tools on one harness or the other"
            )
    if listed and not (allowed or allowed_mcp):
        raise RenderError(
            "`tools` names only Claude Code plugin tools (`mcp__plugin_...`), which no other "
            "harness has, so there the agent would keep every tool; name the server as "
            "`mcp__<server>`"
        )
    denied: set[str] = set()
    denied_mcp: list[McpRef] = []
    for name in _parse_name_list(meta.get("disallowedTools"), field="disallowedTools"):
        if name.startswith(CLAUDE_PLUGIN_TOOL_PREFIX):
            plugin_tools.append(name)
        elif name in CLAUDE_TO_COPILOT:
            denied.add(name)
        elif ref := _mcp_ref(name):
            denied_mcp.append(ref)
        else:
            raise RenderError(f"`disallowedTools` names {name!r}, which has no mapping")
    return Restrictions(
        allowed_builtin_tools=tuple(allowed),
        allowed_mcp=tuple(allowed_mcp),
        denied_builtin_tools=frozenset(denied),
        denied_mcp=tuple(denied_mcp),
        claude_plugin_tools=tuple(plugin_tools),
    )


def _metadata_model(meta: Mapping[str, object], harness: Harness) -> object:
    metadata = meta.get("metadata")
    models = metadata.get("models") if isinstance(metadata, dict) else None
    return models.get(harness) if isinstance(models, dict) else None


def _effort(meta: Mapping[str, object], harness: Harness) -> str | None:
    """The effort level for Copilot, Pi and Codex, checked against `harness`'s levels.

    `reasoning-effort` (Copilot's wider scale) when set, else Claude's `effort`:
    one value for all three, so it has to be a level each of them accepts. A
    key present without a value is refused rather than skipped: a bare
    `reasoning-effort:` would otherwise hide `effort` from all three.
    """
    key = "reasoning-effort" if "reasoning-effort" in meta else "effort"
    if key not in meta:
        return None
    value = meta[key]
    if value is None:
        raise RenderError(f"`{key}` is present but empty; give a level or remove the key")
    if str(value) not in EFFORTS[harness]:
        raise RenderError(
            f"effort {value!r} is not a {harness} level ({', '.join(EFFORTS[harness])})"
        )
    return str(value)


# --- Claude ----------------------------------------------------------------


def _claude_plugin_tool_name(name: str, plugin_id_by_server: Mapping[str, str]) -> str | None:
    """Claude Code's name for MCP tool `name` once its server comes from a plugin, else None.

    The plugin is the `<plugin>` part of the `<plugin>@<marketplace>` ID the
    server's package is installed as; a server no package declares has none.
    """
    match = _MCP_TOOL_NAME.match(name)
    if name.startswith(CLAUDE_PLUGIN_TOOL_PREFIX) or not match:
        return None
    plugin_id = plugin_id_by_server.get(match.group("server"))
    if plugin_id is None:
        return None
    plugin = plugin_id.partition("@")[0]
    server = _CLAUDE_NAME_UNSAFE_CHAR.sub("_", f"plugin:{plugin}:{match.group('server')}")
    tool = match.group("tool")
    if tool is None:
        return f"mcp__{server}"
    return f"mcp__{server}__{tool if tool == '*' else _CLAUDE_NAME_UNSAFE_CHAR.sub('_', tool)}"


def render_claude(text: str, *, stem: str, plugin_id_by_server: Mapping[str, str]) -> Rendered:
    """The bundle's Claude Code copy: the source, plus the plugin name of each MCP tool.

    From the marketplace a package's MCP server is a plugin server, and Claude
    Code matches its tools only by `mcp__plugin_<plugin>_<server>...`. That name
    is added beside each `mcp__<server>...` in `tools` and `disallowedTools`, not
    in its place: the other renderers read this copy too and skip it, and
    Claude ignores an entry of either list that matches no tool (2.1.337,
    observed). A file with nothing to add comes back unchanged.
    """
    parse_agent(text, stem=stem)
    normalised = text.replace("\r\n", "\n")
    start, end, _ = _frontmatter_span(normalised)
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    meta = yaml.load(normalised[start:end])
    changed = False
    for key in ("tools", "disallowedTools"):
        value = meta.get(key)
        names = _parse_name_list(value, field=key)
        added = list(
            dict.fromkeys(
                plugin_name
                for name in names
                if (plugin_name := _claude_plugin_tool_name(name, plugin_id_by_server))
                and plugin_name not in names
            )
        )
        if not added:
            continue
        if isinstance(value, str):
            meta[key] = ", ".join([value, *added])
        else:
            value.extend(added)
        changed = True
    if not changed:
        return Rendered(text)
    stream = io.StringIO()
    yaml.dump(meta, stream)
    return Rendered(f"{normalised[:start]}\n{stream.getvalue()}{normalised[end:]}")


def _include_custom_instructions(meta: Mapping[str, object]) -> bool | None:
    """`include-custom-instructions`, or None when absent; only a YAML boolean is accepted.

    A quoted `"false"` is a string, which Copilot and Pi would each read their
    own way.
    """
    if "include-custom-instructions" not in meta:
        return None
    value = meta["include-custom-instructions"]
    if not isinstance(value, bool):
        raise RenderError(f"`include-custom-instructions` must be true or false, not {value!r}")
    return value


# --- Copilot ---------------------------------------------------------------


def _copilot_models(meta: Mapping[str, object]) -> list[str]:
    """`metadata.models.copilot`, the Copilot model list, or []."""
    value = _metadata_model(meta, "copilot")
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RenderError("`metadata.models.copilot` must be a list of model IDs")
    for name in value:
        if not MODEL_ID.match(name):
            raise RenderError(
                f"`metadata.models.copilot` entry {name!r} is not a model ID; "
                "Copilot matches IDs such as `claude-sonnet-5.5`, not display names"
            )
    return list(value)


def copilot_tools(
    restrictions: Restrictions, mcp_servers: Iterable[str], *, names_subagents: bool
) -> tuple[list[str] | None, list[str]]:
    """The Copilot `tools` list for an agent (None to leave it unrestricted), and warnings.

    `mcp_servers` are the servers known at pack time; `names_subagents` is
    whether the source lists the agents it hands work to (`agents:`).
    """
    if not restrictions.restricted:
        return None, []
    groups = _copilot_groups(restrictions, names_subagents=names_subagents)
    entries, warnings = _copilot_mcp_entries(restrictions, mcp_servers)
    return [group for group in COPILOT_GROUPS if group in groups] + entries, warnings


def _copilot_groups(restrictions: Restrictions, *, names_subagents: bool) -> set[str]:
    """The alias groups a restricted agent keeps.

    No `strict-tools-list`: probed on Copilot CLI 1.0.117, a list without it
    already withholds every group it leaves out.
    """
    allowed = {CLAUDE_TO_COPILOT[name] for name in restrictions.allowed_builtin_tools}
    groups = allowed if restrictions.has_allowlist else set(COPILOT_GROUPS)
    groups -= {CLAUDE_TO_COPILOT[name] for name in restrictions.denied_builtin_tools}
    # A Copilot subagent can hand work to another agent, so an agent denied either
    # editing or running commands must not get that done by delegating. An agent that
    # names its subagents (`agents:`) or allows `Task` delegates on purpose and keeps it.
    can_edit_and_run = {"edit", "execute"} <= groups
    delegates_on_purpose = names_subagents or "agent" in allowed
    if not can_edit_and_run and not delegates_on_purpose:
        groups.discard("agent")
    return groups


def _copilot_mcp_entries(
    restrictions: Restrictions, mcp_servers: Iterable[str]
) -> tuple[list[str], list[str]]:
    """The `server/tool` entries a restricted agent keeps, and warnings.

    Copilot has no denylist, so a `disallowedTools` agent gets every MCP server
    known at pack time as `server/*`, and a server the user added themselves is
    missing from it on Copilot. An explicit allowlist is rendered as written,
    whether or not the server is known. Denying one tool removes it where the
    allowlist names tools; where it grants `server/*`, Copilot cannot express
    "all but one", so the whole server goes, with a warning.
    """
    allowances: dict[str, _McpAllowance]
    if restrictions.has_allowlist:
        allowances = _mcp_allowances(restrictions.allowed_mcp)
    else:
        allowances = dict.fromkeys({*mcp_servers, COPILOT_GITHUB_MCP}, _ALL_TOOLS)
    warnings: list[str] = []
    for ref in restrictions.denied_mcp:
        allowance = allowances.get(ref.server)
        if allowance is None:
            continue
        # The server stays only when the allowlist names tools and some remain.
        if ref.tool is not None and isinstance(allowance, frozenset):
            if remaining := allowance - {ref.tool}:
                allowances[ref.server] = remaining
                continue
        elif ref.tool is not None:
            warnings.append(
                f"Copilot cannot deny one MCP tool; `{ref.server}/{ref.tool}` is denied by "
                f"dropping the whole `{ref.server}` server from the agent's allowlist"
            )
        del allowances[ref.server]
    entries = [
        f"{server}/{tool}"
        for server, allowance in sorted(allowances.items())
        for tool in (sorted(allowance) if isinstance(allowance, frozenset) else [_ALL_TOOLS])
    ]
    return entries, warnings


def render_copilot(agent: Agent, *, mcp_servers: Iterable[str]) -> Rendered:
    """The Copilot CLI copy of an agent, frontmatter rewritten, body unchanged."""
    meta = agent.meta
    _include_custom_instructions(meta)
    pairs: list[tuple[str, object]] = [(key, meta[key]) for key in COPILOT_KEEP if key in meta]
    models = _copilot_models(meta)
    if models:
        pairs.append(("model", models))
    effort = _effort(meta, "copilot")
    if effort is not None:
        pairs.append(("reasoning-effort", effort))
    tools, warnings = copilot_tools(
        agent.restrictions, mcp_servers, names_subagents=bool(meta.get("agents"))
    )
    if tools is not None:
        pairs.append(("tools", tools))
    return Rendered(_copilot_frontmatter(pairs) + agent.body, tuple(warnings))


def _copilot_frontmatter(pairs: Sequence[tuple[str, object]]) -> str:
    """A `---`-fenced block with every string JSON-quoted, which is valid YAML as written."""
    lines = ["---"]
    for key, value in pairs:
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, list) and not value:
            # A bare `tools:` would read back as null, not as an empty allowlist.
            lines.append(f"{key}: []")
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


def _pi_mcp_name(server: str, tool: str) -> str:
    """The name Pi registers an MCP tool under, which `excludeTools` matches exactly."""
    return f"mcp__{_PI_NAME_UNSAFE_CHAR.sub('_', server)}__{_PI_NAME_UNSAFE_CHAR.sub('_', tool)}"


def _pi_warnings(restrictions: Restrictions) -> list[str]:
    """What a Pi copy cannot carry: `excludeTools` takes exact names, not a whole server.

    This matters only with pi-mcp-adapter, which hands a subagent without
    `tools` its configured MCP tools; Pi's built-in MCP gives a subagent only
    the tools its `mcp:` selectors name (pi-subagents 0.90.0, observed).
    """
    return [
        f"Pi cannot exclude a whole MCP server; with pi-mcp-adapter, `{ref.server}` "
        "stays available to the agent"
        for ref in restrictions.denied_mcp
        if ref.tool is None
    ]


def _pi_tools(restrictions: Restrictions) -> str | None:
    """The `tools` allowlist, or None for an agent without one.

    An MCP entry becomes pi-subagents' `mcp:server/tool` selector, or
    `mcp:server` for the whole server; a server the agent also denies whole is
    left out. The list is empty when nothing it names exists on Pi (TodoWrite,
    NotebookRead) and is written all the same: pi-subagents 0.90.0 reads a
    `tools:` without a value as an allowlist granting no tool, where an absent
    key grants read, bash, edit and write (observed in a live run).
    """
    if not restrictions.has_allowlist:
        return None
    denied_servers = {ref.server for ref in restrictions.denied_mcp if ref.tool is None}
    tools = {tool for name in restrictions.allowed_builtin_tools for tool in CLAUDE_TO_PI[name]}
    for server, allowance in _mcp_allowances(restrictions.allowed_mcp).items():
        if server in denied_servers:
            continue
        if isinstance(allowance, frozenset):
            tools |= {f"mcp:{server}/{tool}" for tool in allowance}
        else:
            tools.add(f"mcp:{server}")
    return ", ".join(sorted(tools))


def _pi_excluded_tools(restrictions: Restrictions) -> str | None:
    """The `excludeTools` list, or None when nothing is excluded.

    An MCP denial becomes the exact name Pi registers the tool under; a whole
    server cannot be excluded (see `_pi_warnings`).
    """
    excluded = {tool for name in restrictions.denied_builtin_tools for tool in CLAUDE_TO_PI[name]}
    excluded |= {_pi_mcp_name(ref.server, ref.tool) for ref in restrictions.denied_mcp if ref.tool}
    return ", ".join(sorted(excluded)) if excluded else None


def render_pi(agent: Agent) -> Rendered:
    """The pi-subagents copy of an agent.

    No `model`: Pi model IDs depend on the provider the user is signed into, so
    the agent inherits the session model unless the user sets
    `agentOverrides.<name>.model`.
    """
    meta = agent.meta
    restrictions = agent.restrictions
    pairs: list[tuple[str, str]] = [
        ("name", agent.stem),
        ("description", _pi_string(str(meta.get("description", "")))),
    ]
    effort = _effort(meta, "pi")
    if effort is not None:
        pairs.append(("thinking", effort))
    warnings = _pi_warnings(restrictions)
    tools = _pi_tools(restrictions)
    if tools is not None:
        pairs.append(("tools", tools))
    if tools == "":
        warnings.append("Pi has no tool the allowlist names, so the Pi copy gets none")
    excluded = _pi_excluded_tools(restrictions)
    if excluded is not None:
        pairs.append(("excludeTools", excluded))
    skills = _parse_name_list(meta.get("skills"), field="skills")
    if skills:
        pairs.append(("skills", ", ".join(skills)))
        pairs.append(("inheritSkills", "true"))
    inherit = _include_custom_instructions(meta)
    if inherit is not None:
        pairs.append(("inheritProjectContext", "true" if inherit else "false"))
    return Rendered(_pi_frontmatter(pairs) + agent.body, tuple(warnings))


def _pi_frontmatter(pairs: Sequence[tuple[str, str]]) -> str:
    """A `---`-fenced block of `key: value` lines, written as pi-subagents reads them.

    Values go out unquoted (strings are quoted by `_pi_string` where needed):
    pi-subagents parses frontmatter line by line, not as YAML.
    """
    return "\n".join(["---", *(f"{key}: {value}" for key, value in pairs), "---"]) + "\n"


def _pi_string(value: str) -> str:
    """`value` in double quotes for pi-subagents' frontmatter.

    pi-subagents reads frontmatter line by line and strips outer quotes without
    unescaping, so a quote, backslash or newline cannot be expressed and is
    rejected.
    """
    if any(char in value for char in '"\\\n'):
        raise RenderError(
            f"pi-subagents cannot read a quote, backslash or newline in {value[:40]!r}"
        )
    return f'"{value}"'


# --- Codex -----------------------------------------------------------------


def _codex_model(meta: Mapping[str, object]) -> str | None:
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


def _codex_role_sandbox_mode(agent: Agent) -> str | None:
    """The `sandbox_mode` value to write into the role TOML, or None to write none.

    The source's own `sandbox_mode` wins. Without it, emit `read-only` when
    Edit and Write are both denied (`CODEX_READ_ONLY_DENIALS`) or the allowlist
    contains no file-writing tool (`CODEX_FILE_WRITE_TOOLS`). This only chooses
    the value written: Codex 0.172.0 runs a spawned role in its parent's
    sandbox (openai/codex#45482).
    """
    restrictions = agent.restrictions
    explicit = agent.meta.get("sandbox_mode")
    if explicit is not None:
        if explicit not in CODEX_SANDBOX_MODES:
            raise RenderError(f"`sandbox_mode` must be one of {', '.join(CODEX_SANDBOX_MODES)}")
        return str(explicit)
    if restrictions.denied_builtin_tools >= CODEX_READ_ONLY_DENIALS:
        return "read-only"
    if restrictions.has_allowlist and not CODEX_FILE_WRITE_TOOLS & set(
        restrictions.allowed_builtin_tools
    ):
        return "read-only"
    return None


def render_codex(agent: Agent, *, plugin_id_by_server: Mapping[str, str]) -> Rendered:
    """The Codex role TOML for an agent.

    Codex does not read agents from a plugin yet (openai/codex#18988); this copy
    waits in the bundle for when it does, and until then is what a user copies
    into `.codex/agents/`. Keys are Codex's own (`codex-rs` config schema): the role
    file takes `name`, `description` and any config key, and rejects unknown
    ones. `plugin_id_by_server` maps an MCP server to the `<plugin>@<marketplace>`
    that contributes it: a bundled server's tool policy lives under that plugin.
    """
    meta = agent.meta
    restrictions = agent.restrictions
    instructions = agent.body.strip()
    if not instructions:
        raise RenderError("Codex requires a non-empty body as developer_instructions")
    role: dict[str, object] = {
        "name": agent.stem,
        "description": str(meta.get("description", "")),
        "developer_instructions": instructions,
    }
    model = _codex_model(meta)
    if model:
        role["model"] = model
    effort = _effort(meta, "codex")
    if effort is not None:
        role["model_reasoning_effort"] = effort
    warnings: list[str] = []
    unenforced = set(restrictions.denied_builtin_tools)
    sandbox = _codex_role_sandbox_mode(agent)
    if sandbox is not None:
        role["sandbox_mode"] = sandbox
    if sandbox == "read-only":
        # `read-only` covers the file-writing tools, so denying them needs no warning.
        unenforced -= CODEX_FILE_WRITE_TOOLS
    if unenforced:
        names = ", ".join(sorted(unenforced))
        warnings.append(f"Codex has no per-tool switch, so the role keeps {names}")
    if restrictions.has_allowlist:
        # Claude's allowlist withholds every built-in tool it does not name, even
        # when it names only MCP tools.
        warnings.append(
            "Codex cannot limit built-in tools to an allowlist; only the MCP part applies"
        )

    policies, unplaced = _codex_policy_by_plugin(restrictions, plugin_id_by_server)
    warnings.extend(unplaced)
    if policies:
        role["plugins"] = policies
    return Rendered(toml_writer.dumps(role), tuple(warnings))


def _codex_policy_by_server(
    restrictions: Restrictions, *, known_servers: Iterable[str]
) -> dict[str, dict[str, object]]:
    """Each restricted MCP server's Codex policy: `enabled`, `enabled_tools`, `disabled_tools`.

    `known_servers` are the servers some package declares, the ones an
    allowlist has to switch off by name.
    """
    disabled: set[str] = set()
    enabled_tools: dict[str, set[str]] = {}
    disabled_tools: dict[str, set[str]] = {}
    if restrictions.has_allowlist:
        allowances = _mcp_allowances(restrictions.allowed_mcp)
        for server, allowance in allowances.items():
            if isinstance(allowance, frozenset):
                enabled_tools[server] = set(allowance)
        # Claude's allowlist removes every MCP server it does not name.
        disabled |= {server for server in known_servers if server not in allowances}
    for ref in restrictions.denied_mcp:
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


def _codex_policy_by_plugin(
    restrictions: Restrictions, plugin_id_by_server: Mapping[str, str]
) -> tuple[dict[str, object], list[str]]:
    """The role's `plugins.<plugin>.mcp_servers.<server>` tables, and warnings.

    A bundled MCP server is contributed by a plugin, and Codex keeps its tool
    policy under that plugin rather than under a top-level `mcp_servers` entry,
    which would have to define the server's transport.
    """
    by_plugin: dict[str, dict[str, object]] = {}
    warnings: list[str] = []
    policies = _codex_policy_by_server(restrictions, known_servers=plugin_id_by_server.keys())
    for server, policy in policies.items():
        plugin = plugin_id_by_server.get(server)
        if plugin is None:
            warnings.append(
                f"MCP server `{server}` is not declared by any package; Codex policy skipped"
            )
            continue
        by_plugin.setdefault(plugin, {})[server] = policy
    return {plugin: {"mcp_servers": servers} for plugin, servers in by_plugin.items()}, warnings


# --- Every harness ----------------------------------------------------------


# Stands in for the plugin that owns each server `lint` treats as installed. Any
# value but None will do, so that `_codex_policy_by_plugin` does not warn that the
# server is "not declared by any package"; the role text it ends up in is thrown away.
_LINT_PLUGIN_ID: Final = "lint@lint"


def lint(agent: Agent) -> tuple[list[str], list[str]]:
    """(errors, warnings) the three renderers produce for `agent`, without a pack.

    It runs the renderers themselves, so the frontmatter gate cannot pass what
    the packer would refuse. The package's MCP servers are unknown here, so the
    servers the agent names count as installed; a denied single MCP tool then
    yields the same Copilot warning as packing.
    """
    restrictions = agent.restrictions
    named = sorted({ref.server for ref in (*restrictions.allowed_mcp, *restrictions.denied_mcp)})
    renderers: tuple[Callable[[Agent], Rendered], ...] = (
        partial(render_copilot, mcp_servers=named),
        render_pi,
        partial(render_codex, plugin_id_by_server=dict.fromkeys(named, _LINT_PLUGIN_ID)),
    )
    errors: list[str] = []
    warnings = [
        f"`{name}` is a Claude Code plugin tool name, which only Claude Code has; for a "
        "server a package here declares, write `mcp__<server>` and the packer adds it"
        for name in restrictions.claude_plugin_tools
    ]
    for render in renderers:
        try:
            warnings.extend(render(agent).warnings)
        except RenderError as error:
            errors.append(str(error))
    return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))
