"""Add every other harness's files to a bundle APM packed for Claude Code.

One bundle serves every harness: each reads its own manifest and ignores the
rest. Client files live under a directory named for the client's namespace
(`COPILOT_NAMESPACE`, `CODEX_NAMESPACE`), which other clients ignore (Agent
Plugins spec section 8). What a bundle holds, who reads it and what writes it:

    plugins/<name>/
    ├── .claude-plugin/plugin.json  Claude Code, Desktop, Cowork  APM, moved by relocate_manifest
    ├── .codex-plugin/plugin.json   Codex predating Agent Plugins write_codex_manifest
    ├── plugin.json                 Copilot CLI, current Codex    write_agent_plugin_manifest
    ├── .mcp.json                   Claude, Codex                 APM
    ├── mcp.json                    Agent Plugins clients         write_agent_plugin_mcp
    ├── hooks.json hooks/scripts/   Claude, Codex (via plugin.json) APM
    ├── agents/ skills/ commands/ instructions/                   APM (Claude layout)
    ├── skills/<prompt>/            every harness but Claude      write_prompt_skills
    ├── com.github.copilot/         Copilot only
    │   ├── agents/*.agent.md                                     write_copilot_agents
    │   ├── lsp.json                                              write_lsp_servers
    │   ├── rules/                                                copy_copilot_rules
    │   └── hooks/hooks.json                                      write_copilot_hooks
    └── com.openai/agents/*.toml    Codex (not yet: #18988)       write_codex_agents

The marketplace root is also the Pi package, which `pi_package` writes. What
goes into each agent copy is `agent_render`'s; this module owns the files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from . import agent_render, agent_source, agent_vocabulary, markdown_links, workspace
from .cli_options import Log
from .errors import LlmctlError
from .markdown_frontmatter import frontmatter_block

__all__ = [
    "AGENT_PLUGINS_MCP_SCHEMA",
    "AGENT_PLUGINS_SCHEMA",
    "CODEX_NAMESPACE",
    "CODEX_SKILL_POLICY",
    "COPILOT_NAMESPACE",
    "LAYOUT",
    "AgentFile",
    "AgentTarget",
    "LayoutError",
    "McpServerOwners",
    "agent_plugin_server",
    "claude_mcp_user_config",
    "codex_hooks_path",
    "copilot_hooks",
    "declared_hooks",
    "prompt_skill_name",
    "prompt_skill_names",
    "read_agents",
    "read_claude_manifest",
    "render_prompt_skill",
    "rewrite_claude_agent_tool_names",
    "write_agent_copies",
    "write_claude_mcp_secrets",
    "write_codex_manifest",
    "write_copilot_hooks",
    "write_harness_components",
    "write_json",
    "write_lsp_servers",
    "write_prompt_skills",
]

# The shape of what the packer writes into a bundle beside the package's own
# content. Raise it in the commit that changes that shape: a release tag records
# the layout it was packed with (`Packer-Layout:` in its annotation), and every
# package whose last tag records an older one is released again
# (`versions.LayoutChange`), so a layout change reaches every bundle at a new
# version rather than only the packages that happen to change next.
#   0  tags cut before the layout was recorded
#   1  root Agent Plugins manifest and mcp.json, com.github.copilot/ and
#      com.openai/ copies, one licence expression across every manifest
#   2  the root manifest declares the bundle's hooks for Codex; each prompt is
#      also a user-invoked skill, and com.github.copilot/commands/ is gone;
#      the Claude manifest carries MCP secrets as sensitive userConfig
#   3  the Claude manifest declares the bundle's language servers inline, where
#      `.lsp.json` at the root is gone; Copilot CLI reads its own namespace's
#      `lsp.json`, since the root plugin.json declares the Agent Plugins 1.0 schema
#   4  bundles at stable plugins/<name>/ instead of plugins/<name>-<version>/
LAYOUT = 4

# What a user or consumer must edit once a layout is released, keyed by the layout
# that made the edit necessary. A package re-released for layouts after its last tag
# carries every note in that range in its release notes, so the changelogs say what
# to do as well as that the content did not change.
LAYOUT_NOTES: dict[int, str] = {
    4: (
        "**Migration.** Bundles moved from `plugins/<name>-<version>/` to `plugins/<name>/`, "
        "and nothing else about them changed. Each path that named the versioned folder "
        "needs one edit:\n\n"
        "- **Pi.** In `~/.pi/agent/settings.json`, change each `plugins/<name>-*/**` pattern "
        "to `plugins/<name>/**`, and each exclusion `!plugins/<name>-<version>/…` to "
        "`!plugins/<name>/…`. An exclusion that still names the versioned folder matches "
        "nothing and silently stops excluding. After you update the filters and the checkout, "
        "reload or restart Pi once: the extension it loaded before still names the "
        "versioned folder.\n"
        "- **Codex.** If you installed with a sparse checkout naming "
        "`plugins/llmctl-<name>-<version>`, change that entry to `plugins/llmctl-<name>` in "
        "`[marketplaces.llmctl-marketplace].sparse_paths` in Codex's `config.toml`, keep "
        "`.agents/plugins`, and run `codex plugin marketplace upgrade`. Without the change "
        'the upgrade fails with "plugin source path is not a directory", and a retry keeps '
        "the plugin on its old version.\n"
        "- **APM.** A consumer `apm.yml` that names a bundle here by "
        "`plugins/llmctl-<name>-<version>` needs that path changed. `apm update` rewrites "
        "it only when the project's `apm.lock.yaml` records the dependency as installed from "
        "this marketplace. Without such a lock entry, as in a fresh copy with only its "
        "`apm.yml`, both `apm install` and `apm update` fail on the old path: edit the "
        "dependency's `path` to `plugins/llmctl-<name>` and run `apm install`. A local path "
        "dependency always needs that edit."
    ),
}

AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
# The Agent Plugins client namespaces: each client's `extensions` key in the
# manifest, and the bundle directory holding its own files.
COPILOT_NAMESPACE = "com.github.copilot"
CODEX_NAMESPACE = "com.openai"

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


class LayoutError(LlmctlError):
    """A bundle or marketplace that cannot be laid out for some harness."""


# --- Manifests -------------------------------------------------------------


def read_claude_manifest(bundle_dir: Path) -> dict[str, Any]:
    """The `.claude-plugin/plugin.json` APM generated, which the others derive from."""
    with (bundle_dir / ".claude-plugin" / "plugin.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def set_license(bundle_dir: Path, license_expression: str) -> dict[str, Any]:
    """Give the Claude manifest the bundle's full licence expression, and return it.

    APM copies the package's own `license` (the repo defaults), which says
    nothing of a vendored Apache-2.0 skill. Every other manifest derives its
    identity from this one, so setting it here makes all of them agree with
    the bundle's apm.yml.
    """
    manifest = read_claude_manifest(bundle_dir)
    manifest["license"] = license_expression
    write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)
    return manifest


def _manifest_identity(base: Mapping[str, Any]) -> dict[str, Any]:
    return {key: base[key] for key in IDENTITY_KEYS if key in base}


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def _interface_block(
    base: Mapping[str, Any], bundle_dir: Path, category: str, *, lists_commands: bool
) -> dict[str, Any]:
    """The `interface` block Codex shows in its plugin browser, from either manifest.

    It lists only what Codex loads from a plugin, so never agents or
    instructions. Codex turns commands into skills only when it reads
    `.codex-plugin/plugin.json` (checked on 0.172.0), so only that manifest
    lists them.
    """
    capabilities = []
    if (bundle_dir / "skills").is_dir():
        capabilities.append("Skills")
    if lists_commands and (bundle_dir / "commands").is_dir():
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
    manifest["interface"] = _interface_block(base, bundle_dir, category, lists_commands=True)
    write_json(bundle_dir / ".codex-plugin" / "plugin.json", manifest)


def write_agent_plugin_manifest(
    bundle_dir: Path, base: Mapping[str, Any], *, category: str, license_expression: str
) -> None:
    """Write the root Agent Plugins 1.0.0 manifest Copilot CLI and Codex prefer.

    Codex takes from it only what `extensions.com.openai` names beyond skills
    and MCP, so the bundle's hooks are declared there too.

    1.0.0, not 1.1.0: Codex recognises only 1.0.0 and rejects a plugin that
    declares a version it does not support. The licence is the bundle's full
    expression, the same one `add_licenses` writes into its apm.yml: APM
    refuses an Agent Plugin whose apm.yml and plugin.json disagree on it.
    `base` is the Claude manifest, which it derives from.
    """
    manifest: dict[str, Any] = {"$schema": AGENT_PLUGINS_SCHEMA, **_manifest_identity(base)}
    manifest["license"] = license_expression
    codex: dict[str, Any] = {
        "interface": _interface_block(base, bundle_dir, category, lists_commands=False)
    }
    if (hooks := declared_hooks(bundle_dir, base)) is not None:
        codex["hooks"] = codex_hooks_path(bundle_dir, hooks)
    manifest["extensions"] = {CODEX_NAMESPACE: codex}
    write_json(bundle_dir / "plugin.json", manifest)


def codex_hooks_path(bundle_dir: Path, hooks: Path) -> str:
    """`hooks` as the `./`-relative path Codex requires of a manifest path.

    Under a root Agent Plugins manifest Codex loads plugin hooks only from
    `extensions.com.openai.hooks`, and ignores a path not starting with `./`.
    It reads the Claude-format file APM packs unchanged: the same event map, and
    it exports `CLAUDE_PLUGIN_ROOT` (and `PLUGIN_ROOT`) to the hook's shell
    (openai/codex `plugin-materialization/src/agent_plugin_manifest.rs`,
    `hooks/src/engine/discovery.rs`).
    """
    return "./" + hooks.relative_to(bundle_dir.resolve()).as_posix()


# --- MCP -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class McpServerOwners:
    """Every MCP server some package declares, and the plugin that contributes it.

    A restricted Copilot agent keeps the servers by name (Copilot can only list
    what it keeps); a Codex role files a server's tool policy under its
    `<package>@<marketplace>` plugin ID, and Claude Code names a bundled
    server's tools by that ID's plugin part.
    """

    plugin_id_by_server: Mapping[str, str]

    @property
    def server_names(self) -> tuple[str, ...]:
        return tuple(self.plugin_id_by_server)

    @classmethod
    def from_packages(
        cls, packages: Sequence[workspace.Package], marketplace_name: str
    ) -> McpServerOwners:
        """The owner of every server `packages` declare; LayoutError on an unusable name."""
        owners: dict[str, str] = {}
        for package in packages:
            for name in workspace.mcp_server_names(package.manifest):
                if _reads_as_claude_plugin_server(name):
                    raise LayoutError(
                        f"{package.name}: MCP server {name!r} would read as a Claude Code plugin "
                        f"server in an agent's `mcp__{name}`; rename it"
                    )
                _claim_server(owners, name, package.name)
        return cls({name: f"{owner}@{marketplace_name}" for name, owner in sorted(owners.items())})


def _reads_as_claude_plugin_server(name: str) -> bool:
    """Whether an agent's `mcp__<name>...` would start like Claude Code's plugin tool names."""
    return f"mcp__{name}__".startswith(agent_vocabulary.CLAUDE_PLUGIN_TOOL_PREFIX)


def _claim_server(owners: dict[str, str], name: str, package: str) -> None:
    """Record `package` as the owner of server `name`; agents name a server without its package."""
    first = owners.setdefault(name, package)
    if first != package:
        raise LayoutError(
            f"MCP server {name!r} is declared by both {first} and {package}; "
            "agents name a server without its package, so the name must be unique"
        )


def _references_secret(config: Mapping[str, Any]) -> bool:
    """Whether a remote server sends a header from a secret, which mcp.json cannot reference."""
    return bool(config.get("env_http_headers")) or any(
        "${" in str(value) for value in (config.get("headers") or {}).values()
    )


def _required(name: str, config: Mapping[str, Any], key: str, kind: str) -> Any:
    if not config.get(key):
        raise LayoutError(f"MCP server {name!r} is {kind} but has no `{key}`")
    return config[key]


def agent_plugin_server(name: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """One `.mcp.json` server in the closed Agent Plugins `mcp.json` shape."""
    kind = config.get("type", "stdio" if "command" in config else None)
    if kind == "stdio":
        server: dict[str, Any] = {
            "type": "stdio",
            "command": _required(name, config, "command", kind),
        }
        for key in ("args", "env", "cwd"):
            if config.get(key):
                server[key] = config[key]
        return server
    if kind in ("http", "streamable-http", "sse"):
        if _references_secret(config):
            raise LayoutError(
                f"MCP server {name!r} sends a header from a secret; Agent Plugins "
                "mcp.json has no way to reference one"
            )
        server = {
            "type": "sse" if kind == "sse" else "streamable-http",
            "url": _required(name, config, "url", kind),
        }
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


# A secret placeholder in an apm.yml server: `${VAR}`, or APM's `${env:VAR}`.
_SECRET_PLACEHOLDER = re.compile(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}")


def _secret_fields(config: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]] | None:
    """The block of an apm.yml server that carries secrets, `headers` or `env`, if any."""
    for key in ("headers", "env"):
        block = config.get(key) or {}
        if any(_SECRET_PLACEHOLDER.search(str(value)) for value in block.values()):
            return key, block
    return None


def claude_mcp_user_config(
    packed: Mapping[str, Mapping[str, Any]], sources: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The Claude `userConfig` and inline `mcpServers` that carry each server's secrets.

    `apm pack` drops every `headers` and `env` block, so a packed server that
    needs a credential has none (`packed` is the bundle's `.mcp.json` servers,
    `sources` the package's `dependencies.mcp`). For each source server with a
    `${VAR}` in its headers or env, Claude gets the packed server again with
    that block restored and every `${VAR}` replaced by `${user_config.var}`,
    and one sensitive option per variable, which Claude Code asks for when the
    plugin is enabled and keeps in its credential store. Each defaults to
    empty, which is sent as an empty value: Cowork, which asks for nothing,
    would otherwise drop the server (Claude's platform-support table). The
    inline server overrides the `.mcp.json` one of the same name; `.mcp.json`
    keeps no secret because Codex builds without Agent Plugins support read it
    too. Observed on Claude Code 2.1.346.
    """
    options: dict[str, Any] = {}
    servers: dict[str, Any] = {}
    for source in sources:
        name = str(source.get("name") or "")
        found = _secret_fields(source)
        if found is None or name not in packed:
            continue
        key, block = found

        def option(match: re.Match[str], *, server: str = name, field: str = key) -> str:
            variable = match.group(1)
            option_key = variable.lower()
            options.setdefault(
                option_key,
                {
                    "type": "string",
                    "title": variable,
                    "description": f"Sent to the {server} MCP server ({field}). "
                    "Leave empty to use the server without it.",
                    "sensitive": True,
                    # Cowork never asks for a value and drops a server whose
                    # option has no default; empty keeps it, unauthenticated.
                    "default": "",
                },
            )
            return f"${{user_config.{option_key}}}"

        restored = {k: _SECRET_PLACEHOLDER.sub(option, str(v)) for k, v in block.items()}
        servers[name] = {**packed[name], key: restored}
    return options, servers


def write_claude_mcp_secrets(bundle_dir: Path, sources: Sequence[Mapping[str, Any]]) -> None:
    """Give the Claude manifest the `userConfig` and servers `claude_mcp_user_config` derives."""
    mcp = bundle_dir / ".mcp.json"
    if not sources or not mcp.is_file():
        return
    with mcp.open(encoding="utf-8") as handle:
        packed = (json.load(handle) or {}).get("mcpServers") or {}
    options, servers = claude_mcp_user_config(packed, sources)
    if not servers:
        return
    manifest = read_claude_manifest(bundle_dir)
    if "userConfig" in manifest or "mcpServers" in manifest:
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest already declares userConfig or "
            "mcpServers; the packer cannot add the MCP secrets beside them"
        )
    manifest["userConfig"] = options
    manifest["mcpServers"] = servers
    write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)


# --- Language servers ------------------------------------------------------


def copilot_lsp_server(name: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """One `lsp.json` server in Copilot CLI's shape, from an APM `.lsp.json` entry."""
    for key in ("command", "extensionToLanguage"):
        if not config.get(key):
            raise LayoutError(f"language server {name!r} has no `{key}`")
    server: dict[str, Any] = {
        "command": config["command"],
        "fileExtensions": config["extensionToLanguage"],
    }
    for key in ("args", "env", "initializationOptions"):
        if config.get(key):
            server[key] = config[key]
    return server


def write_lsp_servers(bundle_dir: Path) -> None:
    """Move APM's root `.lsp.json` into the Claude manifest and write Copilot's `lsp.json`.

    Claude Code reads `lspServers` inline from plugin.json, where its validator
    checks every key. Copilot reads only `com.github.copilot/lsp.json` once the
    root plugin.json declares the Agent Plugins schema, and it warns about a root
    `.lsp.json` it cannot read, so the Claude file goes.
    """
    source = bundle_dir / ".lsp.json"
    if not source.is_file():
        return
    with source.open(encoding="utf-8") as handle:
        servers = json.load(handle) or {}
    source.unlink()
    manifest = read_claude_manifest(bundle_dir)
    if "lspServers" in manifest:
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest already declares lspServers; "
            "the packer cannot move APM's .lsp.json beside them"
        )
    manifest["lspServers"] = servers
    write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)
    write_json(
        bundle_dir / COPILOT_NAMESPACE / "lsp.json",
        {
            "lspServers": {
                name: copilot_lsp_server(name, config) for name, config in servers.items()
            },
        },
    )


# --- Agents ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AgentFile:
    """One agent file in a bundle's `agents/`, parsed."""

    path: Path
    agent: agent_source.Agent

    @property
    def label(self) -> str:
        """`<bundle>: <file>`, which an error about the file starts with."""
        return f"{self.path.parent.parent.name}: {self.path.name}"


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentTarget:
    """Where one harness's copy of each agent goes, and how it is made."""

    directory: Path
    suffix: str
    render: Callable[[agent_source.Agent], agent_render.Rendered]
    rewrites_links: bool  # a Markdown copy; its relative links are rewritten for the new place


def read_agents(source_dir: Path) -> list[AgentFile]:
    """Every agent in a bundle's `agents/`, parsed once, in the order copies are written.

    Two files whose names reduce to one stem (`a.md`, `a.agent.md`) are refused:
    every copy is named by the stem, so one would overwrite the other.
    """
    if not source_dir.is_dir():
        return []
    found: list[AgentFile] = []
    by_stem: dict[str, Path] = {}
    for path in sorted(source_dir.glob("*.md")):
        stem = agent_source.agent_stem(path)
        if (other := by_stem.setdefault(stem, path)) != path:
            raise LayoutError(
                f"{source_dir.parent.name}: {other.name} and {path.name} are both agent "
                f"{stem!r}, and every harness names its copy by that; rename one"
            )
        try:
            agent = agent_source.parse_agent(path.read_text(encoding="utf-8"), stem=stem)
        except agent_source.RenderError as error:
            raise LayoutError(f"{source_dir.parent.name}: {path.name}: {error}") from error
        found.append(AgentFile(path, agent))
    return found


def _write_relinked(text: str, *, source_dir: Path, target: Path, rewrites_links: bool) -> None:
    """Write `text` to `target`, its relative links rewritten when it is Markdown."""
    if rewrites_links:
        text = markdown_links.relink(text, source_dir=source_dir, target_dir=target.parent)
    target.write_text(text, encoding="utf-8", newline="\n")


def write_agent_copies(
    agents: Sequence[AgentFile], target: AgentTarget, *, log: Log = print
) -> None:
    """Write one harness's copy of every agent, logging the files and what it cannot express."""
    if not agents:
        return
    target.directory.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for source in agents:
        try:
            rendered = target.render(source.agent)
        except agent_source.RenderError as error:
            raise LayoutError(f"{source.label}: {error}") from error
        for warning in rendered.warnings:
            log(f"       warning: {source.agent.stem}: {warning}")
        name = f"{source.agent.stem}{target.suffix}"
        _write_relinked(
            rendered.text,
            source_dir=source.path.parent,
            target=target.directory / name,
            rewrites_links=target.rewrites_links,
        )
        names.append(name)
    log(f"       {target.directory.parent.name}/{target.directory.name}: {', '.join(names)}")


def rewrite_claude_agent_tool_names(
    agents: Sequence[AgentFile], owners: McpServerOwners, *, log: Log = print
) -> None:
    """Add Claude Code's plugin name for each bundled MCP tool to APM's agent files, in place."""
    rewritten: list[str] = []
    for source in agents:
        try:
            rendered = agent_render.render_claude(
                source.agent, plugin_id_by_server=owners.plugin_id_by_server
            )
        except agent_source.RenderError as error:
            raise LayoutError(f"{source.label}: {error}") from error
        if rendered.text != source.agent.source:
            source.path.write_text(rendered.text, encoding="utf-8", newline="")
            rewritten.append(source.path.name)
    if rewritten:
        log(f"       agents: Claude plugin MCP tool names added to {', '.join(rewritten)}")


def write_copilot_agents(
    bundle_dir: Path, agents: Sequence[AgentFile], owners: McpServerOwners, *, log: Log = print
) -> None:
    """Write the Copilot copy of every packed agent."""
    target = AgentTarget(
        directory=bundle_dir / COPILOT_NAMESPACE / "agents",
        suffix=".agent.md",
        render=lambda agent: agent_render.render_copilot(agent, mcp_servers=owners.server_names),
        rewrites_links=True,
    )
    write_agent_copies(agents, target, log=log)


def write_codex_agents(
    bundle_dir: Path, agents: Sequence[AgentFile], owners: McpServerOwners, *, log: Log = print
) -> None:
    """Write each agent as a Codex role file.

    `com.openai/` is the Agent Plugins client-extension directory for Codex's
    namespace (Codex already reads `extensions.com.openai` from the manifest).
    Codex does not read agents from a plugin yet; the role files written to
    `com.openai/agents/` are there for when it does. Until then a user copies
    them into `.codex/agents/`.
    """
    target = AgentTarget(
        directory=bundle_dir / CODEX_NAMESPACE / "agents",
        suffix=".toml",
        render=lambda agent: agent_render.render_codex(
            agent, plugin_id_by_server=owners.plugin_id_by_server
        ),
        rewrites_links=False,
    )
    write_agent_copies(agents, target, log=log)


# --- Prompts as skills -----------------------------------------------------

# A skill name as the Agent Skills spec allows it, which is also its directory.
_SKILL_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SKILL_NAME_MAX = 64
# Frontmatter a prompt carries that a skill copy keeps; every other key (`agent`,
# Claude's `skills` preload) has no skill equivalent.
_PROMPT_KEYS_KEPT = ("description", "argument-hint", "license", "metadata")
# Codex's per-skill sidecar: implicit invocation off, so the skill is left out of
# the model's catalogue and runs only when the user names it
# (openai/codex `skills/src/metadata.rs`, `ext/skills/src/provider/host.rs`).
CODEX_SKILL_POLICY = "policy:\n  allow_implicit_invocation: false\n"


def _split_frontmatter(text: str, label: str) -> tuple[dict[str, Any], str]:
    frontmatter = frontmatter_block(text.replace("\r\n", "\n"))
    if frontmatter.block is None:
        problem = "; ".join(frontmatter.problems) or "no frontmatter"
        raise LayoutError(f"{label}: {problem}")
    meta = YAML(typ="safe").load(frontmatter.block) or {}
    if not isinstance(meta, dict):
        raise LayoutError(f"{label}: frontmatter is not a YAML mapping")
    return meta, frontmatter.body


def prompt_skill_name(path: Path) -> str:
    """The skill a prompt becomes: its file stem, the identity every copy shares.

    The command path (Claude, Pi) names a prompt by its file, so the skill copy
    does too; a frontmatter `name` would let the two disagree, and is ignored.
    """
    name = path.name.removesuffix(".md").removesuffix(".prompt")
    if not _SKILL_NAME.match(name) or len(name) > _SKILL_NAME_MAX:
        raise LayoutError(
            f"{path.name}: prompt name {name!r} is not a valid skill name "
            "(lowercase letters, digits and single hyphens, at most 64 characters)"
        )
    return name


def prompt_skill_names(bundle_dir: Path) -> list[str]:
    """The skills `write_prompt_skills` writes into a bundle, one per packed command."""
    commands = bundle_dir / "commands"
    return (
        [prompt_skill_name(p) for p in sorted(commands.glob("*.md"))] if commands.is_dir() else []
    )


def render_prompt_skill(meta: Mapping[str, Any], body: str, *, name: str) -> str:
    """A prompt as a skill only the user invokes.

    `disable-model-invocation: true` keeps it out of the model's skill listing
    where the harness honours the key (Claude Code, Copilot CLI, VS Code, Pi);
    Codex reads the `agents/openai.yaml` sidecar instead. `$ARGUMENTS` stays as
    written: Claude substitutes it in a skill too, and elsewhere it reads as the
    placeholder it is, with the user's text in the same message.
    """
    lines = ["---", f"name: {name}"]
    for key in _PROMPT_KEYS_KEPT:
        if key not in meta:
            continue
        value = meta[key]
        if isinstance(value, str):
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        if key == "description":
            lines.append("disable-model-invocation: true")
    if "description" not in meta:
        raise LayoutError(f"prompt {name!r} has no description, which a skill requires")
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def write_prompt_skills(bundle_dir: Path, *, log: Log = print) -> None:
    """Write each packed command (a source prompt) as a user-invoked skill.

    Codex under a root Agent Plugins manifest loads only `./skills` and
    `./mcp.json`, and VS Code reads no prompt files from a plugin, so a prompt
    reaches them only as a skill. Claude Code keeps APM's `commands/`: given a
    command and a skill of one name it lists one entry and runs the command
    (observed on 2.1.346). A prompt named like a skill the bundle already
    carries stops the pack, since one would shadow the other.
    """
    source_dir = bundle_dir / "commands"
    if not source_dir.is_dir():
        return
    skills_dir = bundle_dir / "skills"
    written: list[str] = []
    for path in sorted(source_dir.glob("*.md")):
        label = f"{bundle_dir.name}: commands/{path.name}"
        meta, body = _split_frontmatter(path.read_text(encoding="utf-8"), label)
        name = prompt_skill_name(path)
        target_dir = skills_dir / name
        if target_dir.exists():
            raise LayoutError(
                f"{bundle_dir.name}: prompt {name!r} and skill {name!r} share a name; "
                "the prompt is also packed as a skill, so rename one"
            )
        target_dir.mkdir(parents=True)
        _write_relinked(
            render_prompt_skill(meta, body, name=name),
            source_dir=source_dir,
            target=target_dir / "SKILL.md",
            rewrites_links=True,
        )
        sidecar = target_dir / "agents" / "openai.yaml"
        sidecar.parent.mkdir()
        sidecar.write_text(CODEX_SKILL_POLICY, encoding="utf-8", newline="\n")
        written.append(name)
    if written:
        log(f"       skills (from prompts, user-invoked): {', '.join(written)}")


# --- Copilot commands, rules and hooks -------------------------------------


def copy_copilot_rules(bundle_dir: Path) -> None:
    """Copy `instructions/` to `com.github.copilot/rules/`, where Copilot reads plugin rules.

    Copilot CLI 1.0.117 did not load rules from a plugin when probed, though
    its reference documents the location; they are shipped there regardless,
    so they work the day it does. Prompts reach Copilot as the user-invoked
    skills `write_prompt_skills` writes, not from here.
    """
    source_dir = bundle_dir / "instructions"
    target_dir = bundle_dir / COPILOT_NAMESPACE / "rules"
    if not source_dir.is_dir():
        return
    target_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(source_dir.glob("*.md")):
        _write_relinked(
            path.read_text(encoding="utf-8"),
            source_dir=source_dir,
            target=target_dir / path.name,
            rewrites_links=True,
        )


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
    hook.onFailure                    -> dropped: Copilot has no failure policy
    hook.type other than "command"    -> LayoutError
    hook without a command            -> LayoutError
    ```

    Under the Agent Plugins schema Copilot reads plugin hooks only from this
    path; the root file is no longer read. A camelCase event name gets
    Copilot's own payload, which has no `hook_event_name`: that is how the hook
    scripts tell Copilot apart from Claude and Codex. Copilot applies Claude's
    matcher semantics to a PascalCase name, so an event with a matcher keeps
    it. `PLUGIN_ROOT` is the variable the Agent Plugins spec defines.

    `onFailure` has no Copilot field (hooks reference, github/docs main of
    2026-12-14): a `preToolUse` command hook that crashes or exits non-zero
    already denies, and a timeout is fail-open on every event, unconditionally.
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
                if not hook.get("command"):
                    raise LayoutError(f"a command hook on {event} has no `command`")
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


def declared_hooks(bundle_dir: Path, base: Mapping[str, Any]) -> Path | None:
    """The hooks file the Claude manifest `base` declares, or None when it declares none.

    APM declares packed hooks as one path inside the bundle. An inline object or
    a list of paths, which Claude Code also accepts, is refused rather than
    left out of the other harnesses' copies unnoticed.
    """
    declared = base.get("hooks")
    if declared is None:
        return None
    if not isinstance(declared, str):
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest declares hooks as "
            f"{type(declared).__name__}; only a path to a hooks file can be carried to "
            "the other harnesses"
        )
    source = (bundle_dir / declared).resolve()
    if not source.is_relative_to(bundle_dir.resolve()):
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest's hooks {declared} are outside the bundle"
        )
    if not source.is_file():
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest declares missing hooks {declared}"
        )
    return source


def write_copilot_hooks(bundle_dir: Path, base: Mapping[str, Any]) -> None:
    """Write the hooks the Claude manifest `base` declares where Copilot reads them."""
    source = declared_hooks(bundle_dir, base)
    if source is None:
        return
    with source.open(encoding="utf-8") as handle:
        hooks = copilot_hooks(json.load(handle))
    write_json(bundle_dir / COPILOT_NAMESPACE / "hooks" / "hooks.json", hooks)


# --- One bundle --------------------------------------------------------------


def write_harness_components(
    bundle_dir: Path,
    *,
    category: str,
    license_expression: str,
    owners: McpServerOwners,
    mcp_sources: Sequence[Mapping[str, Any]] = (),
    log: Log = print,
) -> None:
    """Write every file in the bundle tree above that APM does not.

    `mcp_sources` is the package's `dependencies.mcp`, whose secrets the Claude
    manifest carries as `userConfig`.

    The agents are read once, before any writer runs, so every copy is
    rendered from APM's files as packed even though the Claude rewrite edits
    them in place.
    """
    base = set_license(bundle_dir, license_expression)
    agents = read_agents(bundle_dir / "agents")
    write_prompt_skills(bundle_dir, log=log)  # before the manifests, which list skills
    write_codex_manifest(bundle_dir, base, category=category)
    write_agent_plugin_manifest(
        bundle_dir, base, category=category, license_expression=license_expression
    )
    write_agent_plugin_mcp(bundle_dir)
    write_claude_mcp_secrets(bundle_dir, mcp_sources)
    write_lsp_servers(bundle_dir)
    write_copilot_agents(bundle_dir, agents, owners, log=log)
    copy_copilot_rules(bundle_dir)
    write_copilot_hooks(bundle_dir, base)
    write_codex_agents(bundle_dir, agents, owners, log=log)
    rewrite_claude_agent_tool_names(agents, owners, log=log)
