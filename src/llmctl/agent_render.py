"""Render one agent source file into the copy each harness reads from a bundle.

One `*.agent.md` reaches every harness, but its model, effort and tool
restriction are spelled differently on each (`agent_vocabulary`). APM copies
the file verbatim and has declined to translate it (microsoft/apm#3324, #2483),
so the packer writes a per-harness rendering into the bundle and points only
that harness's manifest at it.

Everything here is pure: an `Agent` (`agent_source`) in, a `Rendered` text out,
plus the warnings a pack should print where a harness cannot express a
restriction. The packer owns the files.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from . import toml_writer
from .agent_source import (
    Agent,
    McpGrant,
    McpRef,
    RenderError,
    Restrictions,
    frontmatter_span,
    mcp_grants,
    parse_name_list,
    read_codex_model,
    read_copilot_models,
    read_description,
    read_effort,
    read_include_custom_instructions,
)
from .agent_vocabulary import (
    CLAUDE_PLUGIN_TOOL_PREFIX,
    CLAUDE_TOOLS,
    COPILOT_GITHUB_MCP,
    COPILOT_GROUPS,
    COPILOT_KEEP,
    HARNESS_KEYS,
    MCP_TOOL_NAME,
)

__all__ = [
    "CopilotTools",
    "Rendered",
    "copilot_tools",
    "render_claude",
    "render_codex",
    "render_copilot",
    "render_pi",
]

_CLAUDE_NAME_UNSAFE_CHAR: Final = re.compile(r"[^A-Za-z0-9_-]")

_RESTRICTION_KEYS: Final = ("tools", "disallowedTools")


@dataclass(frozen=True, slots=True)
class Rendered:
    """One harness's rendering, and what it could not carry over."""

    text: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CopilotTools:
    """A Copilot `tools` list (None leaves the agent unrestricted), and what it loses."""

    entries: tuple[str, ...] | None
    warnings: tuple[str, ...] = ()


def _present(fields: Mapping[str, object | None]) -> dict[str, object]:
    """`fields` without the keys whose value is None: the frontmatter a copy writes."""
    return {key: value for key, value in fields.items() if value is not None}


def _fenced(lines: Iterable[str]) -> str:
    """Frontmatter lines between `---` fences."""
    return "\n".join(["---", *lines, "---"]) + "\n"


def _claude_plugin_name(name: str, plugin_id_by_server: Mapping[str, str]) -> str | None:
    """Claude Code's name for MCP tool `name` once its server comes from a plugin, else None.

    The plugin is the `<plugin>` part of the `<plugin>@<marketplace>` ID the
    server's package is installed as; a server no package declares has none.
    """
    match = MCP_TOOL_NAME.match(name)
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


def _plugin_names_to_add(names: Sequence[str], plugin_id_by_server: Mapping[str, str]) -> list[str]:
    """The plugin names of `names`'s bundled MCP tools that the list does not hold yet."""
    return list(
        dict.fromkeys(
            plugin_name
            for name in names
            if (plugin_name := _claude_plugin_name(name, plugin_id_by_server))
            and plugin_name not in names
        )
    )


def _round_trip_yaml() -> YAML:
    """A YAML that writes back what it read, comments and quotes included."""
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    return yaml


def _key_lines(meta: CommentedMap, line_count: int) -> dict[str, range]:
    """The lines each top-level key spans, up to the next key, in the text `meta` was read from."""
    starts = [meta.lc.key(key)[0] for key in meta]
    ends = [*starts[1:], line_count]
    return {key: range(start, end) for key, start, end in zip(meta, starts, ends, strict=True)}


def _with_names_added(frontmatter: str, additions: Mapping[str, Sequence[str]]) -> str:
    """`frontmatter` (LF) with `additions` appended to the lists they belong to.

    Only those lists change. A block list gets one `- name` line per addition,
    written like its last item; a comma-separated string or a flow list is
    rewritten in place.
    """
    yaml = _round_trip_yaml()
    meta = yaml.load(frontmatter)
    lines = frontmatter.split("\n")
    spans = _key_lines(meta, len(lines))
    replacements: dict[str, list[str]] = {}
    for key, added in additions.items():
        value = meta[key]
        if isinstance(value, CommentedSeq) and not value.fa.flow_style():
            line, column = value.lc.item(len(value) - 1)
            prefix = lines[line][:column]
            replacements[key] = [
                *lines[spans[key].start : line + 1],
                *(f"{prefix}{name}" for name in added),
                *lines[line + 1 : spans[key].stop],
            ]
            continue
        if isinstance(value, str):
            meta[key] = ", ".join([value, *added])
        else:
            value.extend(added)
        stream = io.StringIO()
        yaml.dump(meta, stream)
        dumped = stream.getvalue().split("\n")
        dumped_span = _key_lines(yaml.load(stream.getvalue()), len(dumped))[key]
        replacements[key] = dumped[dumped_span.start : dumped_span.stop]
    for key in sorted(replacements, key=lambda key: spans[key].start, reverse=True):
        lines[spans[key].start : spans[key].stop] = replacements[key]
    return "\n".join(lines)


def render_claude(agent: Agent, *, plugin_id_by_server: Mapping[str, str]) -> Rendered:
    """The bundle's Claude Code copy: the source, plus the plugin name of each MCP tool.

    From the marketplace a package's MCP server is a plugin server, and Claude
    Code matches its tools only by `mcp__plugin_<plugin>_<server>...`. That name
    is added beside each `mcp__<server>...` in `tools` and `disallowedTools`, not
    in its place, since Claude ignores an entry of either list that matches no
    tool (observed). Everything but those two lists, line endings included,
    stays as `agent.source` has it; a file with nothing to add comes back as is.
    """
    if not agent.source:
        raise RenderError("the Claude copy is edited from the file text; parse it with parse_agent")
    additions = {
        key: added
        for key in _RESTRICTION_KEYS
        if (
            added := _plugin_names_to_add(
                parse_name_list(agent.meta.get(key), field=key), plugin_id_by_server
            )
        )
    }
    if not additions:
        return Rendered(agent.source)
    start, end, _ = frontmatter_span(agent.source)
    frontmatter = agent.source[start:end]
    edited = _with_names_added(frontmatter.replace("\r\n", "\n"), additions)
    if "\r\n" in frontmatter:
        edited = edited.replace("\n", "\r\n")
    return Rendered(agent.source[:start] + edited + agent.source[end:])


def copilot_tools(
    restrictions: Restrictions, mcp_servers: Iterable[str], *, names_subagents: bool
) -> CopilotTools:
    """The Copilot `tools` list for an agent.

    `mcp_servers` are the servers known at pack time; `names_subagents` is
    whether the source lists the agents it hands work to (`agents:`).
    """
    if not restrictions.restricted:
        return CopilotTools(None)
    groups, group_warnings = _copilot_groups(restrictions, names_subagents=names_subagents)
    entries, mcp_warnings = _copilot_mcp_entries(restrictions, mcp_servers)
    return CopilotTools(
        (*(group for group in COPILOT_GROUPS if group in groups), *entries),
        (*group_warnings, *mcp_warnings),
    )


def _copilot_groups(
    restrictions: Restrictions, *, names_subagents: bool
) -> tuple[set[str], list[str]]:
    """The alias groups a restricted agent keeps, and the allowed tools that lose theirs.

    Copilot can only withhold a whole group, so denying one tool of it withholds
    the others too: the stricter outcome, as on Codex. That is a warning only
    where the allowlist named one of the others. No `strict-tools-list`: a list
    without it already withholds every group it leaves out (observed).
    """
    allowed = {CLAUDE_TOOLS[name].copilot_group for name in restrictions.allowed_builtin_tools}
    denied = {CLAUDE_TOOLS[name].copilot_group for name in restrictions.denied_builtin_tools}
    groups = (set(allowed) if restrictions.has_allowlist else set(COPILOT_GROUPS)) - denied
    warnings = [
        f"Copilot's `{CLAUDE_TOOLS[name].copilot_group}` group also covers a denied tool, "
        f"so the Copilot copy loses {name}"
        for name in restrictions.allowed_builtin_tools
        if name not in restrictions.denied_builtin_tools
        and CLAUDE_TOOLS[name].copilot_group in denied
    ]
    # A Copilot subagent can hand work to another agent, so an agent denied either
    # editing or running commands must not get that done by delegating. An agent that
    # names its subagents (`agents:`) or allows `Task` delegates on purpose and keeps it.
    can_edit_and_run = {"edit", "execute"} <= groups
    delegates_on_purpose = names_subagents or "agent" in allowed
    if not can_edit_and_run and not delegates_on_purpose:
        groups.discard("agent")
    return groups, warnings


def _apply_denial(grants: dict[str, McpGrant], ref: McpRef) -> str | None:
    """Withhold `ref` from `grants`, in place; the warning when Copilot cannot express it.

    A whole-server denial drops the server. A tool denial removes the tool from
    a list of tools, dropping the server once none remain; from a whole-server
    grant it drops the server too, since Copilot cannot express "all but one".
    """
    grant = grants.get(ref.server)
    if grant is None:
        return None
    if ref.tool is None:
        del grants[ref.server]
        return None
    if grant.tools is None:
        del grants[ref.server]
        return (
            f"Copilot cannot deny one MCP tool; `{ref.server}/{ref.tool}` is denied by "
            f"dropping the whole `{ref.server}` server from the agent's allowlist"
        )
    if remaining := grant.tools - {ref.tool}:
        grants[ref.server] = McpGrant(remaining)
    else:
        del grants[ref.server]
    return None


def _format_entries(grants: Mapping[str, McpGrant]) -> list[str]:
    """Copilot's `server/tool` entries, `server/*` for a whole server."""
    return [
        f"{server}/{tool}"
        for server, grant in sorted(grants.items())
        for tool in (["*"] if grant.tools is None else sorted(grant.tools))
    ]


def _copilot_mcp_entries(
    restrictions: Restrictions, mcp_servers: Iterable[str]
) -> tuple[list[str], list[str]]:
    """The `server/tool` entries a restricted agent keeps, and warnings.

    Copilot has no denylist, so a `disallowedTools` agent gets every MCP server
    known at pack time as `server/*`, and a server the user added themselves is
    missing from it on Copilot. An explicit allowlist is rendered as written,
    whether or not the server is known.
    """
    if restrictions.has_allowlist:
        grants = mcp_grants(restrictions.allowed_mcp)
    else:
        grants = dict.fromkeys({*mcp_servers, COPILOT_GITHUB_MCP}, McpGrant())
    warnings = [
        warning for ref in restrictions.denied_mcp if (warning := _apply_denial(grants, ref))
    ]
    return _format_entries(grants), warnings


def _copilot_line(key: str, value: object) -> list[str]:
    """One frontmatter key, every string JSON-quoted, which is valid YAML as written."""
    if isinstance(value, bool):
        return [f"{key}: {'true' if value else 'false'}"]
    if isinstance(value, Sequence) and not isinstance(value, str):
        if not value:
            # A bare `tools:` would read back as null, not as an empty allowlist.
            return [f"{key}: []"]
        return [f"{key}:", *(f"  - {json.dumps(str(item), ensure_ascii=False)}" for item in value)]
    if isinstance(value, Mapping):
        return [f"{key}: {json.dumps(value, ensure_ascii=False)}"]
    return [f"{key}: {json.dumps(str(value), ensure_ascii=False)}"]


def render_copilot(agent: Agent, *, mcp_servers: Iterable[str]) -> Rendered:
    """The Copilot CLI copy of an agent, frontmatter rewritten, body unchanged."""
    meta = agent.meta
    read_include_custom_instructions(meta)
    tools = copilot_tools(agent.restrictions, mcp_servers, names_subagents=bool(meta.get("agents")))
    fields = _present(
        {
            **{key: meta[key] for key in COPILOT_KEEP if key in meta},
            "description": read_description(meta),
            "model": read_copilot_models(meta) or None,
            HARNESS_KEYS["copilot"].effort_key: read_effort(meta, "copilot"),
            "tools": tools.entries,
        }
    )
    lines = [line for key, value in fields.items() for line in _copilot_line(key, value)]
    return Rendered(_fenced(lines) + agent.body, tools.warnings)


_PI_NAME_UNSAFE_CHAR: Final = re.compile(r"[^A-Za-z0-9_]")


def _pi_mcp_name(server: str, tool: str) -> str:
    """The name Pi registers an MCP tool under, which `excludeTools` matches exactly."""
    return f"mcp__{_PI_NAME_UNSAFE_CHAR.sub('_', server)}__{_PI_NAME_UNSAFE_CHAR.sub('_', tool)}"


def _pi_warnings(restrictions: Restrictions) -> list[str]:
    """What a Pi copy cannot carry: `excludeTools` takes exact names, not a whole server.

    This matters only with pi-mcp-adapter, which hands a subagent without
    `tools` its configured MCP tools; Pi's built-in MCP gives a subagent only
    the tools its `mcp:` selectors name (observed).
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
    NotebookRead) and is written all the same: pi-subagents reads a `tools:`
    without a value as an allowlist granting no tool, where an absent key
    grants read, bash, edit and write (observed in a live run).
    """
    if not restrictions.has_allowlist:
        return None
    denied_servers = {ref.server for ref in restrictions.denied_mcp if ref.tool is None}
    tools = {
        tool for name in restrictions.allowed_builtin_tools for tool in CLAUDE_TOOLS[name].pi_tools
    }
    for server, grant in mcp_grants(restrictions.allowed_mcp).items():
        if server in denied_servers:
            continue
        if grant.tools is None:
            tools.add(f"mcp:{server}")
        else:
            tools |= {f"mcp:{server}/{tool}" for tool in grant.tools}
    return ", ".join(sorted(tools))


def _pi_excluded_tools(restrictions: Restrictions) -> str | None:
    """The `excludeTools` list, or None when nothing is excluded.

    An MCP denial becomes the exact name Pi registers the tool under; a whole
    server cannot be excluded (see `_pi_warnings`).
    """
    excluded = {
        tool for name in restrictions.denied_builtin_tools for tool in CLAUDE_TOOLS[name].pi_tools
    }
    excluded |= {_pi_mcp_name(ref.server, ref.tool) for ref in restrictions.denied_mcp if ref.tool}
    return ", ".join(sorted(excluded)) if excluded else None


def _pi_line(key: str, value: str) -> str:
    """One `key: value` line as pi-subagents reads it: line by line, not as YAML.

    Values go out unquoted (strings are quoted by `_pi_string` where needed),
    and an empty value as a bare `key:`, which it reads the same as `key: `.
    """
    return f"{key}: {value}" if value else f"{key}:"


def _pi_string(value: str) -> str:
    """`value` on one line, in double quotes, for pi-subagents' frontmatter.

    Whitespace runs, newlines included, fold to one space, as YAML folds a `>`
    scalar. pi-subagents strips the outer quotes without unescaping, so a quote
    or a backslash cannot be expressed and is refused.
    """
    folded = " ".join(value.split())
    if any(char in folded for char in '"\\'):
        raise RenderError(f"pi-subagents cannot read a quote or backslash in {folded[:40]!r}")
    return f'"{folded}"'


def render_pi(agent: Agent) -> Rendered:
    """The pi-subagents copy of an agent.

    No `model`: Pi model IDs depend on the provider the user is signed into, so
    the agent inherits the session model unless the user sets
    `agentOverrides.<name>.model`.
    """
    meta = agent.meta
    restrictions = agent.restrictions
    warnings = _pi_warnings(restrictions)
    tools = _pi_tools(restrictions)
    if tools == "":
        warnings.append("Pi has no tool the allowlist names, so the Pi copy gets none")
    skills = parse_name_list(meta.get("skills"), field="skills")
    inherit = read_include_custom_instructions(meta)
    fields = _present(
        {
            "name": agent.stem,
            "description": _pi_string(read_description(meta)),
            HARNESS_KEYS["pi"].effort_key: read_effort(meta, "pi"),
            "tools": tools,
            "excludeTools": _pi_excluded_tools(restrictions),
            "skills": ", ".join(skills) if skills else None,
            "inheritSkills": "true" if skills else None,
            "inheritProjectContext": None if inherit is None else str(inherit).lower(),
        }
    )
    lines = [_pi_line(key, str(value)) for key, value in fields.items()]
    return Rendered(_fenced(lines) + agent.body, tuple(warnings))


def _codex_unenforced_warnings(restrictions: Restrictions) -> list[str]:
    """The built-in tool restrictions a Codex role cannot enforce: all of them.

    A role file cannot narrow what its parent holds. Codex documents that
    `sandbox_mode`, `approval_policy` and `mcp_servers` in a custom agent file
    "don't override the parent configuration", and that role instructions
    "don't create a separate read-only sandbox"
    (https://learn.chatgpt.com/docs/agent-configuration/subagents). So the role
    carries no sandbox key, and every denied built-in tool is reported.
    """
    warnings: list[str] = []
    if restrictions.denied_builtin_tools:
        names = ", ".join(sorted(restrictions.denied_builtin_tools))
        warnings.append(
            f"a Codex role runs with its parent's sandbox and tools, so it keeps {names}"
        )
    if restrictions.has_allowlist:
        warnings.append(
            "Codex cannot limit built-in tools to an allowlist; only the MCP part applies"
        )
    return warnings


def render_codex(agent: Agent, *, plugin_id_by_server: Mapping[str, str] | None) -> Rendered:
    """The Codex role file for an agent.

    Codex does not read agents from a plugin yet (openai/codex#18988); this copy
    waits in the bundle for when it does, and until then is what a user copies
    into `.codex/agents/`. Keys are Codex's own (`codex-rs` config schema): the role
    file takes `name`, `description` and any config key, and rejects unknown
    ones. `plugin_id_by_server` maps an MCP server to the `<plugin>@<marketplace>`
    that contributes it, which a bundled server's tool policy lives under; None
    when the servers are unknown, which writes no tool policy.
    """
    meta = agent.meta
    instructions = agent.body.strip()
    if not instructions:
        raise RenderError("Codex requires a non-empty body as developer_instructions")
    warnings = _codex_unenforced_warnings(agent.restrictions)
    policies: dict[str, object] = {}
    if plugin_id_by_server is not None:
        policies, unplaced = _codex_policy_by_plugin(agent.restrictions, plugin_id_by_server)
        warnings.extend(unplaced)
    role = _present(
        {
            "name": agent.stem,
            "description": read_description(meta),
            "developer_instructions": instructions,
            "model": read_codex_model(meta),
            HARNESS_KEYS["codex"].effort_key: read_effort(meta, "codex"),
            "plugins": policies or None,
        }
    )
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
        grants = mcp_grants(restrictions.allowed_mcp)
        enabled_tools = {
            server: set(grant.tools) for server, grant in grants.items() if grant.tools is not None
        }
        # Claude's allowlist removes every MCP server it does not name.
        disabled |= {server for server in known_servers if server not in grants}
    for ref in restrictions.denied_mcp:
        if ref.tool is None:
            disabled.add(ref.server)
        else:
            disabled_tools.setdefault(ref.server, set()).add(ref.tool)
    return {
        server: _present(
            {
                "enabled": False if server in disabled else None,
                "enabled_tools": sorted(enabled_tools[server]) if server in enabled_tools else None,
                "disabled_tools": (
                    sorted(disabled_tools[server]) if server in disabled_tools else None
                ),
            }
        )
        for server in sorted({*disabled, *enabled_tools, *disabled_tools})
    }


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
