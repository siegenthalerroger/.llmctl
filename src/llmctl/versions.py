"""What each package's next version would be, and why. Writes nothing.

A package is planned when `packages/<dir>/` has commits since its last
`<name>@<version>` tag, or when it has a restricted agent and the MCP servers
the packages declare, or the plugin IDs that name them, changed since that
tag: the agent's Copilot and Codex copies name servers from every package, and
its Claude copy the package that bundles each server it names, so its bundle
would otherwise keep a stale list. The version is `YYYY.M.N`,
counting that package's releases within the UTC month. Packages, their
agents, their servers and the catalogue are read as committed at HEAD, the
snapshot a release exports, never from the worktree.
release.py imports `plan()` rather than keeping a second copy, so the preview
cannot disagree with what is published.
The scheme is in CONTRIBUTING.md#releasing.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple, TextIO

import typer

from . import agent_render, harness_layout, workspace
from . import commits as commitlib
from .workspace import Log, Package, WorkspaceError, git

CALVER_RE = re.compile(r"^(?P<y>\d{4})\.(?P<m>\d{1,2})\.(?P<n>\d+)$")


# (server, `<package>@<marketplace>` plugin ID) for every MCP server some
# package declares: the pairs a Codex role files a server's policy under.
McpServers = frozenset[tuple[str, str]]


@dataclass(frozen=True, slots=True, kw_only=True)
class McpServerChanges:
    """The (server, plugin ID) pairs added and removed between two refs."""

    added: McpServers
    removed: McpServers

    def labels(self) -> list[str]:
        """`+server (plugin)` for each pair added, then `-server (plugin)` for each removed."""
        return [f"+{server} ({plugin})" for server, plugin in sorted(self.added)] + [
            f"-{server} ({plugin})" for server, plugin in sorted(self.removed)
        ]


# `mismatches` is [(subject, scope)] -- commits whose scope names a package
# other than the one whose paths they touched. `mcp_server_changes` is set when
# a package with no commits is released because the MCP servers changed since
# `previous`; `forced` when it has neither commits nor that reason.
class Plan(NamedTuple):
    """A package that will be released, and the commits that earned it."""

    directory: str
    name: str
    previous: str | None
    next: str
    commits: list[commitlib.Commit]
    mismatches: list[tuple[str, str]]
    forced: bool
    mcp_server_changes: McpServerChanges | None = None


class Skip(NamedTuple):
    """A package with nothing to release, held at the version its tag records."""

    directory: str
    name: str
    tag: str | None
    version: str


def version_of(tag: str | None) -> str:
    return tag.partition("@")[2] if tag else ""


def version_key(version: str) -> tuple[int, ...]:
    """Numeric ordering for `a.b.c` strings of any length; suffixes ignored."""
    return tuple(int(re.sub(r"\D.*$", "", p) or 0) for p in version.split("."))


def last_tag(repo: Path | str, name: str) -> str | None:
    """Newest `<name>@<version>` tag by version order, or None."""
    out = git(["tag", "--list", f"{name}@*", "--sort=-v:refname"], repo)
    return out.split("\n")[0] if out else None


def next_version(repo: Path | str, name: str, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    prefix = f"{now.year}.{now.month}."
    tags = git(["tag", "--list", f"{name}@{prefix}*"], repo).split()
    highest = 0
    for tag in tags:
        m = CALVER_RE.match(version_of(tag))
        if m:
            highest = max(highest, int(m.group("n")))
    return f"{prefix}{highest + 1}"


def check_forced(repo: Path | str, name: str, previous: str | None, version: str) -> None:
    """Refuse a forced version the next run could not measure from."""
    if not CALVER_RE.match(version):
        raise WorkspaceError(f"--version {version!r} is not YYYY.M.N")
    if git(["tag", "--list", f"{name}@{version}"], repo):
        raise WorkspaceError(f"{name}@{version} already exists")
    if previous and version_key(version) <= version_key(version_of(previous)):
        raise WorkspaceError(
            f"--version {version} does not sort above {previous}; the highest tag is the baseline, "
            "so a lower one would never be measured from"
        )


def mcp_servers_at(repo: Path | str, ref: str) -> McpServers:
    """Every MCP server some package declares at `ref`, with its plugin ID there.

    Built by the function the packer renders restricted agents with
    (`harness_layout.mcp_server_plugin_ids`), so renaming the marketplace
    changes the result just as adding a server does. Read from git so a tag
    can be compared. Without a catalogue `name` the pack names the marketplace
    after its directory, which the planner cannot see, so a missing name
    compares as an empty one at every ref.
    """
    packages = workspace.packages(repo, ref=ref)
    try:
        plugin_ids = harness_layout.mcp_server_plugin_ids(packages, _marketplace_name_at(repo, ref))
    except harness_layout.LayoutError as error:
        raise WorkspaceError(f"at {ref}: {error}") from error
    return frozenset(plugin_ids.items())


def _marketplace_name_at(repo: Path | str, ref: str) -> str:
    """The catalogue's `name` at `ref`, or "" when it has none."""
    found = workspace.files_at(repo, ref, workspace.CATALOGUE)
    catalogue = workspace.yaml_rt().load(found[workspace.CATALOGUE]) if found else None
    return str(catalogue.get("name", "")) if isinstance(catalogue, dict) else ""


def has_restricted_agent(repo: Path | str, package: Package) -> bool:
    """Whether some agent in `package` restricts its tools.

    The agents are read where `package` was (its `ref`). An agent that does not
    parse counts as restricted: releasing it lets the pack report the error.
    """
    for rel, text in workspace.package_files(repo, package, ".apm/agents/*.md").items():
        try:
            agent = agent_render.parse_agent(text, stem=agent_render.agent_stem(Path(rel)))
        except agent_render.RenderError:
            return True
        if agent.restrictions.restricted:
            return True
    return False


def mcp_server_changes_since(
    repo: Path | str,
    package: Package,
    previous: str,
    *,
    servers_at: Callable[[str], McpServers] | None = None,
) -> McpServerChanges | None:
    """The MCP server changes from `previous` to `package.ref` that re-release `package`.

    None when the servers did not change or `package` has no restricted agent.
    A restricted agent's copies name servers from every package: a Copilot
    copy of a denylist-only agent lists them all, and a Codex role switches
    off the ones an allowlist leaves out, filed under each server's
    `<package>@<marketplace>` plugin ID. So its bundle goes stale when any
    package's servers change or the marketplace is renamed, even with no
    commit of its own. `servers_at` looks the servers up by ref; `plan` passes
    one that caches them.
    """
    if package.ref is None:
        raise ValueError(f"{package.name} was read from the worktree, which has no ref to compare")
    lookup = servers_at or (lambda ref: mcp_servers_at(repo, ref))
    before, after = lookup(previous), lookup(package.ref)
    if before == after or not has_restricted_agent(repo, package):
        return None
    return McpServerChanges(added=after - before, removed=before - after)


def plan(
    repo: Path | str,
    *,
    only: Sequence[str] = (),
    force: bool = False,
    version: str | None = None,
    fetch: bool = True,
    log: Log = print,
) -> tuple[list[Plan], list[Skip]]:
    """(plans, skips) for every package, in discovery order."""
    repo = Path(repo)
    packages = workspace.select(repo, list(only), ref="HEAD")
    if (force or version) and not only:
        raise WorkspaceError("--force/--version need --package to say which")
    if version and len(packages) != 1:
        raise WorkspaceError("--version applies to exactly one --package")

    if fetch:
        workspace.fetch_tags(repo, log=log)

    plans, skips = [], []
    servers_by_ref: dict[str, McpServers] = {}

    def servers_at(ref: str) -> McpServers:
        if ref not in servers_by_ref:
            servers_by_ref[ref] = mcp_servers_at(repo, ref)
        return servers_by_ref[ref]

    for package in packages:
        tag = last_tag(repo, package.name)
        history = commitlib.log(
            repo, f"{tag}..HEAD" if tag else "", f"packages/{package.directory}"
        )
        changes = None
        if tag and not history:
            changes = mcp_server_changes_since(repo, package, tag, servers_at=servers_at)
        if not history and changes is None and not (force or version):
            skips.append(Skip(package.directory, package.name, tag, version_of(tag)))
            continue
        if version:
            check_forced(repo, package.name, tag, version)
            target = version
        else:
            target = next_version(repo, package.name)
        mismatches = [
            (c.subject, parsed.scope)
            for c in history
            for parsed in [commitlib.parse(c.subject)]
            if parsed and parsed.scope and parsed.scope != package.directory
        ]
        plans.append(
            Plan(
                directory=package.directory,
                name=package.name,
                previous=tag,
                next=target,
                commits=history,
                mismatches=mismatches,
                forced=not history and changes is None,
                mcp_server_changes=changes,
            )
        )
    return plans, skips


def line(p: Plan) -> str:
    """The one-line summary, shared so release.py and this CLI cannot diverge."""
    previous = version_of(p.previous) or "unreleased"
    forced = ", forced" if p.forced else ""
    servers = ", MCP servers changed" if p.mcp_server_changes is not None else ""
    return (
        f"[release] {p.name:<18} {previous} -> {p.next:<10} "
        f"({len(p.commits)} commit(s) since {p.previous or 'the start'}{forced}{servers})"
    )


def report(plans: Sequence[Plan], skips: Sequence[Skip], out: TextIO | None = None) -> None:
    """Print every plan and skip, mismatches included, in discovery order."""
    out = out or sys.stdout
    for p in plans:
        print(line(p), file=out)
        for subject, scope in p.mismatches:
            print(
                f"          ! scope `{scope}` but the change is under "
                f"packages/{p.directory}: {subject[:60]}",
                file=out,
            )
        if p.mcp_server_changes is not None:
            labels = ", ".join(p.mcp_server_changes.labels())
            print(f"          ~ MCP servers: {labels}", file=out)
    for s in skips:
        print(f"[skip]    {s.name:<18} no commits since {s.tag or 'the start'}", file=out)


def _changes_json(changes: McpServerChanges | None) -> dict[str, list[dict[str, str]]] | None:
    if changes is None:
        return None
    return {
        side: [{"server": server, "plugin": plugin} for server, plugin in sorted(pairs)]
        for side, pairs in (("added", changes.added), ("removed", changes.removed))
    }


def as_json(plans: Sequence[Plan], skips: Sequence[Skip]) -> dict:
    return {
        "releases": [
            {
                "package": p.directory,
                "name": p.name,
                "previous": p.previous,
                "next": p.next,
                "commits": len(p.commits),
                "shas": [c.sha for c in p.commits],
                "forced": p.forced,
                "mcp_server_changes": _changes_json(p.mcp_server_changes),
                "scope_mismatches": [{"subject": s, "scope": c} for s, c in p.mismatches],
            }
            for p in plans
        ],
        "skipped": [{"name": s.name, "since": s.tag, "version": s.version} for s in skips],
    }


def main(
    repo: Path = workspace.REPO_OPTION,
    package: list[str] = typer.Option([], "--package", help="Report only these packages."),
    force: bool = typer.Option(
        False, "--force", help="Plan a --package with no commits: a re-release."
    ),
    version: str = typer.Option(
        "",
        "--version",
        metavar="YYYY.M.N",
        help="Release one --package at exactly this version. "
        "Must be unused and sort above its last tag.",
    ),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
    no_fetch: bool = typer.Option(
        False, "--no-fetch", help="Skip `git fetch --tags`, for an offline clone."
    ),
) -> None:
    """Show what each package's next calendar version would be, and why."""
    try:
        plans, skips = plan(
            repo.resolve(), only=package, force=force, version=version or None, fetch=not no_fetch
        )
    except WorkspaceError as exc:
        raise workspace.die(exc) from None
    if json_out:
        json.dump(as_json(plans, skips), sys.stdout, indent=2)
        print()
        return
    report(plans, skips)
    if not plans:
        print("\nnothing to release")


def cli() -> None:
    typer.run(main)
