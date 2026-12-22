"""The packages a workspace holds: each one's manifest and shipped files, read from the worktree or
from a git revision, and the marketplace catalogue they publish under. One copy of the package
list, so the gates, the packer and the release cannot disagree. See
CONTRIBUTING.md#releasing-another-workspace."""

from __future__ import annotations

import fnmatch
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeAlias

from .errors import WorkspaceError
from .git import files_at, git
from .yaml_io import read_yaml, yaml_rt

__all__ = [
    "CATALOGUE",
    "CROSS_MARKETPLACE",
    "DEPENDENCIES_KEY",
    "INSTALL_OUTPUT",
    "Catalogue",
    "Package",
    "declared_dependencies",
    "included",
    "marketplace_name",
    "matches",
    "mcp_server_names",
    "package_files",
    "packages",
    "select",
]


def matches(rel: str, pattern: str) -> bool:
    """The one matcher behind `--include` and `--exclude`.

    A bare word is a substring match, so `core` and `meta-steering/SKILL.md` work as
    written; anything with a wildcard is a whole-path glob.
    """
    if not any(c in pattern for c in "*?["):
        pattern = f"*{pattern}*"
    return fnmatch.fnmatchcase(rel, pattern)


def included(rel: str, pattern: str, exclude: Sequence[str] = ()) -> bool:
    """Whether a workspace-relative path passes `--include` and survives every `--exclude`.

    Every command filters the same way. An empty include keeps everything.
    """
    if pattern and not matches(rel, pattern):
        return False
    return not any(matches(rel, drop) for drop in exclude if drop)


# The marketplace catalogue, authored at the workspace root. Its `name` is the
# `<marketplace>` in every `<package>@<marketplace>` plugin ID.
CATALOGUE = "apm.marketplace.yml"
Catalogue: TypeAlias = Mapping[str, Any]


def marketplace_name(catalogue: object) -> str:
    """The catalogue's `name`, which the pack and the release planner both name plugins by.

    Required rather than defaulted: a default the planner cannot see, such as
    the marketplace checkout's directory name, would let the two disagree.
    """
    name = catalogue.get("name") if isinstance(catalogue, Mapping) else None
    if not isinstance(name, str) or not name:
        raise WorkspaceError(f"{CATALOGUE} has no `name`; it names the marketplace's plugin IDs")
    return name


# The apm.yml key naming the sibling plugins a package depends on. APM ignores
# it (and warns, as for `displayName`); the packer copies it into the Claude
# manifest's `dependencies`.
DEPENDENCIES_KEY = "pluginDependencies"
# Why a `name@marketplace` entry is refused, in the gate and the packer alike.
CROSS_MARKETPLACE = (
    "names a plugin in another marketplace, which is not supported: Claude Code "
    "needs `allowCrossMarketplaceDependenciesOn` in this marketplace's "
    "marketplace.json for it, APM refuses that key, and without it the plugin "
    "installs but fails to load (siegenthalerroger/.llmctl#102)"
)


def declared_dependencies(manifest: Mapping) -> list[str]:
    """The plugin names a package manifest lists under `pluginDependencies`."""
    value = manifest.get(DEPENDENCIES_KEY) or []
    if isinstance(value, str):
        value = [value]
    return [str(name) for name in value]


# What `apm install` writes into a package beside the lockfile. Git-ignored,
# never exported, never committed -- one list, so the .gitignore, the worktree
# export and the update command cannot disagree about what is install output.
INSTALL_OUTPUT = (
    ".claude",
    ".agents",
    ".codex",
    ".github",
    "apm_modules",
    ".mcp.json",
    ".gitignore",
)


@dataclass(frozen=True)
class Package:
    directory: str  # packages/<directory>
    # Absolute, and in the worktree even when `ref` is set: read a package
    # taken from git through `package_files`, never through this path.
    worktree_path: Path
    name: str  # apm.yml `name:`
    manifest: dict  # the parsed apm.yml (round-trip map)
    ref: str | None = None  # the git commit the package was read at; None: the worktree

    @property
    def plugin_dependencies(self) -> list[str]:
        """The sibling plugins this package lists under `pluginDependencies`."""
        return declared_dependencies(self.manifest)

    @property
    def mcp_sources(self) -> list[Mapping[str, Any]]:
        """The MCP servers this package declares under `dependencies.mcp`, one mapping each.

        A server may be declared by name alone, as a bare string; that is the same
        as a mapping with only a `name`, so every reader sees one shape.
        """
        declared = (self.manifest.get("dependencies") or {}).get("mcp") or []
        return [{"name": server} if isinstance(server, str) else server for server in declared]


def packages(ws: Path | str, *, ref: str | None = None) -> list[Package]:
    """Every packages/<dir>/ holding an apm.yml, in directory order.

    With `ref`, as committed at that git revision rather than in the worktree.
    A release exports packages from HEAD, so everything it reads about them
    comes from HEAD too: an uncommitted edit must not change what it packs.
    """
    if ref is not None:
        return _packages_at(Path(ws), ref)
    root = Path(ws) / "packages"
    if not root.is_dir():
        raise WorkspaceError(f"no packages/ in {ws}")
    found = []
    for entry in sorted(root.iterdir()):
        manifest = entry / "apm.yml"
        if not manifest.is_file():
            continue
        data = read_yaml(manifest)
        name = data.get("name") if data else None
        if not name:
            raise WorkspaceError(f"{manifest}: missing name")
        found.append(
            Package(
                directory=entry.name, worktree_path=entry.resolve(), name=str(name), manifest=data
            )
        )
    return found


def _packages_at(ws: Path, ref: str) -> list[Package]:
    manifests = files_at(ws, ref, "packages/*/apm.yml")
    if not manifests and not git(["ls-tree", "-d", "--name-only", ref, "packages"], ws):
        raise WorkspaceError(f"no packages/ in {ws} at {ref}")
    found = []
    for rel, text in manifests.items():
        data = yaml_rt().load(text)
        name = data.get("name") if isinstance(data, dict) else None
        if not name:
            raise WorkspaceError(f"{ws / rel} at {ref}: missing name")
        directory = rel.split("/")[1]
        found.append(
            Package(
                directory=directory,
                worktree_path=(ws / "packages" / directory).resolve(),
                name=str(name),
                manifest=data,
                ref=ref,
            )
        )
    return found


def package_files(ws: Path | str, package: Package, pattern: str) -> dict[str, str]:
    """{name: text} for the files in `package` matching `pattern` (relative to its directory).

    Read at the package's `ref` when it has one, else from the worktree.
    """
    if package.ref is not None:
        prefix = f"packages/{package.directory}/"
        found = files_at(ws, package.ref, prefix + pattern)
        return {rel.removeprefix(prefix): text for rel, text in found.items()}
    return {
        path.relative_to(package.worktree_path).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(package.worktree_path.glob(pattern))
        if path.is_file()
    }


def select(ws: Path | str, wanted: list[str], *, ref: str | None = None) -> list[Package]:
    """The packages named by directory or package name; all of them when none."""
    found = packages(ws, ref=ref)
    if not wanted:
        return found
    names = set(wanted)
    chosen = [p for p in found if p.directory in names or p.name in names]
    if not chosen:
        raise WorkspaceError("no package matched {}".format(", ".join(sorted(names))))
    return chosen


def mcp_server_names(package: Package) -> list[str]:
    """The MCP servers a package declares under `dependencies.mcp`, by name."""
    names = (server.get("name") for server in package.mcp_sources)
    return [str(name) for name in names if name]
