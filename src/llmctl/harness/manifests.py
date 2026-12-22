"""The manifests a bundle carries: Claude's base, Codex's, and the root Agent Plugins one."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llmctl.bundle.manifest import read_claude_manifest, write_claude_manifest, write_json
from llmctl.bundle.schema import AGENT_PLUGINS_SCHEMA

from .copilot import declared_hooks
from .names import CODEX_NAMESPACE

__all__ = [
    "codex_hooks_path",
    "set_license",
    "write_agent_plugin_manifest",
    "write_codex_manifest",
]

# The identity every manifest in a bundle shares, copied from the one APM
# generates so no two of them can describe the same bundle differently.
_IDENTITY_KEYS = (
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
)


def set_license(bundle_dir: Path, license_expression: str) -> dict[str, Any]:
    """Give the Claude manifest the bundle's full licence expression, and return it.

    APM copies the package's own `license` (the repo defaults), which says
    nothing of a vendored Apache-2.0 skill. Every other manifest derives its
    identity from this one, so setting it here makes all of them agree with
    the bundle's apm.yml.
    """
    manifest = read_claude_manifest(bundle_dir)
    manifest["license"] = license_expression
    write_claude_manifest(bundle_dir, manifest)
    return manifest


def _manifest_identity(base: Mapping[str, Any]) -> dict[str, Any]:
    return {key: base[key] for key in _IDENTITY_KEYS if key in base}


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
