"""The shape of a bundle as `apm pack` writes it, before the packer changes anything.

The packer's post-processing, and the canned bundle the golden pack test feeds
it (tests/test_pack_golden.py), both assume this layout. `Packer.pack` checks
every real `apm pack` output against it, so an APM release that moves a file or
renames a key fails the `pack` gate instead of leaving the golden test green
over a stale fixture. Shape only: file and directory names and key names, never
content or versions. Observed on APM 1.0.0 for every package here.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import workspace

__all__ = [
    "COMPONENT_DIRS",
    "LOCK_KEYS",
    "OPTIONAL_ROOT",
    "PACK_KEYS",
    "PLUGIN_KEYS",
    "REMEDY",
    "REQUIRED_ROOT_FILES",
    "problems",
]

REQUIRED_ROOT_FILES = frozenset({"plugin.json", "apm.lock.yaml"})
# Present only when the package has the matching content.
OPTIONAL_ROOT = frozenset({".claude-plugin", ".mcp.json", ".lsp.json", "hooks.json", "hooks"})
# Flat directories of one file suffix each; `skills` holds one directory per skill.
COMPONENT_DIRS = {
    "agents": ".agent.md",
    "instructions": ".instructions.md",
    "commands": ".md",
    "skills": "/SKILL.md",
}
# plugin.json carries more keys, from apm.yml; these are the ones always there.
PLUGIN_KEYS = frozenset({"name", "version", "description", "license"})
# The embedded lockfile's top level and its `pack:` block, exactly.
LOCK_KEYS = frozenset({"lockfile_version", "apm_version", "dependencies", "pack"})
PACK_KEYS = frozenset({"format", "target", "packed_at", "bundle_files", "renderings"})

REMEDY = (
    "update src/llmctl/apm_pack_shape.py and CANNED_BUNDLE in tests/test_pack_golden.py "
    "to the new layout, regenerate the golden tree with LLMCTL_UPDATE_GOLDEN=1 and read its diff"
)


def _keys(found: set[str], expected: frozenset[str], where: str, *, exact: bool) -> list[str]:
    out = []
    if missing := sorted(expected - found):
        out.append(f"{where} lacks {', '.join(missing)}")
    if exact and (extra := sorted(found - expected)):
        out.append(f"{where} has new {', '.join(extra)}")
    return out


def problems(bundle_dir: Path) -> list[str]:
    """How `bundle_dir`, fresh from `apm pack`, differs from the expected shape; [] if not."""
    found: list[str] = []
    entries = {entry.name: entry for entry in bundle_dir.iterdir()}
    if missing := sorted(REQUIRED_ROOT_FILES - entries.keys()):
        found.append(f"no {', '.join(missing)} at the bundle root")
    known = REQUIRED_ROOT_FILES | OPTIONAL_ROOT | COMPONENT_DIRS.keys()
    if unknown := sorted(entries.keys() - known):
        found.append(f"unexpected {', '.join(unknown)} at the bundle root")

    for name, suffix in COMPONENT_DIRS.items():
        top = entries.get(name)
        if top is None:
            continue
        for child in sorted(top.iterdir()):
            if name == "skills":
                if not (child / suffix.lstrip("/")).is_file():
                    found.append(f"skills/{child.name} has no SKILL.md")
            elif not (child.is_file() and child.name.endswith(suffix)):
                found.append(f"{name}/{child.name} is not a *{suffix} file")

    plugin = entries.get("plugin.json")
    if plugin is not None and plugin.is_file():
        manifest = json.loads(plugin.read_text(encoding="utf-8"))
        found += _keys(set(manifest), PLUGIN_KEYS, "plugin.json", exact=False)
    lock_path = entries.get("apm.lock.yaml")
    if lock_path is not None and lock_path.is_file():
        lock = workspace.read_lock(lock_path) or {}
        found += _keys({str(k) for k in lock}, LOCK_KEYS, "apm.lock.yaml", exact=True)
        pack = lock.get("pack") or {}
        found += _keys({str(k) for k in pack}, PACK_KEYS, "apm.lock.yaml pack:", exact=True)
    return found
