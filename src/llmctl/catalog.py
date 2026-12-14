"""CATALOG.md and llms.txt: what the marketplace holds, read back from what was packed.

Both are written at pack time from the bundles and the Pi package as they sit in
the marketplace, never from the workspace, so they list exactly what a consumer
installs and cannot drift from it.

Which harness receives a component is read from the same output: the manifest
each harness reads, and whether the copy that harness reads exists. The readers
below encode where each harness looks, not what it supports; a harness whose
copy the packer did not write gets no mark. What a harness then does with a copy (Copilot
CLI loading plugin rules, say) is the README's to say, not this file's.
"""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from . import check_frontmatter, workspace
from .harness_layout import CODEX_NAMESPACE, COPILOT_NAMESPACE

__all__ = [
    "CATALOG",
    "HARNESSES",
    "LLMS_TXT",
    "Component",
    "PackedDelivery",
    "Plugin",
    "read_frontmatter",
    "read_marketplace",
    "render_catalog",
    "render_llms_txt",
    "write",
]

CATALOG = "CATALOG.md"
LLMS_TXT = "llms.txt"
HARNESSES = ("Claude", "Copilot", "Codex", "Pi")
# The marks a harness cell can carry.
SHIPPED = "✓"
COPY_BY_HAND = "copy"
VIA_HOOK = "hook"
VIA_EXTENSION = "extension"

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(`\"'])")
SUMMARY_LIMIT = 220


@dataclass(frozen=True, slots=True)
class Component:
    """One skill, agent, prompt, instruction, hook or MCP server in one bundle."""

    kind: str
    name: str
    summary: str
    path: str  # relative to the marketplace root; "" when there is no file of its own
    harnesses: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PackedDelivery:
    """What the packer decided for one bundle that its files alone do not record.

    `prompt_skills` maps a packed command's file name to the skill directory the
    packer also wrote it as, for the harnesses that take prompts only as skills.
    `pi_extension` is the data of the bundle's generated Pi extension, in the
    shape `pi_package.extension_data` returns: the hooks it runs by Claude event
    and command, the hooks it skipped and why, the MCP servers it registers
    (`mcpSourceNames` maps each Pi name to the source name), and the always-on
    instructions it adds.
    """

    prompt_skills: Mapping[str, str] = field(default_factory=dict)
    pi_extension: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Plugin:
    name: str
    version: str
    description: str
    bundle: str  # plugins/<name>-<version>
    components: Sequence[Component]


# --- Reading ---------------------------------------------------------------


def _json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else {}


def read_frontmatter(path: Path) -> dict[str, Any]:
    raw = check_frontmatter.extract(path.read_text(encoding="utf-8"))
    if not raw:
        return {}
    try:
        data = YAML(typ="safe").load(raw)
    except YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def summary_of(description: object) -> str:
    """The first sentence of a description, on one line and bounded."""
    text = " ".join(str(description or "").split())
    first = _SENTENCE_END.split(text, maxsplit=1)[0]
    if len(first) > SUMMARY_LIMIT:
        first = first[: SUMMARY_LIMIT - 1].rsplit(" ", 1)[0] + "…"
    return first


def _dir_of(manifest: Mapping[str, Any], key: str, default: str) -> str:
    """A component path a manifest declares, or its default, without `./` or `/`."""
    value = manifest.get(key, default)
    value = value[0] if isinstance(value, list) and value else value
    return str(value).removeprefix("./").rstrip("/")


@dataclass(frozen=True, slots=True)
class _Bundle:
    """One packed bundle and the manifests its harnesses read."""

    root: Path  # the marketplace
    dir: Path
    claude: Mapping[str, Any]
    agent_plugins: Mapping[str, Any]  # root plugin.json: Copilot, current Codex
    codex: Mapping[str, Any]  # .codex-plugin/plugin.json
    pi: Mapping[str, Any]  # the marketplace package.json's `pi` block
    delivery: PackedDelivery = field(default_factory=PackedDelivery)

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def has(self, *parts: str) -> bool:
        return (self.dir.joinpath(*parts)).exists()

    def pi_globs(self, key: str) -> list[str]:
        globs = self.pi.get(key) or []
        return [str(g).removeprefix("./") for g in (globs if isinstance(globs, list) else [])]

    def pi_matches(self, key: str, path: Path) -> bool:
        """Whether the Pi package's `key` globs load `path`: one covers it and no `!` one does.

        A glob covers a path it matches or a directory above it, so `plugins/*/skills`
        covers each skill directory in it, and `!plugins/p/skills/go` leaves `go` out.
        """
        rel = self.rel(path)

        def covers(glob: str) -> bool:
            return fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(rel, f"{glob}/*")

        globs = self.pi_globs(key)
        included = any(covers(g) for g in globs if not g.startswith("!"))
        excluded = any(covers(g[1:].removeprefix("./")) for g in globs if g.startswith("!"))
        return included and not excluded


def _marks(**cells: str | bool) -> dict[str, str]:
    """Harness cells from `Claude=True, Codex="copy"`-style keywords; False drops one."""
    out = {}
    for harness, value in cells.items():
        if value:
            out[harness] = SHIPPED if value is True else str(value)
    return out


def _skill_marks(b: _Bundle, skill_md: Path) -> dict[str, str]:
    """Which harnesses read the skill at `skill_md`, from the manifests that list skill dirs."""
    parent = skill_md.parent.parent.name
    return _marks(
        Claude=parent == _dir_of(b.claude, "skills", "skills"),
        Copilot=bool(b.agent_plugins) and parent == _dir_of(b.agent_plugins, "skills", "skills"),
        Codex=parent == _dir_of(b.codex, "skills", "") if b.codex else False,
        Pi=b.pi_matches("skills", skill_md.parent),
    )


def _skills(b: _Bundle) -> list[Component]:
    """Every skill, less those the packer wrote from a prompt: those are the prompt's row."""
    found = []
    from_prompts = set(b.delivery.prompt_skills.values())
    skills_dir = _dir_of(b.claude, "skills", "skills")
    for skill_md in sorted(b.dir.glob("*/*/SKILL.md")):
        if skill_md.parent.parent.name == skills_dir and skill_md.parent.name in from_prompts:
            continue
        meta = read_frontmatter(skill_md)
        name = str(meta.get("name") or skill_md.parent.name)
        found.append(
            Component(
                "Skill",
                name,
                summary_of(meta.get("description")),
                b.rel(skill_md),
                _skill_marks(b, skill_md),
            )
        )
    return found


def _agents(b: _Bundle) -> list[Component]:
    found = []
    for agent in sorted((b.dir / _dir_of(b.claude, "agents", "agents")).glob("*.agent.md")):
        stem = agent.name.removesuffix(".agent.md")
        meta = read_frontmatter(agent)
        found.append(
            Component(
                "Agent",
                stem,
                summary_of(meta.get("description")),
                b.rel(agent),
                _marks(
                    Claude=True,
                    Copilot=b.has(COPILOT_NAMESPACE, "agents", agent.name),
                    Codex=b.has(CODEX_NAMESPACE, "agents", f"{stem}.toml") and COPY_BY_HAND,
                    Pi=(b.root / "pi" / "agents" / f"{stem}.md").is_file(),
                ),
            )
        )
    return found


def _prompts(b: _Bundle) -> list[Component]:
    found = []
    for command in sorted((b.dir / _dir_of(b.claude, "commands", "commands")).glob("*.md")):
        meta = read_frontmatter(command)
        marks = _marks(
            Claude=True,
            Copilot=b.has(COPILOT_NAMESPACE, "commands", command.name),
            Pi=b.pi_matches("prompts", command),
        )
        # A prompt the packer also wrote as a skill reaches each harness that reads that skill.
        skill = b.delivery.prompt_skills.get(command.name)
        skill_md = b.dir / _dir_of(b.claude, "skills", "skills") / str(skill) / "SKILL.md"
        if skill and skill_md.is_file():
            marks = {**_skill_marks(b, skill_md), **marks}
        found.append(
            Component(
                "Prompt",
                f"/{command.stem}",
                summary_of(meta.get("description")),
                b.rel(command),
                marks,
            )
        )
    return found


def _hook_commands(hooks: Mapping[str, Any]) -> Iterable[tuple[str, str]]:
    """(event, command) for every command hook in a hooks file, either key casing."""
    for event, groups in (hooks.get("hooks") or {}).items():
        for group in groups or []:
            for hook in (group or {}).get("hooks") or [group]:
                command = (hook or {}).get("command") or (hook or {}).get("bash")
                if command:
                    yield str(event), str(command)


def _hooks(b: _Bundle) -> tuple[list[Component], str]:
    """The bundle's hooks, and the text of every Claude hook command (to spot instructions)."""
    claude_file = b.claude.get("hooks")
    claude = _json(b.dir / _dir_of(b.claude, "hooks", "")) if claude_file else {}
    copilot = _json(b.dir / COPILOT_NAMESPACE / "hooks" / "hooks.json")
    codex_ext = (b.agent_plugins.get("extensions") or {}).get(CODEX_NAMESPACE) or {}
    pi = b.delivery.pi_extension or {}
    pi_runs = {
        (str(event), str(hook.get("command")))
        for event, hooks in (pi.get("hooks") or {}).items()
        for hook in hooks or []
    }
    pi_skips = {
        (str(s.get("event")), str(s.get("command"))): str(s.get("reason"))
        for s in pi.get("skippedHooks") or []
    }
    found, commands = [], []
    for event, command in _hook_commands(claude):
        commands.append(command)
        script = re.search(r"([\w.-]+\.(?:py|sh|js|ps1|mjs))\b", command)
        adds = re.findall(r"([\w-]+)\.instructions\.md", command)
        summary = (
            "Adds the {} instructions to each session.".format(", ".join(adds)) if adds else ""
        )
        if (event, command) in pi_skips:
            summary = f"{summary} Not on Pi: {pi_skips[(event, command)]}.".strip()
        found.append(
            Component(
                "Hook",
                f"{event}: {script[1] if script else 'command'}",
                summary,
                "",
                _marks(
                    Claude=True,
                    Copilot=bool(copilot),
                    Codex=bool(codex_ext.get("hooks")),
                    Pi=(event, command) in pi_runs,
                ),
            )
        )
    return found, "\n".join(commands)


def _instructions(b: _Bundle, hook_text: str) -> list[Component]:
    found = []
    for path in sorted((b.dir / "instructions").glob("*.instructions.md")):
        meta = read_frontmatter(path)
        scope = meta.get("applyTo")
        summary = summary_of(meta.get("description"))
        where = f"Files matching `{scope}`." if scope else "Every session (always-on)."
        found.append(
            Component(
                "Instruction",
                path.name.removesuffix(".instructions.md"),
                f"{summary} {where}".strip(),
                b.rel(path),
                _marks(
                    Claude=path.name in hook_text and VIA_HOOK,
                    Copilot=b.has(COPILOT_NAMESPACE, "rules", path.name),
                    Pi=not scope
                    and bool((b.delivery.pi_extension or {}).get("instructions"))
                    and VIA_EXTENSION,
                ),
            )
        )
    return found


def _mcp_servers(b: _Bundle) -> list[Component]:
    claude = _json(b.dir / _dir_of(b.claude, "mcpServers", ".mcp.json"))
    agent_plugins = _json(b.dir / "mcp.json")
    codex = _json(b.dir / _dir_of(b.codex, "mcpServers", "")) if b.codex.get("mcpServers") else {}
    pi = b.delivery.pi_extension
    pi_sources = (pi or {}).get("mcpSourceNames") or {}
    found = []
    servers = claude.get("mcpServers") or {}
    for name in sorted(servers):
        config = servers[name] or {}
        if config.get("url"):
            summary = f"{config.get('type', 'http')}: {config['url']}"
        else:
            summary = "stdio: `{}`".format(
                " ".join([str(config.get("command", "")), *map(str, config.get("args") or [])])
            )
        found.append(
            Component(
                "MCP server",
                name,
                summary,
                "",
                _marks(
                    Claude=True,
                    Copilot=name in (agent_plugins.get("mcpServers") or {}),
                    Codex=name in (codex.get("mcpServers") or {}),
                    Pi=_pi_server_mark(name, pi_sources),
                ),
            )
        )
    return found


def _pi_server_mark(name: str, sources: Mapping[str, str]) -> str | bool:
    """✓ when the Pi extension registers `name`, `as <pi name>` when it renamed it.

    `sources` is the extension data's `mcpSourceNames`: each registered Pi name
    mapped to the name its package declares.
    """
    pi_names = [pi for pi, source in sources.items() if source == name]
    if not pi_names:
        return False
    return True if pi_names[0] == name else f"as `{pi_names[0]}`"


READERS: tuple[Callable[[_Bundle], list[Component]], ...] = (
    _skills,
    _agents,
    _prompts,
)


def read_marketplace(
    marketplace: Path,
    bundles: Sequence[str],
    delivery: Mapping[str, PackedDelivery] | None = None,
) -> list[Plugin]:
    """Every bundle under `plugins/`, in the order given, with its components.

    `delivery` maps a bundle directory to what the packer decided for it beyond
    its files (`PackedDelivery`); a bundle without an entry is read from its files alone.
    """
    delivery = delivery or {}
    pi = _json(marketplace / "package.json").get("pi") or {}
    plugins = []
    for bundle in bundles:
        bundle_dir = marketplace / "plugins" / bundle
        claude = _json(bundle_dir / ".claude-plugin" / "plugin.json")
        b = _Bundle(
            root=marketplace,
            dir=bundle_dir,
            claude=claude,
            agent_plugins=_json(bundle_dir / "plugin.json"),
            codex=_json(bundle_dir / ".codex-plugin" / "plugin.json"),
            pi=pi,
            delivery=delivery.get(bundle, PackedDelivery()),
        )
        components = [c for reader in READERS for c in reader(b)]
        hooks, hook_text = _hooks(b)
        components += _instructions(b, hook_text) + hooks + _mcp_servers(b)
        plugins.append(
            Plugin(
                name=str(claude.get("name") or bundle),
                version=str(claude.get("version") or ""),
                description=" ".join(str(claude.get("description") or "").split()),
                bundle=f"plugins/{bundle}",
                components=components,
            )
        )
    return plugins


# --- Rendering -------------------------------------------------------------


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render_catalog(plugins: Sequence[Plugin]) -> str:
    lines = [
        "# Catalogue",
        "",
        "Every plugin in this marketplace and what it carries: skills, agents, prompts, "
        "instructions, hooks and MCP servers, one line each. Generated by "
        "llmctl-pack-marketplace from the packed bundles; do not edit here.",
        "",
        f"A harness column is marked where the bundle carries the copy that harness reads: "
        f"`{SHIPPED}` it is installed with the plugin, `{COPY_BY_HAND}` you copy the file "
        f"yourself, `{VIA_HOOK}` it arrives through the plugin's session-start hook, "
        f"`{VIA_EXTENSION}` the plugin's generated Pi extension adds it. "
        "What each harness then loads is in the README's "
        "[What to expect](README.md#what-to-expect).",
        "",
        "| Plugin | Version | Skills | Agents | Prompts |",
        "| --- | --- | --- | --- | --- |",
    ]
    for plugin in plugins:
        counts = [sum(c.kind == kind for c in plugin.components) for kind in KINDS[:3]]
        lines.append(
            f"| [`{plugin.name}`](#{plugin.name}) | {plugin.version} | "
            + " | ".join(map(str, counts))
            + " |"
        )
    for plugin in plugins:
        lines += ["", f"## {plugin.name}", "", f"{plugin.version}. {plugin.description}"]
        for kind in KINDS:
            rows = [c for c in plugin.components if c.kind == kind]
            if not rows:
                continue
            lines += [
                "",
                f"### {PLURALS[kind]}",
                "",
                f"| {kind} | What it does | " + " | ".join(HARNESSES) + " |",
                "| --- | --- | " + " | ".join("---" for _ in HARNESSES) + " |",
            ]
            for c in rows:
                name = f"[`{c.name}`]({c.path})" if c.path else f"`{c.name}`"
                marks = " | ".join(c.harnesses.get(h, "") for h in HARNESSES)
                lines.append(f"| {name} | {_cell(c.summary)} | {marks} |")
    return "\n".join(lines).rstrip() + "\n"


KINDS = ("Skill", "Agent", "Prompt", "Instruction", "Hook", "MCP server")
PLURALS = {
    "Skill": "Skills",
    "Agent": "Agents",
    "Prompt": "Prompts",
    "Instruction": "Instructions",
    "Hook": "Hooks",
    "MCP server": "MCP servers",
}


def render_llms_txt(name: str, description: str, plugins: Sequence[Plugin]) -> str:
    """An llms.txt (llmstxt.org): a summary, then link lists an agent can follow."""
    lines = [
        f"# {name}",
        "",
        f"> {description}" if description else "> A plugin marketplace.",
        "",
        "Plugins for Claude Code, GitHub Copilot, Codex and Pi. Each plugin is a directory "
        "under plugins/; links are relative to this file.",
        "",
        "## Docs",
        "",
        "- [README](README.md): how to install the plugins on each harness",
        f"- [Catalogue]({CATALOG}): every component and which harness receives it",
        "- [Changelog](CHANGELOG.md): what changed in each plugin's recent releases",
        "- [Always-on instructions](ALWAYS_ON_INSTRUCTIONS.md): text to paste where no "
        "plugin hook runs",
        "",
        "## Plugins",
        "",
    ]
    lines += [f"- [{p.name}]({p.bundle}/): {p.description}" for p in plugins]
    for kind in ("Skill", "Agent", "Prompt"):
        lines += ["", f"## {PLURALS[kind]}", ""]
        for plugin in plugins:
            lines += [
                f"- [{plugin.name}:{c.name}]({c.path}): {c.summary}"
                for c in plugin.components
                if c.kind == kind
            ]
    lines += ["", "## Optional", "", "- [Third-party notices](THIRD-PARTY-NOTICES.md)"]
    return "\n".join(lines) + "\n"


def write(
    marketplace: Path,
    bundles: Sequence[str],
    delivery: Mapping[str, PackedDelivery] | None = None,
) -> None:
    """Write CATALOG.md and llms.txt into `marketplace`, from its bundles and apm.yml."""
    plugins = read_marketplace(marketplace, bundles, delivery)
    catalogue = workspace.read_yaml(marketplace / "apm.yml") or {}
    market = catalogue.get("marketplace") or {}
    (marketplace / CATALOG).write_text(render_catalog(plugins), encoding="utf-8")
    (marketplace / LLMS_TXT).write_text(
        render_llms_txt(
            str(catalogue.get("name") or marketplace.name),
            str(market.get("description") or catalogue.get("description") or ""),
            plugins,
        ),
        encoding="utf-8",
    )
