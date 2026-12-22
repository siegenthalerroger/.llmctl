"""The packed bundle's Claude manifest, and where bundles live in a marketplace.

Every module that names a bundle's directory or reads and writes its
`.claude-plugin/plugin.json` goes through here, so the path is written once.
This module imports nothing from the packer or the gates, so either may import it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

__all__ = [
    "CLAUDE_MANIFEST",
    "PLUGINS_DIR",
    "bundle_dir",
    "bundle_identity",
    "packed_version",
    "read_claude_manifest",
    "version_key",
    "write_claude_manifest",
    "write_json",
]

# The marketplace directory that holds one bundle per package.
PLUGINS_DIR = "plugins"
# The manifest Claude Code, Desktop and Cowork read, relative to a bundle directory.
CLAUDE_MANIFEST = Path(".claude-plugin") / "plugin.json"


def bundle_dir(marketplace: Path, name: str) -> Path:
    """The directory of the bundle called `name` in `marketplace`."""
    return marketplace / PLUGINS_DIR / name


def write_json(path: Path, data: object) -> None:
    """Write `data` to `path` as indented JSON with a trailing newline, creating its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def read_claude_manifest(bundle_dir: Path) -> dict[str, Any]:
    """The `.claude-plugin/plugin.json` APM generated, which the others derive from."""
    with (bundle_dir / CLAUDE_MANIFEST).open(encoding="utf-8") as handle:
        return json.load(handle)


def write_claude_manifest(bundle_dir: Path, manifest: Mapping[str, Any]) -> None:
    """Write `manifest` as the bundle's `.claude-plugin/plugin.json`."""
    write_json(bundle_dir / CLAUDE_MANIFEST, manifest)


def bundle_identity(bundle_dir: Path) -> tuple[str, str]:
    """The plugin name and version a bundle's Claude manifest declares.

    The folder name is the plugin name with no version, so it cannot supply either.
    """
    manifest = read_claude_manifest(bundle_dir)
    return manifest["name"], manifest["version"]


def packed_version(bundle_dir: Path) -> str | None:
    """The version a packed bundle's Claude manifest declares; None when there is none."""
    if not (bundle_dir / CLAUDE_MANIFEST).is_file():
        return None
    return str(read_claude_manifest(bundle_dir).get("version", "")) or None


def version_key(version: str) -> tuple[int, ...]:
    """Numeric ordering for `a.b.c` strings of any length; suffixes ignored."""
    return tuple(int(re.sub(r"\D.*$", "", p) or 0) for p in version.split("."))
