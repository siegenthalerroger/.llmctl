"""Add every other harness's files to a bundle APM packed for Claude Code.

One bundle serves every harness: each reads its own manifest and ignores the
rest. Client files live under a directory named for the client's namespace
(`COPILOT_NAMESPACE`, `CODEX_NAMESPACE`), which other clients ignore (Agent
Plugins spec section 8). What a bundle holds, who reads it and what writes it:

    plugins/<name>/
    ├── .claude-plugin/plugin.json  Claude Code, Desktop, Cowork  APM, moved by relocate_manifest
    ├── .codex-plugin/plugin.json   Codex predating Agent Plugins write_codex_manifest
    ├── plugin.json                 Copilot CLI, current Codex    write_agent_plugin_manifest,
    │                               (not written while ROOT_AGENT_PLUGIN_MANIFEST is off)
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

The marketplace root is also the Pi package, which `harness_pi` writes. What
goes into each agent copy is `agent_render`'s; this module owns the files.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from llmctl.core.cli_options import Log

from .agents import (
    read_agents,
    rewrite_claude_agent_tool_names,
    write_codex_agents,
    write_copilot_agents,
)
from .copilot import copy_copilot_rules, write_copilot_hooks
from .lsp import write_lsp_servers
from .manifests import set_license, write_agent_plugin_manifest, write_codex_manifest
from .mcp import McpServerOwners, write_agent_plugin_mcp, write_claude_mcp_secrets
from .prompts import write_prompt_skills

__all__ = [
    "LAYOUT",
    "LAYOUT_NOTES",
    "ROOT_AGENT_PLUGIN_MANIFEST",
    "write_harness_components",
]

# Whether a bundle carries the root Agent Plugins `plugin.json`. Off, because APM
# classifies a package by that file and refuses it for every target but `copilot`
# (`Agent Plugins v1.0.0 packages install natively only for the 'copilot' target`),
# never reading `.claude-plugin/` or `.codex-plugin/` beside it. With it a consumer's
# `targets: [claude, codex]` cannot install any bundle here through APM; without it
# the same install succeeds natively (checked on APM 1.0.0, 2026-12-22).
# Upstream has the precedence between the two manifests open as a design question:
# https://github.com/microsoft/apm/issues/3094#issuecomment-7060102519
# Turn it on again, and raise LAYOUT, once an APM release accepts a bundle that holds both.
ROOT_AGENT_PLUGIN_MANIFEST: Final = False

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
#   5  no root Agent Plugins manifest while ROOT_AGENT_PLUGIN_MANIFEST is off, so APM
#      installs a bundle for `claude` and `codex` targets
LAYOUT = 5

# What a user or consumer must edit once a layout is released, keyed by the layout
# that made the edit necessary. A package re-released for layouts after its last tag
# carries every note in that range in its release notes, so the changelogs say what
# to do as well as that the content did not change.
LAYOUT_NOTES: dict[int, str] = {
    5: (
        "**Change.** Bundles no longer carry the root Agent Plugins `plugin.json`, because "
        "APM 1.0 refuses a package that has one unless `copilot` is among the targets, and so "
        "could not install any bundle here for `claude` or `codex`. Nothing else in a bundle "
        "changed. An `apm install` with `targets: [claude, codex]` now works without edits. "
        "Copilot CLI and Codex read `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json` "
        "instead of the root manifest: if either loses the bundle's hooks or interface "
        "metadata, report it, and reinstall the plugin once to pick up the new layout."
    ),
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
    if ROOT_AGENT_PLUGIN_MANIFEST:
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
