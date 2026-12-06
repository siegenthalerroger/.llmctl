"""Add every other harness's files to a bundle APM packed for Claude Code, and the Pi package.

One bundle serves every harness: each reads its own manifest and ignores the
rest. Client files live under a directory named for the client's namespace,
which other clients ignore (Agent Plugins spec section 8). What a bundle holds,
who reads it and what writes it:

    plugins/<name>-<version>/
    ├── .claude-plugin/plugin.json  Claude Code, Desktop, Cowork  APM, moved by relocate_manifest
    ├── .codex-plugin/plugin.json   Codex predating Agent Plugins write_codex_manifest
    ├── plugin.json                 Copilot CLI, current Codex    write_agent_plugin_manifest
    ├── .mcp.json                   Claude, Codex                 APM
    ├── mcp.json                    Agent Plugins clients         write_agent_plugin_mcp
    ├── agents/ skills/ commands/ instructions/                   APM (Claude layout)
    │   └── agents/*.md: plugin MCP tool names added              write_claude_agents
    ├── com.github.copilot/         Copilot only
    │   ├── agents/*.agent.md                                     write_copilot_agents
    │   ├── commands/ rules/                                      copy_copilot_components
    │   └── hooks/hooks.json                                      write_copilot_hooks
    └── com.openai/agents/*.toml    Codex (not yet: #18988)       write_codex_agents

The marketplace root is also the Pi package:

    package.json                    Pi                            write_pi_package
    pi/agents/*.md                  pi-subagents                  write_pi_agents

What goes into each agent copy is `agent_render`'s; this module owns the files.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from . import agent_render, markdown_links, workspace
from .workspace import Log

__all__ = [
    "AGENT_PLUGINS_MCP_SCHEMA",
    "AGENT_PLUGINS_SCHEMA",
    "CODEX_DIR",
    "COPILOT_DIR",
    "PI_AGENTS_DIR",
    "LayoutError",
    "agent_plugin_server",
    "copilot_hooks",
    "mcp_server_plugin_ids",
    "read_claude_manifest",
    "write_agent_copies",
    "write_claude_agents",
    "write_codex_manifest",
    "write_copilot_hooks",
    "write_harness_components",
    "write_json",
    "write_pi_agents",
    "write_pi_package",
]

AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
COPILOT_DIR = "com.github.copilot"
CODEX_DIR = "com.openai"
PI_AGENTS_DIR = Path("pi") / "agents"

# The identity every manifest in a bundle shares, copied from the one APM
# generates so no two of them can describe the same bundle differently.
IDENTITY_KEYS = (
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
)


class LayoutError(Exception):
    """A bundle or marketplace that cannot be laid out for some harness."""


# --- Manifests -------------------------------------------------------------


def read_claude_manifest(bundle_dir: Path) -> dict[str, Any]:
    """The `.claude-plugin/plugin.json` APM generated, which the others derive from."""
    with (bundle_dir / ".claude-plugin" / "plugin.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def _manifest_identity(base: Mapping[str, Any]) -> dict[str, Any]:
    return {key: base[key] for key in IDENTITY_KEYS if key in base}


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def _codex_interface(
    base: Mapping[str, Any], bundle_dir: Path, category: str, *, legacy_manifest: bool
) -> dict[str, Any]:
    """The `interface` block Codex shows in its plugin browser.

    It lists only what Codex loads from a plugin, so never agents or
    instructions. Codex turns commands into skills only when it reads
    `.codex-plugin/plugin.json` (checked on 0.172.0), so commands are listed
    only for that legacy manifest.
    """
    capabilities = []
    if (bundle_dir / "skills").is_dir():
        capabilities.append("Skills")
    if legacy_manifest and (bundle_dir / "commands").is_dir():
        capabilities.append("Commands")
    if (bundle_dir / ".mcp.json").is_file():
        capabilities.append("MCP")
    author = base.get("author") or {}
    interface = {
        "displayName": base.get("displayName") or base.get("name", ""),
        # One authored description, so the subtitle and the details page say
        # the same thing rather than one of them being invented here.
        "shortDescription": base.get("description", ""),
        "longDescription": base.get("description", ""),
        "developerName": author.get("name", "") if isinstance(author, dict) else author,
        "category": category,
        "capabilities": capabilities,
    }
    if "homepage" in base:
        interface["websiteURL"] = base["homepage"]
    return interface


def write_codex_manifest(bundle_dir: Path, base: Mapping[str, Any], *, category: str) -> None:
    """Write the Codex sibling of the packed `.claude-plugin/plugin.json`.

    Current Codex reads the root Agent Plugins manifest first, then this file,
    then `.claude-plugin/plugin.json` -- which has no `interface`, so a bundle
    relying on that fallback shows up without its metadata. This file is kept
    for Codex builds that predate Agent Plugins support. A marketplace entry
    carrying only a name and a source path is deliberately non-installable
    (openai/codex#28789). `base` is the Claude manifest, which it derives from.
    """
    manifest = _manifest_identity(base)
    # Both are supplements to Codex's default discovery, not replacements, and
    # a path that does not resolve is a validation error -- so declare each
    # only when the bundle actually has it.
    if (bundle_dir / "skills").is_dir():
        manifest["skills"] = "./skills/"
    if (bundle_dir / ".mcp.json").is_file():
        manifest["mcpServers"] = "./.mcp.json"
    manifest["interface"] = _codex_interface(base, bundle_dir, category, legacy_manifest=True)
    write_json(bundle_dir / ".codex-plugin" / "plugin.json", manifest)


def write_agent_plugin_manifest(
    bundle_dir: Path, base: Mapping[str, Any], *, category: str, license_expression: str
) -> None:
    """Write the root Agent Plugins 1.0.0 manifest Copilot CLI and Codex prefer.

    1.0.0, not 1.1.0: Codex recognises only 1.0.0 and rejects a plugin that
    declares a version it does not support. The licence is the bundle's full
    expression, the same one `add_licenses` writes into its apm.yml: APM
    refuses an Agent Plugin whose apm.yml and plugin.json disagree on it.
    `base` is the Claude manifest, which it derives from.
    """
    manifest: dict[str, Any] = {"$schema": AGENT_PLUGINS_SCHEMA, **_manifest_identity(base)}
    manifest["license"] = license_expression
    interface = _codex_interface(base, bundle_dir, category, legacy_manifest=False)
    manifest["extensions"] = {CODEX_DIR: {"interface": interface}}
    write_json(bundle_dir / "plugin.json", manifest)


# --- MCP -------------------------------------------------------------------


def mcp_server_plugin_ids(
    packages: Sequence[workspace.Package], marketplace_name: str
) -> dict[str, str]:
    """Every MCP server any package declares -> the `<package>@<marketplace>` contributing it.

    Copilot needs its keys, Codex its values; see `write_harness_components`.
    A server name has one owner across the marketplace: an agent names a server
    as `mcp__<server>`, which cannot say which of two packages it means.
    """
    owners: dict[str, str] = {}
    for package in packages:
        for name in workspace.mcp_server_names(package.manifest):
            if f"mcp__{name}__".startswith(agent_render.CLAUDE_PLUGIN_TOOL_PREFIX):
                raise LayoutError(
                    f"{package.name}: MCP server {name!r} would read as a Claude Code plugin "
                    f"server in an agent's `mcp__{name}`; rename it"
                )
            first = owners.setdefault(name, package.name)
            if first != package.name:
                raise LayoutError(
                    f"MCP server {name!r} is declared by both {first} and {package.name}; "
                    "agents name a server without its package, so the name must be unique"
                )
    return {name: f"{owner}@{marketplace_name}" for name, owner in sorted(owners.items())}


def agent_plugin_server(name: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """One `.mcp.json` server in the closed Agent Plugins `mcp.json` shape."""
    kind = config.get("type", "stdio" if "command" in config else None)
    if kind == "stdio":
        server: dict[str, Any] = {"type": "stdio", "command": config["command"]}
        for key in ("args", "env", "cwd"):
            if config.get(key):
                server[key] = config[key]
        return server
    if kind in ("http", "streamable-http", "sse"):
        if config.get("env_http_headers") or any(
            "${" in str(value) for value in (config.get("headers") or {}).values()
        ):
            raise LayoutError(
                f"MCP server {name!r} sends a header from a secret; Agent Plugins "
                "mcp.json has no way to reference one"
            )
        server = {"type": "sse" if kind == "sse" else "streamable-http", "url": config["url"]}
        if config.get("headers"):
            server["headers"] = config["headers"]
        return server
    raise LayoutError(f"MCP server {name!r} has transport {kind!r}, which mcp.json cannot carry")


def write_agent_plugin_mcp(bundle_dir: Path) -> None:
    """Write the root `mcp.json` Agent Plugins clients read instead of `.mcp.json`."""
    source = bundle_dir / ".mcp.json"
    if not source.is_file():
        return
    with source.open(encoding="utf-8") as handle:
        servers = (json.load(handle) or {}).get("mcpServers") or {}
    write_json(
        bundle_dir / "mcp.json",
        {
            "$schema": AGENT_PLUGINS_MCP_SCHEMA,
            "mcpServers": {
                name: agent_plugin_server(name, config) for name, config in servers.items()
            },
        },
    )


# --- Agents ----------------------------------------------------------------


def _agent_files(source_dir: Path) -> list[Path]:
    """The agent files in a bundle's `agents/`, in the order they are written."""
    return sorted(source_dir.glob("*.md")) if source_dir.is_dir() else []


def write_agent_copies(
    source_dir: Path,
    target_dir: Path,
    suffix: str,
    render: Callable[[agent_render.Agent], agent_render.Rendered],
    *,
    relink: bool,
    log: Log = print,
) -> None:
    """Write one harness's copy of every agent in `source_dir` to `target_dir`.

    Logs the files written and what the harness cannot express. `relink`
    rewrites relative Markdown links for the new location; a TOML copy has
    none. `source_dir` is a bundle's `agents/`, so an error names the bundle
    and the file.
    """
    paths = _agent_files(source_dir)
    if not paths:
        return
    target_dir.mkdir(parents=True, exist_ok=True)
    stems: list[str] = []
    for path in paths:
        stem = agent_render.agent_stem(path)
        try:
            agent = agent_render.parse_agent(path.read_text(encoding="utf-8"), stem=stem)
            rendered = render(agent)
        except agent_render.RenderError as error:
            raise LayoutError(f"{source_dir.parent.name}: {path.name}: {error}") from error
        for warning in rendered.warnings:
            log(f"       warning: {stem}: {warning}")
        text = rendered.text
        if relink:
            text = markdown_links.relink(text, source_dir=source_dir, target_dir=target_dir)
        (target_dir / f"{stem}{suffix}").write_text(text, encoding="utf-8", newline="\n")
        stems.append(stem)
    label = f"{target_dir.parent.name}/{target_dir.name}"
    log(f"       {label}: {', '.join(f'{stem}{suffix}' for stem in stems)}")


def write_claude_agents(
    bundle_dir: Path, plugin_id_by_server: Mapping[str, str], *, log: Log = print
) -> None:
    """Add Claude Code's plugin name for each bundled MCP tool an agent names, in place.

    The other copies are rendered from the same files and skip the added
    names, so the order of the writers does not matter.
    """
    rewritten: list[str] = []
    for path in _agent_files(bundle_dir / "agents"):
        text = path.read_text(encoding="utf-8")
        try:
            rendered = agent_render.render_claude(
                text,
                stem=agent_render.agent_stem(path),
                plugin_id_by_server=plugin_id_by_server,
            )
        except agent_render.RenderError as error:
            raise LayoutError(f"{bundle_dir.name}: {path.name}: {error}") from error
        if rendered.text != text:
            path.write_text(rendered.text, encoding="utf-8", newline="\n")
            rewritten.append(path.name)
    if rewritten:
        log(f"       agents: Claude plugin MCP tool names added to {', '.join(rewritten)}")


def write_copilot_agents(bundle_dir: Path, mcp_servers: Sequence[str], *, log: Log = print) -> None:
    """Write the Copilot copy of every packed agent."""
    write_agent_copies(
        bundle_dir / "agents",
        bundle_dir / COPILOT_DIR / "agents",
        ".agent.md",
        lambda agent: agent_render.render_copilot(agent, mcp_servers=mcp_servers),
        relink=True,
        log=log,
    )


def write_codex_agents(
    bundle_dir: Path, plugin_id_by_server: Mapping[str, str], *, log: Log = print
) -> None:
    """Write each agent as a Codex role TOML.

    `com.openai/` is the Agent Plugins client-extension directory for Codex's
    namespace (Codex already reads `extensions.com.openai` from the manifest).
    Codex does not read agents from a plugin yet; the roles written to
    `com.openai/agents/` are there for when it does. Until then a user copies
    them into `.codex/agents/`.
    """
    write_agent_copies(
        bundle_dir / "agents",
        bundle_dir / CODEX_DIR / "agents",
        ".toml",
        lambda agent: agent_render.render_codex(agent, plugin_id_by_server=plugin_id_by_server),
        relink=False,
        log=log,
    )


# --- Copilot commands, rules and hooks -------------------------------------


def copy_copilot_components(bundle_dir: Path) -> None:
    """Copy commands and instructions where Copilot's Agent Plugins mode reads them.

    Copilot CLI 1.0.117 did not load rules from a plugin when probed, though
    its reference documents the location; they are shipped there regardless,
    so they work the day it does.
    """
    for source_name, copilot_name in (("commands", "commands"), ("instructions", "rules")):
        source_dir = bundle_dir / source_name
        if not source_dir.is_dir():
            continue
        target_dir = bundle_dir / COPILOT_DIR / copilot_name
        target_dir.mkdir(parents=True, exist_ok=True)
        for path in sorted(source_dir.glob("*.md")):
            text = markdown_links.relink(
                path.read_text(encoding="utf-8"), source_dir=source_dir, target_dir=target_dir
            )
            (target_dir / path.name).write_text(text, encoding="utf-8", newline="\n")


def copilot_hooks(claude_hooks: Mapping[str, Any]) -> dict[str, Any]:
    """APM's packed Claude-format hooks.json in Copilot CLI's own hook format.

    ```text
    Claude (APM hooks.json)           -> Copilot (com.github.copilot/hooks/hooks.json)
    hooks.<Event>[group].hooks[hook]  -> {"version": 1, "hooks": {<name>: [entry, ...]}}
    group without matcher             -> <name> = camelCase(<Event>)
    group with matcher                -> <name> = <Event>, entry.matcher
    hook.command                      -> entry.bash, with ${CLAUDE_PLUGIN_ROOT} replaced
                                         by ${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}
    hook.timeout                      -> entry.timeoutSec
    hook.type other than "command"    -> LayoutError
    ```

    Under the Agent Plugins schema Copilot reads plugin hooks only from this
    path; the root file is no longer read. A camelCase event name gets
    Copilot's own payload, which has no `hook_event_name`: that is how the hook
    scripts tell Copilot apart from Claude and Codex. Copilot applies Claude's
    matcher semantics to a PascalCase name, so an event with a matcher keeps
    it. `PLUGIN_ROOT` is the variable the Agent Plugins spec defines.
    """
    events: dict[str, list[dict[str, Any]]] = {}
    for event, groups in (claude_hooks.get("hooks") or {}).items():
        for group in groups or []:
            matcher = group.get("matcher")
            copilot_event = event if matcher else event[:1].lower() + event[1:]
            for hook in group.get("hooks") or []:
                if hook.get("type") != "command":
                    raise LayoutError(
                        f"hook type {hook.get('type')!r} on {event} has no Copilot equivalent"
                    )
                command = str(hook["command"]).replace(
                    "${CLAUDE_PLUGIN_ROOT}", "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}"
                )
                entry: dict[str, Any] = {"type": "command", "bash": command}
                if matcher:
                    entry["matcher"] = matcher
                if "timeout" in hook:
                    entry["timeoutSec"] = hook["timeout"]
                events.setdefault(copilot_event, []).append(entry)
    return {"version": 1, "hooks": events}


def write_copilot_hooks(bundle_dir: Path, base: Mapping[str, Any]) -> None:
    """Write the hooks the Claude manifest `base` declares where Copilot reads them."""
    declared = base.get("hooks")
    if not isinstance(declared, str):
        return
    source = (bundle_dir / declared).resolve()
    if not source.is_file():
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest declares missing hooks {declared}"
        )
    with source.open(encoding="utf-8") as handle:
        hooks = copilot_hooks(json.load(handle))
    write_json(bundle_dir / COPILOT_DIR / "hooks" / "hooks.json", hooks)


# --- One bundle --------------------------------------------------------------


def write_harness_components(
    bundle_dir: Path,
    *,
    category: str,
    license_expression: str,
    plugin_id_by_server: Mapping[str, str],
    log: Log = print,
) -> None:
    """Write every file in the bundle tree above that APM does not.

    `plugin_id_by_server` has three consumers: its keys are the MCP servers a
    restricted Copilot agent keeps (Copilot can only list what it keeps), its
    values the plugin IDs Codex files a server's tool policy under, and whose
    plugin part Claude Code names a bundled server's tools by.
    """
    base = read_claude_manifest(bundle_dir)
    write_codex_manifest(bundle_dir, base, category=category)
    write_agent_plugin_manifest(
        bundle_dir, base, category=category, license_expression=license_expression
    )
    write_agent_plugin_mcp(bundle_dir)
    write_copilot_agents(bundle_dir, tuple(plugin_id_by_server), log=log)
    copy_copilot_components(bundle_dir)
    write_copilot_hooks(bundle_dir, base)
    write_codex_agents(bundle_dir, plugin_id_by_server, log=log)
    write_claude_agents(bundle_dir, plugin_id_by_server, log=log)


# --- Pi --------------------------------------------------------------------
#
# Pi installs a package from the root of a git repository (`pi install
# git:...`) and reads a `pi` key in its package.json; it has no notion of a
# plugin marketplace or of selecting a subdirectory. So the marketplace root
# is itself the Pi package. Its package.json points Pi at every bundle's
# skills and commands by glob. Agents differ: the pi-subagents extension
# reads `pi.subagents.agents`, which takes directories, not globs, so every
# bundle's agents are rendered into one flat directory and agent names must
# be unique across bundles.


def write_pi_agents(marketplace: Path, bundles: Sequence[str], *, log: Log = print) -> None:
    """Render every bundle's agents into the flat directory pi-subagents reads.

    Every name is checked before anything is written, so a clash stops the
    pack before one bundle's copy overwrites another's.
    """
    source_dirs = {bundle: marketplace / "plugins" / bundle / "agents" for bundle in bundles}
    owners: dict[str, str] = {}
    for bundle, source_dir in source_dirs.items():
        for path in _agent_files(source_dir):
            stem = agent_render.agent_stem(path)
            if stem in owners:
                raise LayoutError(
                    f"agent {stem!r} is in both {owners[stem]} and {bundle}; pi-subagents "
                    "has one namespace, so rename one of them"
                )
            owners[stem] = bundle
    agents_dir = marketplace / PI_AGENTS_DIR
    if agents_dir.exists():
        shutil.rmtree(agents_dir)
    agents_dir.mkdir(parents=True)
    for source_dir in source_dirs.values():
        write_agent_copies(
            source_dir, agents_dir, ".md", agent_render.render_pi, relink=True, log=log
        )


def write_pi_package(
    marketplace: Path, catalogue: Mapping[str, Any], marketplace_name: str
) -> None:
    """Write the package.json that makes the marketplace root installable in Pi."""
    package = {
        "name": marketplace_name,
        "version": str(catalogue.get("version", "0.0.0")),
        "private": True,
        "description": str(catalogue.get("description", "")),
        "license": str(catalogue.get("license", "")),
        "keywords": ["pi-package"],
        "pi": {
            "skills": ["./plugins/*/skills"],
            "prompts": ["./plugins/*/commands/*.md"],
            "subagents": {"agents": [f"./{PI_AGENTS_DIR.as_posix()}"]},
        },
    }
    write_json(marketplace / "package.json", package)
