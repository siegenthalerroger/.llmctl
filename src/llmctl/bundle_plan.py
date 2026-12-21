"""Where a bundle lives, which version it is at, and whether a pack rebuilds it.

A bundle is built in scratch and swapped in only once every bundle of the pack
has been built, so a failure leaves the marketplace as it was.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import workspace

__all__ = [
    "apm_output_name",
    "bundle_dir_name",
    "bundle_is_current",
    "pack_plan",
    "packed_version",
    "staged_bundle_dir",
    "swap_bundle",
    "will_pack",
]


def bundle_dir_name(name: str) -> str:
    """The directory under `plugins/` a package's bundle lives in.

    It has no version: running sessions, user-written Pi filters and consumers'
    apm.yml all hold this path, and a release must not move it. The version is
    carried by the manifests only.
    """
    return name


def apm_output_name(name: str, version: str) -> str:
    """The folder `apm pack -o DIR` writes under DIR.

    The packer moves it to `bundle_dir_name`."""
    return f"{name}-{version}"


def packed_version(bundle_dir: Path) -> str | None:
    """The version a packed bundle's Claude manifest declares; None when there is none."""
    manifest = bundle_dir / ".claude-plugin" / "plugin.json"
    if not manifest.is_file():
        return None
    return str(json.loads(manifest.read_text(encoding="utf-8")).get("version", "")) or None


def bundle_is_current(plugins_dir: Path, name: str, version: str) -> bool:
    """Whether the bundle in place declares `version`.

    The folder exists for every release, so its presence says nothing; only the
    version its manifest declares does.
    """
    return packed_version(plugins_dir / bundle_dir_name(name)) == version


def will_pack(plugins_dir: Path, name: str, version: str, repack: set[str]) -> bool:
    """Whether a pack builds `name` afresh: it is asked for, or its bundle is not current.

    The one decision both the preview and the pack read, so they cannot disagree.
    """
    return name in repack or not bundle_is_current(plugins_dir, name, version)


def pack_plan(
    plugins_dir: Path, versions: dict[str, str], repack: set[str]
) -> list[tuple[str, str, str]]:
    """(state, name, version) per package in `versions` order: "pack" or "keep"."""
    return [
        ("pack" if will_pack(plugins_dir, name, version, repack) else "keep", name, version)
        for name, version in versions.items()
    ]


def staged_bundle_dir(scratch: Path, package: workspace.Package) -> Path:
    """Where a bundle is built before it replaces the live one.

    The bundle keeps its stable name under a folder of its own, so every message
    and path derived from the directory's name matches the live bundle's.
    """
    return scratch / f"{package.directory}.staged" / bundle_dir_name(package.name)


def swap_bundle(built: Path, live: Path) -> None:
    """Replace the live bundle with the one built in scratch, and clear its staging folder."""
    if live.exists():
        shutil.rmtree(live)
    live.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(built), str(live))
    shutil.rmtree(built.parent, ignore_errors=True)
