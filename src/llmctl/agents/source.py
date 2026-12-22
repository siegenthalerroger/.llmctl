"""Read one agent source file into an `Agent`: frontmatter, body and tool restriction.

The restriction is parsed here, once, and each frontmatter value is read
through one function that checks it against the harness it is for
(`agent_vocabulary`), so the frontmatter gate and every renderer work from the
same interpretation of the file. Everything here is pure: text in, an `Agent`
or a `RenderError` out.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from llmctl.core.errors import LlmctlError

from .vocabulary import (
    CLAUDE_MODEL,
    CLAUDE_PLUGIN_TOOL_PREFIX,
    CLAUDE_TOOLS,
    EFFORTS,
    MCP_TOOL_NAME,
    MODEL_ID,
    Harness,
)

__all__ = [
    "Agent",
    "McpGrant",
    "McpRef",
    "RenderError",
    "Restrictions",
    "agent_stem",
    "frontmatter_span",
    "mcp_grants",
    "parse_agent",
    "parse_name_list",
    "parse_restrictions",
    "read_codex_model",
    "read_copilot_models",
    "read_description",
    "read_effort",
    "read_include_custom_instructions",
]


class RenderError(LlmctlError):
    """A source agent that cannot be rendered faithfully for some harness."""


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


_FRONTMATTER_FENCE: Final = re.compile(r"^---[ \t]*(?=\r?$)", re.MULTILINE)


def frontmatter_span(text: str) -> tuple[int, int, int]:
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
    start, end, body_start = frontmatter_span(normalised)
    try:
        meta = YAML(typ="safe").load(normalised[start:end]) or {}
    except YAMLError as error:
        raise RenderError(f"frontmatter is not valid YAML: {error}") from error
    if not isinstance(meta, dict):
        raise RenderError("frontmatter is not a YAML mapping")
    return Agent.from_meta(meta, stem=stem, body=normalised[body_start:], source=text)


def parse_name_list(value: object, *, field: str) -> list[str]:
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
    match = MCP_TOOL_NAME.match(name)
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
    listed = parse_name_list(meta.get("tools"), field="tools")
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
    for name in parse_name_list(meta.get("disallowedTools"), field="disallowedTools"):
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


def _declared_models(meta: Mapping[str, object], harness: Harness) -> object:
    """`metadata.models.<harness>` as written, or None."""
    metadata = meta.get("metadata")
    models = metadata.get("models") if isinstance(metadata, dict) else None
    return models.get(harness) if isinstance(models, dict) else None


def read_description(meta: Mapping[str, object]) -> str:
    """`description` without surrounding whitespace, which a `>` or `|` scalar ends in."""
    value = meta.get("description")
    if not isinstance(value, str) or not value.strip():
        raise RenderError(f"`description` must be a non-empty string, not {value!r}")
    return value.strip()


def read_effort(meta: Mapping[str, object], harness: Harness) -> str | None:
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


def read_include_custom_instructions(meta: Mapping[str, object]) -> bool | None:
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


def read_copilot_models(meta: Mapping[str, object]) -> list[str]:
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


def read_codex_model(meta: Mapping[str, object]) -> str | None:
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
