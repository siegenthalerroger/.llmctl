"""Render one agent source file into the copy each harness reads from a bundle.

One `*.agent.md` reaches every harness, but its model, effort and tool
restriction are spelled differently on each (`HARNESS_KEYS`, `CLAUDE_TOOLS`).
APM copies the file verbatim and has declined to translate it (microsoft/apm#3324,
#2483), so the packer writes a per-harness rendering into the bundle and points
only that harness's manifest at it.

Everything here is pure: an `Agent` in, a `Rendered` text out, plus the
warnings a pack should print where a harness cannot express a restriction. The
packer owns the files. The frontmatter gate calls `lint`, which runs the
renderers themselves, so the gate and the packer cannot disagree about a value.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, TypeAlias

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from . import toml_writer

__all__ = [
    "CLAUDE_MODEL",
    "CLAUDE_PLUGIN_TOOL_PREFIX",
    "CLAUDE_TOOLS",
    "COPILOT_IGNORED_KEY_REPLACEMENTS",
    "EFFORTS",
    "HARNESS_KEYS",
    "Agent",
    "ClaudeTool",
    "CopilotTools",
    "Findings",
    "Harness",
    "HarnessKeys",
    "McpGrant",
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
#
# Every "observed" below was established by running the harness, not from its
# documentation alone: Claude Code 2.1.332 and 2.1.337, Copilot CLI 1.0.117,
# Codex 0.172.0, Pi 1.7.0 with pi-subagents 0.90.0. The meta-steering skill's
# deploy matrix (frontmatter-deploy.md) records the runs.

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
# [A-Za-z0-9_-] written as `_`; only that name restricts them (observed). The
# source writes `mcp__<server>`, the server's name when it is installed through
# `apm install`, and the packer adds the plugin name to the bundle's Claude copy
# (`render_claude`). No other harness has these names.
CLAUDE_PLUGIN_TOOL_PREFIX: Final = "mcp__plugin_"
_CLAUDE_NAME_UNSAFE_CHAR: Final = re.compile(r"[^A-Za-z0-9_-]")
_RESTRICTION_KEYS: Final = ("tools", "disallowedTools")
_FRONTMATTER_FENCE: Final = re.compile(r"^---[ \t]*(?=\r?$)", re.MULTILINE)


# --- Results ---------------------------------------------------------------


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


@dataclass(frozen=True, slots=True)
class Findings:
    """What `lint` found: values no harness can run, and values one renders lossily."""

    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


# --- Parsing ---------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class McpRef:
    """An MCP server, or one tool of it when `tool` is set."""

    server: str
    tool: str | None = None


@dataclass(frozen=True, slots=True)
class McpGrant:
    """What an allowlist grants one MCP server: every tool (`tools` None), or the named ones."""

    tools: frozenset[str] | None = None

    @classmethod
    def of(cls, ref: McpRef) -> McpGrant:
        return cls(None if ref.tool is None else frozenset({ref.tool}))

    @property
    def whole_server(self) -> bool:
        return self.tools is None

    def union(self, ref: McpRef) -> McpGrant:
        """This grant widened by `ref`: a whole-server ref, or a whole grant, stays whole."""
        if self.tools is None or ref.tool is None:
            return McpGrant()
        return McpGrant(self.tools | {ref.tool})


def mcp_grants(refs: Iterable[McpRef]) -> dict[str, McpGrant]:
    """Each server an allowlist names, once, with everything it grants that server."""
    grants: dict[str, McpGrant] = {}
    for ref in refs:
        current = grants.get(ref.server)
        grants[ref.server] = McpGrant.of(ref) if current is None else current.union(ref)
    return grants


@dataclass(frozen=True, slots=True, kw_only=True)
class Restrictions:
    """An agent's tool restriction in Claude terms: an allowlist, a denylist, or both.

    An allowlist is `allowed_builtin_tools` and `allowed_mcp` together: one that
    names only MCP tools still withholds every built-in tool.
    """

    allowed_builtin_tools: tuple[str, ...] = ()
    allowed_mcp: tuple[McpRef, ...] = ()
    denied_builtin_tools: frozenset[str] = frozenset()
    denied_mcp: tuple[McpRef, ...] = ()
    claude_plugin_names: tuple[str, ...] = ()  # only Claude Code has these; every renderer skips

    @property
    def has_allowlist(self) -> bool:
        return bool(self.allowed_builtin_tools or self.allowed_mcp)

    @property
    def restricted(self) -> bool:
        return self.has_allowlist or bool(self.denied_builtin_tools or self.denied_mcp)


@dataclass(frozen=True, slots=True, kw_only=True)
class Agent:
    """One agent source: its file stem, frontmatter, body, tool restriction and file text.

    Build it with `parse_agent` (or `Agent.from_meta` for one without a file):
    the restriction is parsed there, once, so the frontmatter gate and every
    renderer read the same interpretation of `tools` and `disallowedTools`.
    `source` is the file as read, line endings included, which the Claude copy
    is edited from; it is empty for an agent built from parsed values.
    """

    stem: str
    meta: Mapping[str, object]
    body: str
    restrictions: Restrictions
    source: str = ""

    @classmethod
    def from_meta(
        cls, meta: Mapping[str, object], *, stem: str, body: str, source: str = ""
    ) -> Agent:
        """An agent with its restriction parsed from `meta`; RenderError if that fails."""
        return cls(
            stem=stem,
            meta=meta,
            body=body,
            restrictions=parse_restrictions(meta),
            source=source,
        )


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
    line_end = re.match(r"\r?\n?", text[closing.end() :])
    body_start = closing.end() + (len(line_end[0]) if line_end else 0)
    return opening.end(), closing.start(), body_start


def parse_agent(text: str, *, stem: str) -> Agent:
    """Split an agent file into frontmatter and body.

    CRLF line endings are read as LF, so a checkout with `core.autocrlf` parses
    the same; `Agent.source` keeps the text as it was. The packer and the
    frontmatter gate both read agents through this, and both name the file in
    front of the error.
    """
    normalised = text.replace("\r\n", "\n")
    start, end, body_start = _frontmatter_span(normalised)
    try:
        meta = YAML(typ="safe").load(normalised[start:end]) or {}
    except YAMLError as error:
        raise RenderError(f"frontmatter is not valid YAML: {error}") from error
    if not isinstance(meta, dict):
        raise RenderError("frontmatter is not a YAML mapping")
    return Agent.from_meta(meta, stem=stem, body=normalised[body_start:], source=text)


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
    on Copilot CLI, and `tools: []` there means no tools (agent-tools.md).
    Claude Code's `mcp__plugin_` names are set aside, and a `tools` naming only
    those is refused too: every other harness would read it as no allowlist.
    """
    allowed: list[str] = []
    allowed_mcp: list[McpRef] = []
    plugin_names: list[str] = []
    listed = _parse_name_list(meta.get("tools"), field="tools")
    if "tools" in meta and not listed:
        raise RenderError(
            "`tools` is present but names no tool; omit it to keep every tool, or list "
            "the tools the agent may use"
        )
    for name in listed:
        tool = CLAUDE_TOOLS.get(name)
        if name.startswith(CLAUDE_PLUGIN_TOOL_PREFIX):
            plugin_names.append(name)
        elif tool is not None and tool.listable:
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
            plugin_names.append(name)
        elif name in CLAUDE_TOOLS:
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
        claude_plugin_names=tuple(plugin_names),
    )


# --- Reading frontmatter ---------------------------------------------------
#
# Each reader checks a value against the vocabulary of the harness it is for
# and raises RenderError, so a renderer never writes a value its harness would
# reject or misread.


def _declared_models(meta: Mapping[str, object], harness: Harness) -> object:
    """`metadata.models.<harness>` as written, or None."""
    metadata = meta.get("metadata")
    models = metadata.get("models") if isinstance(metadata, dict) else None
    return models.get(harness) if isinstance(models, dict) else None


def _read_description(meta: Mapping[str, object]) -> str:
    """`description` without surrounding whitespace, which a `>` or `|` scalar ends in."""
    value = meta.get("description")
    if not isinstance(value, str) or not value.strip():
        raise RenderError(f"`description` must be a non-empty string, not {value!r}")
    return value.strip()


def _read_effort(meta: Mapping[str, object], harness: Harness) -> str | None:
    """The effort level for `harness`'s copy, checked against the levels it accepts.

    `reasoning-effort` (Copilot's wider scale) when set, else Claude's `effort`:
    one value for Copilot, Pi and Codex, so it has to be a level each accepts. A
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


def _read_include_custom_instructions(meta: Mapping[str, object]) -> bool | None:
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


def _read_copilot_models(meta: Mapping[str, object]) -> list[str]:
    """`metadata.models.copilot`, the Copilot model list, or []."""
    value = _declared_models(meta, "copilot")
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


def _read_codex_model(meta: Mapping[str, object]) -> str | None:
    """`metadata.models.codex`, one OpenAI slug for the role, or None.

    Never a Claude value: Codex accepts any string here unchecked and would
    send it to OpenAI (observed).
    """
    value = _declared_models(meta, "codex")
    if value is None:
        return None
    if not isinstance(value, str) or not MODEL_ID.match(value) or CLAUDE_MODEL.match(value):
        raise RenderError(f"`metadata.models.codex` must be one OpenAI model slug, not {value!r}")
    return value


def _read_sandbox_mode(meta: Mapping[str, object]) -> str | None:
    """The source's own `sandbox_mode`, a Codex value, or None."""
    value = meta.get("sandbox_mode")
    if value is None:
        return None
    if value not in CODEX_SANDBOX_MODES:
        raise RenderError(f"`sandbox_mode` must be one of {', '.join(CODEX_SANDBOX_MODES)}")
    return str(value)


def _present(fields: Mapping[str, object | None]) -> dict[str, object]:
    """`fields` without the keys whose value is None: the frontmatter a copy writes."""
    return {key: value for key, value in fields.items() if value is not None}


def _fenced(lines: Iterable[str]) -> str:
    """Frontmatter lines between `---` fences."""
    return "\n".join(["---", *lines, "---"]) + "\n"


# --- Claude ----------------------------------------------------------------


def _claude_plugin_name(name: str, plugin_id_by_server: Mapping[str, str]) -> str | None:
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
                _parse_name_list(agent.meta.get(key), field=key), plugin_id_by_server
            )
        )
    }
    if not additions:
        return Rendered(agent.source)
    start, end, _ = _frontmatter_span(agent.source)
    frontmatter = agent.source[start:end]
    edited = _with_names_added(frontmatter.replace("\r\n", "\n"), additions)
    if "\r\n" in frontmatter:
        edited = edited.replace("\n", "\r\n")
    return Rendered(agent.source[:start] + edited + agent.source[end:])


# --- Copilot ---------------------------------------------------------------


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
    _read_include_custom_instructions(meta)
    tools = copilot_tools(agent.restrictions, mcp_servers, names_subagents=bool(meta.get("agents")))
    fields = _present(
        {
            **{key: meta[key] for key in COPILOT_KEEP if key in meta},
            "description": _read_description(meta),
            "model": _read_copilot_models(meta) or None,
            HARNESS_KEYS["copilot"].effort_key: _read_effort(meta, "copilot"),
            "tools": tools.entries,
        }
    )
    lines = [line for key, value in fields.items() for line in _copilot_line(key, value)]
    return Rendered(_fenced(lines) + agent.body, tools.warnings)


# --- Pi --------------------------------------------------------------------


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
    skills = _parse_name_list(meta.get("skills"), field="skills")
    inherit = _read_include_custom_instructions(meta)
    fields = _present(
        {
            "name": agent.stem,
            "description": _pi_string(_read_description(meta)),
            HARNESS_KEYS["pi"].effort_key: _read_effort(meta, "pi"),
            "tools": tools,
            "excludeTools": _pi_excluded_tools(restrictions),
            "skills": ", ".join(skills) if skills else None,
            "inheritSkills": "true" if skills else None,
            "inheritProjectContext": None if inherit is None else str(inherit).lower(),
        }
    )
    lines = [_pi_line(key, str(value)) for key, value in fields.items()]
    return Rendered(_fenced(lines) + agent.body, tuple(warnings))


# --- Codex -----------------------------------------------------------------


def _codex_role_sandbox_mode(agent: Agent) -> str | None:
    """The `sandbox_mode` value to write into the role file, or None to write none.

    The source's own `sandbox_mode` wins. Without it, emit `read-only` when
    Edit and Write are both denied (`CODEX_READ_ONLY_DENIALS`) or the allowlist
    contains no file-writing tool (`CODEX_FILE_WRITE_TOOLS`). This only chooses
    the value written: Codex runs a spawned role in its parent's sandbox
    (openai/codex#45482).
    """
    restrictions = agent.restrictions
    explicit = _read_sandbox_mode(agent.meta)
    if explicit is not None:
        return explicit
    if restrictions.denied_builtin_tools >= CODEX_READ_ONLY_DENIALS:
        return "read-only"
    if restrictions.has_allowlist and not CODEX_FILE_WRITE_TOOLS & set(
        restrictions.allowed_builtin_tools
    ):
        return "read-only"
    return None


def _codex_unenforced_warnings(restrictions: Restrictions, sandbox: str | None) -> list[str]:
    """The built-in tool restrictions a role with `sandbox` cannot enforce."""
    warnings: list[str] = []
    unenforced = set(restrictions.denied_builtin_tools)
    if sandbox == "read-only":
        unenforced -= CODEX_FILE_WRITE_TOOLS
    if unenforced:
        names = ", ".join(sorted(unenforced))
        warnings.append(f"Codex has no per-tool switch, so the role keeps {names}")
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
    sandbox = _codex_role_sandbox_mode(agent)
    warnings = _codex_unenforced_warnings(agent.restrictions, sandbox)
    policies: dict[str, object] = {}
    if plugin_id_by_server is not None:
        policies, unplaced = _codex_policy_by_plugin(agent.restrictions, plugin_id_by_server)
        warnings.extend(unplaced)
    role = _present(
        {
            "name": agent.stem,
            "description": _read_description(meta),
            "developer_instructions": instructions,
            "model": _read_codex_model(meta),
            HARNESS_KEYS["codex"].effort_key: _read_effort(meta, "codex"),
            "sandbox_mode": sandbox,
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


# --- Every harness ----------------------------------------------------------


def _claude_findings(meta: Mapping[str, object]) -> Findings:
    """Claude Code's own keys, which APM ships verbatim: `model` and `effort`.

    `effort` is also the other renderers' fallback, and Copilot installed through
    `apm install` reads the source as is, which carries an effort level to it
    only as `reasoning-effort`; so that key is expected beside `effort`, equal to it.
    """
    errors: list[str] = []
    warnings: list[str] = []
    model = meta.get("model")
    if model is not None and not (isinstance(model, str) and CLAUDE_MODEL.match(model)):
        errors.append(
            f"`model` {model!r} is not a Claude Code model: use an alias such as `sonnet`, "
            "a `claude-…` ID or `inherit`. Copilot reads the same key, so put Copilot "
            "model IDs under `metadata.models.copilot`"
        )
    effort = meta.get("effort")
    if effort is not None and effort not in EFFORTS["claude"]:
        errors.append(f"`effort` {effort!r} is not one of {', '.join(EFFORTS['claude'])}")
    reasoning = meta.get("reasoning-effort")
    if effort is not None and "reasoning-effort" not in meta:
        warnings.append(
            f"`effort` is set but `reasoning-effort` is not; Copilot installed through "
            f"`apm install` reads only the latter, so write `reasoning-effort: {effort}`"
        )
    elif reasoning is not None and effort is not None and reasoning != effort:
        warnings.append(
            f"`reasoning-effort` ({reasoning}, Copilot/Pi/Codex) differs from `effort` "
            f"({effort}, Claude Code); the agent thinks at different depths per harness"
        )
    warnings += [
        f"Copilot CLI ignores `{key}`; use `{use}`"
        for key, use in COPILOT_IGNORED_KEY_REPLACEMENTS.items()
        if key in meta
    ]
    return Findings(tuple(errors), tuple(warnings))


_OPENAI_MODEL: Final = re.compile(r"^gpt-(?P<version>\d+(?:\.\d+)*)-(?P<family>[a-z]+)$")


def _model_generation_warnings(meta: Mapping[str, object]) -> tuple[str, ...]:
    """Warn when Copilot and Codex name one OpenAI family at different generations.

    Both catalogues list most generations, so a mismatch usually means one
    entry was written by hand or kept from an older refresh.
    """
    try:
        copilot = _read_copilot_models(meta)
        codex = _read_codex_model(meta)
    except RenderError:
        return ()  # the renderers report the malformed value
    codex_match = _OPENAI_MODEL.match(codex or "")
    if codex_match is None:
        return ()
    family = codex_match["family"]
    copilot_versions = {
        match["version"]
        for match in map(_OPENAI_MODEL.match, copilot)
        if match is not None and match["family"] == family
    }
    if not copilot_versions or codex_match["version"] in copilot_versions:
        return ()
    names = ", ".join(f"gpt-{version}-{family}" for version in sorted(copilot_versions))
    return (
        f"`metadata.models.codex` is `{codex}` but `metadata.models.copilot` names {names}: "
        "the same family at another generation; check both against their catalogues",
    )


def lint(agent: Agent) -> Findings:
    """What packing `agent` would refuse or warn about, on every harness, without a pack.

    Claude's keys are checked directly; the other harnesses' by running their
    renderers, so the frontmatter gate cannot pass what the packer would
    refuse. The package's MCP servers are unknown here, so the servers the
    agent names count as installed: a denied single MCP tool then yields the
    same Copilot warning as packing.
    """
    restrictions = agent.restrictions
    named = sorted({ref.server for ref in (*restrictions.allowed_mcp, *restrictions.denied_mcp)})
    claude = _claude_findings(agent.meta)
    errors = list(claude.errors)
    warnings = [
        *claude.warnings,
        *_model_generation_warnings(agent.meta),
        *(
            f"`{name}` is a Claude Code plugin tool name, which only Claude Code has; for a "
            "server a package here declares, write `mcp__<server>` and the packer adds it"
            for name in restrictions.claude_plugin_names
        ),
    ]
    for render in (
        lambda: render_copilot(agent, mcp_servers=named),
        lambda: render_pi(agent),
        lambda: render_codex(agent, plugin_id_by_server=None),
    ):
        try:
            warnings.extend(render().warnings)
        except RenderError as error:
            errors.append(str(error))
    return Findings(tuple(dict.fromkeys(errors)), tuple(dict.fromkeys(warnings)))
