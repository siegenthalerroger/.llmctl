"""Which repo a script acts on, and the readers every script shares.

`--repo` is the workspace being acted on and is never defaulted. One copy of the
package list, the pins in a manifest and the commits a lockfile resolved them
to, so the gates, the packer and the release cannot disagree.
See CONTRIBUTING.md#releasing-another-workspace.
"""

from __future__ import annotations

import fnmatch
import itertools
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Final, TypeAlias

import typer
from ruamel.yaml import YAML

__all__ = [
    "CATALOGUE",
    "EXCLUDE_OPTION",
    "INCLUDE_OPTION",
    "INSTALL_OUTPUT",
    "MARKETPLACE_OPTION",
    "REPO_OPTION",
    "Catalogue",
    "Log",
    "Package",
    "WorkspaceError",
    "die",
    "diff_pins",
    "dirty",
    "fetch_tags",
    "files_at",
    "git",
    "included",
    "label",
    "locked_of",
    "marketplace_name",
    "matches",
    "mcp_server_names",
    "package_files",
    "packages",
    "pin_of",
    "pins_of",
    "read_lock",
    "read_yaml",
    "remote_slug",
    "select",
    "tag",
    "write_yaml",
    "yaml_rt",
]

# Where a command sends its running commentary. Every script that reports as it
# works takes one of these rather than printing, so a caller can capture it.
Log = Callable[[str], None]


class WorkspaceError(Exception):
    """Anything a caller should report and exit on, rather than trace back."""


def die(exc: Exception) -> typer.Exit:
    """Print a library error the way every CLI here reports one."""
    sys.stderr.write(f"{exc}\n")
    return typer.Exit(1)


REPO_OPTION = typer.Option(
    ...,
    "--repo",
    metavar="PATH",
    show_default=False,
    help="Workspace to act on: its packages/, LICENSE, LICENSES/, "
    "dependency-licenses.yml, *.marketplace.* sources and git history.",
)
MARKETPLACE_OPTION = typer.Option(
    ...,
    "--marketplace",
    metavar="PATH",
    show_default=False,
    help="Marketplace repo to publish into.",
)
INCLUDE_OPTION = typer.Option(
    "",
    "--include",
    metavar="PATTERN",
    help="Only workspace-relative paths matching this glob (`*` spans `/`, "
    "case-sensitive). A pattern without `*`, `?` or `[` matches anywhere in the path.",
)


EXCLUDE_OPTION = typer.Option(
    [],
    "--exclude",
    metavar="PATTERN",
    help="Drop workspace-relative paths matching this pattern, with the same rules as "
    "--include. Repeatable; applied after --include.",
)


_GLOB_CHARS: Final = frozenset("*?[")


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


# --- YAML ------------------------------------------------------------------


def yaml_rt() -> YAML:
    """A round-trip loader that keeps comments, order and quoting.

    Every apm.yml here is mostly comment -- the reasoning behind each pin lives
    there -- so a rewrite that dropped them would be a regression even when the
    data is right.
    """
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def read_yaml(path: Path) -> Any:
    with Path(path).open(encoding="utf-8") as handle:
        return yaml_rt().load(handle)


def write_yaml(path: Path, data: Any, header: str = "") -> None:
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        if header:
            handle.write(header.rstrip("\n") + "\n")
        yaml_rt().dump(data, handle)


# --- Git -------------------------------------------------------------------


def git(
    args: list[str],
    cwd: Path | str,
    check: bool = True,
    capture: bool = True,
    *,
    strip_whitespace: bool = True,
) -> str:
    """Run git in `cwd` and return its output, read as UTF-8 whatever the locale.

    `cwd` is required: a default would act on the tooling checkout, which is
    never the repo being released. Output is read as bytes, so
    `strip_whitespace=False` returns a file's text exactly, CRLF included.
    """
    result = subprocess.run(["git", *list(args)], cwd=str(cwd), capture_output=capture, check=False)
    if check and result.returncode != 0:
        stderr = (result.stderr or b"").decode("utf-8", "replace").strip()
        raise WorkspaceError("git {} failed in {}\n{}".format(" ".join(args), cwd, stderr))
    output = (result.stdout or b"").decode("utf-8")
    return output.strip() if strip_whitespace else output


def tag(repo: Path | str, name: str, message: str, at: str | None = None) -> None:
    """Create an annotated tag. `--follow-tags` carries annotated tags only, so
    a lightweight one would never reach the remote on the push that follows.

    `--cleanup=verbatim`, because the message carries Markdown release notes and
    the default cleanup strips every line starting with `#` -- their headings."""
    git(["tag", "-a", "--cleanup=verbatim", name, "-m", message] + ([at] if at else []), repo)


def remote_slug(repo: Path | str, remote: str = "origin") -> tuple[str, str]:
    """(owner, repo) of a GitHub remote, from either URL form."""
    url = git(["remote", "get-url", remote], repo)
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        raise WorkspaceError(f"cannot read owner/repo from remote {remote!r} ({url})")
    return m.group(1), m.group(2)


def dirty(repo: Path | str) -> list[str]:
    """Everything `git add -A` would stage here, tracked or not."""
    return [line for line in git(["status", "--porcelain"], repo).split("\n") if line.strip()]


def fetch_tags(repo: Path | str, log: Log | None = None) -> None:
    """Fetch tags, and say so when it fails.

    Tags are the baseline for every version plan, so a silent failure here is
    the one that measures every package from the start of history.
    """
    result = subprocess.run(
        ["git", "fetch", "--tags", "origin"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 and log:
        log(
            "[warn] git fetch --tags failed ({}). Versions are derived from the "
            "tags in this clone, so a package with none will be measured from "
            "the start of its history.".format((result.stderr or "").strip().split("\n")[-1][:120])
        )


# --- Packages --------------------------------------------------------------


@dataclass(frozen=True)
class Package:
    directory: str  # packages/<directory>
    # Absolute, and in the worktree even when `ref` is set: read a package
    # taken from git through `package_files`, never through this path.
    worktree_path: Path
    name: str  # apm.yml `name:`
    manifest: dict  # the parsed apm.yml (round-trip map)
    ref: str | None = None  # the git commit the package was read at; None: the worktree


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


def files_at(ws: Path | str, ref: str, pattern: str) -> dict[str, str]:
    """{repo-relative path: text} for every file committed at `ref` matching `pattern`.

    `pattern` is matched one path segment at a time, so `*` does not cross `/`
    (`git ls-tree` takes no glob pathspecs). The result is in path order. The
    listing is NUL-separated: without `-z`, git quotes a non-ASCII or unusual
    path, and `git show` then cannot find it.
    """
    parts = PurePosixPath(pattern).parts
    fixed = len(list(itertools.takewhile(lambda part: not _GLOB_CHARS & set(part), parts)))
    listing = git(
        ["ls-tree", "-r", "-z", "--name-only", ref, "--", "/".join(parts[:fixed]) or "."],
        ws,
        strip_whitespace=False,
    )
    found: dict[str, str] = {}
    # By path segment, as the worktree's directory walk orders them: `a/` before `a-b/`.
    for rel in sorted(filter(None, listing.split("\0")), key=lambda rel: PurePosixPath(rel).parts):
        segments = PurePosixPath(rel).parts
        if len(segments) == len(parts) and all(
            fnmatch.fnmatchcase(segment, part)
            for segment, part in zip(segments, parts, strict=True)
        ):
            found[rel] = git(["show", f"{ref}:{rel}"], ws, strip_whitespace=False)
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


SHA_RE = re.compile(r"^[0-9a-f]{40}$")

# How many path segments an `owner/repo` prefix takes, before any subpath.
OWNER_REPO = 2


def parse_pin(spec: str) -> tuple[tuple[str, str], str]:
    """`[host/]owner/repo[/subpath]#ref` -> ((owner/repo lowercased, subpath), ref).

    The key mirrors how APM identifies a dependency in the lockfile (`repo_url`
    plus `virtual_path`), so the two compare directly. Case is folded because
    APM lowercases `repo_url`.
    """
    location, _, ref = spec.partition("#")
    segments = [s for s in location.strip().split("/") if s]
    if segments and "." in segments[0]:
        segments = segments[1:]  # a leading host such as github.com
    if len(segments) < OWNER_REPO:
        raise WorkspaceError(f"not an owner/repo dependency: {spec!r}")
    repo = "/".join(segments[:2]).lower()
    subpath = "/".join(segments[2:])
    return (repo, subpath), ref.strip()


def label(key: tuple[str, str]) -> str:
    """`owner/repo` or `owner/repo/subpath`, for a message about one pin."""
    return "{}{}".format(key[0], "/" + key[1] if key[1] else "")


def pin_of(dep: object) -> tuple[tuple[str, str], str]:
    """One `dependencies.apm` entry -> its lockfile key and ref.

    The string form is `[host/]owner/repo[/subpath]#ref`. The object form spells
    the same pin out as `git:` (`[host/]owner/repo`), an optional `path:` and
    `ref:`, and is the one a dependency needs once it carries more than a
    location -- a `skills:` selection, say. Only shorthand `git:` values are
    read: a URL would key differently from the lockfile, so it is refused.
    """
    if isinstance(dep, str):
        return parse_pin(dep)
    if isinstance(dep, Mapping):
        location = dep.get("git")
        if isinstance(location, str) and "://" not in location and not location.startswith("git@"):
            path = str(dep.get("path") or "").strip("/")
            spec = "/".join(part for part in (location.strip("/"), path) if part)
            return parse_pin("{}#{}".format(spec, dep.get("ref") or ""))
    raise WorkspaceError(f"unsupported dependency form: {dep!r}")


def pins_of(manifest: dict) -> dict[tuple[str, str], str]:
    """The git dependencies a package manifest declares, keyed like the lockfile."""
    deps = (manifest.get("dependencies") or {}).get("apm") or []
    return dict(pin_of(dep) for dep in deps)


def mcp_server_names(manifest: Mapping[str, Any]) -> list[str]:
    """The MCP servers a package manifest declares under `dependencies.mcp`, by name."""
    servers = (manifest.get("dependencies") or {}).get("mcp") or []
    names = (server.get("name") if isinstance(server, Mapping) else server for server in servers)
    return [str(name) for name in names if name]


def locked_of(lock: dict) -> dict[tuple[str, str], str]:
    """Every git dependency a lockfile resolved, keyed like `pins_of`."""
    locked = {}
    for dep in (lock or {}).get("dependencies") or []:
        if dep.get("source") == "local" or dep.get("local_path"):
            continue
        if not dep.get("repo_url"):
            continue
        key = (str(dep["repo_url"]).lower(), str(dep.get("virtual_path") or ""))
        locked[key] = str(dep.get("resolved_commit") or "")
    return locked


def read_lock(path: Path) -> Any | None:
    """A lockfile as plain data, or None when absent."""
    if not Path(path).is_file():
        return None
    with Path(path).open(encoding="utf-8") as handle:
        return YAML(typ="safe").load(handle)


def diff_pins(
    before: dict[tuple[str, str], str],
    after: dict[tuple[str, str], str],
    gone: str = "%s is gone",
    new: str = "%s appeared",
    moved: str = "%s %s -> %s",
) -> list[str]:
    """How two `{key: sha}` maps differ, one message per difference.

    Both callers compare the same two things by the same key -- a manifest's
    pins against a lockfile's resolved commits, or a lockfile against itself
    across an install -- and only the wording differs.
    """
    problems = []
    for key in sorted(set(before) | set(after)):
        if key not in after:
            problems.append(gone % label(key))
        elif key not in before:
            problems.append(new % label(key))
        elif before[key].lower() != after[key].lower():
            problems.append(moved % (label(key), before[key][:12], after[key][:12]))
    return problems
