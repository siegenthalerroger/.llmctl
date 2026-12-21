"""What the packer changes around `apm pack`: the version it stamps into the
export, and the manifest, names and vendored scaffolding it corrects in the
bundle APM wrote.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path

from . import check_references, harness_layout, workspace
from .pack_run import PackError

__all__ = [
    "KEEP_PREFIXES",
    "VENDOR_CRUFT_DIRS",
    "VENDOR_CRUFT_FILES",
    "apply_display_name",
    "apply_plugin_dependencies",
    "display_name_of",
    "relocate_manifest",
    "stamp_version",
    "strip_vendor_cruft",
]

# A vendored upstream skill arrives as whatever its repo happens to contain.
# When the skill's SKILL.md sits at its repo root (e.g. blader/humanizer), APM
# copies the *entire* repo into skills/<name>/ -- CI config, packaging
# manifests, repo-level docs. A plugin host reads none of it.
#
# `.claude-plugin/` is the one that matters beyond disk noise: hosts scan for
# `.claude-plugin/plugin.json` to detect a plugin, so leaving a vendored copy
# inside skills/ ships a plugin manifest nested inside a plugin bundle.
VENDOR_CRUFT_DIRS = (
    ".github",
    ".gitlab",
    ".circleci",
    ".vscode",
    ".idea",
    ".claude-plugin",
    ".codex-plugin",
    ".git",
    "node_modules",
)

VENDOR_CRUFT_FILES = (
    "apm.yml",
    "apm.lock.yaml",
    ".apm-pin",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "README.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "SUPPORT.md",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "renovate.json",
)

# Attribution has to travel with the code -- MIT requires the notice to be
# carried, Apache-2.0 the licence text -- and the generated THIRD-PARTY-NOTICES
# depends on these surviving. Never strip them, whatever else matches above.
KEEP_PREFIXES = ("LICENSE", "LICENCE", "NOTICE", "COPYING")


def stamp_version(manifest: Path, version: str) -> None:
    data = workspace.read_yaml(manifest)
    data["version"] = version
    workspace.write_yaml(manifest, data)


def relocate_manifest(bundle_dir: Path) -> bool:
    """Move the packed plugin.json to where a plugin host looks for it.

    `apm pack` writes plugin.json at the bundle root; Claude Code, Desktop and
    Cowork all reject that layout with "requires .claude-plugin/plugin.json or
    a top-level SKILL.md". The root is then free for the Agent Plugins manifest
    that Copilot and Codex read (see write_agent_plugin_manifest).
    """
    root = bundle_dir / "plugin.json"
    nested = bundle_dir / ".claude-plugin"
    if not root.is_file():
        return (nested / "plugin.json").is_file()
    nested.mkdir(exist_ok=True)
    shutil.move(str(root), str(nested / "plugin.json"))
    return True


def display_name_of(manifest: Path) -> str | None:
    """The optional `displayName:` a package declares in its apm.yml.

    `name` is the identifier every host namespaces components under, so it
    stays kebab-case; `displayName` is the title a plugin UI shows instead.
    APM ignores the key rather than carrying it into the plugin.json it
    generates, so the packer reads it here.
    """
    value = (workspace.read_yaml(manifest) or {}).get("displayName")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PackError(f"{manifest}: displayName must be a non-empty string")
    return value.strip()


def apply_display_name(bundle_dir: Path, display_name: str | None) -> None:
    """Set `displayName` in the Claude manifest, which the Codex one derives from."""
    if display_name is None:
        return
    manifest = harness_layout.read_claude_manifest(bundle_dir)
    manifest["displayName"] = display_name
    harness_layout.write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)


def apply_plugin_dependencies(bundle_dir: Path, dependencies: Sequence[str]) -> None:
    """Declare the sibling plugins a package depends on in its Claude manifest.

    Bare names, so Claude Code resolves each in this same marketplace and
    accepts any version: a version range resolves against `<name>--v<version>`
    tags, and releases here are tagged `<name>@<version>`. The other harnesses
    have no dependency field (Agent Plugins 1.0, Codex, Copilot CLI), so the
    root and Codex manifests leave it out and README.marketplace.md states the
    requirement instead.
    """
    if not dependencies:
        return
    for dependency in dependencies:
        if "@" in dependency:
            raise PackError(
                f"{bundle_dir.name}: pluginDependencies {dependency!r} "
                f"{check_references.CROSS_MARKETPLACE}"
            )
    manifest = harness_layout.read_claude_manifest(bundle_dir)
    manifest["dependencies"] = list(dependencies)
    harness_layout.write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)


def strip_vendor_cruft(bundle_dir: Path) -> list[str]:
    """Drop upstream repo scaffolding from vendored skills in a packed bundle.

    Scoped to `skills/<name>/` only: the bundle root holds the plugin's own
    manifest and the lockfile the notices are generated from.

    Deliberately a denylist of known scaffolding rather than an allowlist of
    known content: a skill may legitimately ship `scripts/`, `references/` or
    anything else its SKILL.md links to, and silently dropping one breaks the
    skill at runtime with no error. A few stale KB is cheaper.
    """
    skills_dir = bundle_dir / "skills"
    if not skills_dir.is_dir():
        return []
    dropped = []
    for skill in sorted(skills_dir.iterdir()):
        if not skill.is_dir():
            continue
        for entry in sorted(skill.iterdir()):
            if entry.name.upper().startswith(KEEP_PREFIXES):
                continue
            if entry.is_dir() and entry.name in VENDOR_CRUFT_DIRS:
                shutil.rmtree(entry, ignore_errors=True)
            elif entry.is_file() and entry.name in VENDOR_CRUFT_FILES:
                entry.unlink()
            else:
                continue
            dropped.append(f"{skill.name}/{entry.name}")
    return dropped
