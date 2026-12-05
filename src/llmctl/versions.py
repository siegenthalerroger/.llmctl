"""What each package's next version would be, and why. Writes nothing.

A package is planned when `packages/<dir>/` has commits since its last
`<name>@<version>` tag, or when it has a restricted agent and the MCP servers
the packages declare changed since that tag: the agent's Copilot and Codex
copies list servers from every package, so its bundle would otherwise keep a
stale list. The version is `YYYY.M.N`, counting that package's releases
within the UTC month. release.py imports `plan()` rather than keeping a
second copy, so the preview cannot disagree with what is published.
The scheme is in CONTRIBUTING.md#releasing.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple, TextIO

import typer

from . import agent_render, workspace
from . import commits as commitlib
from .workspace import Log, Package, WorkspaceError, git

CALVER_RE = re.compile(r"^(?P<y>\d{4})\.(?P<m>\d{1,2})\.(?P<n>\d+)$")


# `mismatches` is [(subject, scope)] -- commits whose scope names a package
# other than the one whose paths they touched. `servers_changed` is set when a
# package with no commits is released because the MCP servers changed, as
# `+server (package)` / `-server (package)` since `previous`.
class Plan(NamedTuple):
    """A package that will be released, and the commits that earned it."""

    directory: str
    name: str
    previous: str | None
    next: str
    commits: list[commitlib.Commit]
    mismatches: list[tuple[str, str]]
    forced: bool
    servers_changed: tuple[str, ...] = ()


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


# (server, declaring package name) for every MCP server in the workspace.
ServerInventory = frozenset[tuple[str, str]]


def server_inventory(repo: Path | str, ref: str) -> ServerInventory:
    """Every MCP server some package declares at `ref`, with the package declaring it.

    This is the list the packer renders restricted agents against
    (`harness_layout.plugin_id_by_server`), read from git so a tag can be compared.
    """
    listing = git(["ls-tree", "--name-only", f"{ref}:packages"], repo, check=False)
    inventory: set[tuple[str, str]] = set()
    for directory in listing.split():
        text = git(["show", f"{ref}:packages/{directory}/apm.yml"], repo, check=False)
        manifest = workspace.yaml_rt().load(text) if text else None
        if not isinstance(manifest, dict) or not manifest.get("name"):
            continue
        name = str(manifest["name"])
        inventory |= {(server, name) for server in workspace.mcp_server_names(manifest)}
    return frozenset(inventory)


def inventory_changes(before: ServerInventory, after: ServerInventory) -> tuple[str, ...]:
    """`+server (package)` / `-server (package)` for each declaration added or removed."""
    added = [f"+{server} ({name})" for server, name in sorted(after - before)]
    removed = [f"-{server} ({name})" for server, name in sorted(before - after)]
    return (*added, *removed)


def renders_server_inventory(package: Package) -> bool:
    """Whether some agent in `package` restricts tools, so its copies list the servers.

    A Copilot copy of a denylist-only agent lists every server; a Codex role
    switches off the servers an allowlist leaves out. An agent that does not
    parse counts as restricted: releasing it lets the pack report the error.
    """
    agents = package.path / ".apm" / "agents"
    for path in sorted(agents.glob("*.md")) if agents.is_dir() else []:
        try:
            agent = agent_render.parse_agent(
                path.read_text(encoding="utf-8"), stem=agent_render.agent_stem(path)
            )
        except agent_render.RenderError:
            return True
        if agent.restrictions.restricted:
            return True
    return False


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
    packages = workspace.select(repo, list(only))
    if (force or version) and not only:
        raise WorkspaceError("--force/--version need --package to say which")
    if version and len(packages) != 1:
        raise WorkspaceError("--version applies to exactly one --package")

    if fetch:
        workspace.fetch_tags(repo, log=log)

    plans, skips = [], []
    inventories: dict[str, ServerInventory] = {}

    def inventory_at(ref: str) -> ServerInventory:
        if ref not in inventories:
            inventories[ref] = server_inventory(repo, ref)
        return inventories[ref]

    for package in packages:
        tag = last_tag(repo, package.name)
        history = commitlib.log(
            repo, f"{tag}..HEAD" if tag else "", f"packages/{package.directory}"
        )
        servers_changed: tuple[str, ...] = ()
        if tag and not history and renders_server_inventory(package):
            servers_changed = inventory_changes(inventory_at(tag), inventory_at("HEAD"))
        if not history and not servers_changed and not (force or version):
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
        forced = not history and not servers_changed
        plans.append(
            Plan(
                package.directory,
                package.name,
                tag,
                target,
                history,
                mismatches,
                forced,
                servers_changed,
            )
        )
    return plans, skips


def line(p: Plan) -> str:
    """The one-line summary, shared so release.py and this CLI cannot diverge."""
    previous = version_of(p.previous) or "unreleased"
    forced = ", forced" if p.forced else ""
    servers = ", MCP servers changed" if p.servers_changed else ""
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
        if p.servers_changed:
            print(f"          ~ MCP servers: {', '.join(p.servers_changed)}", file=out)
    for s in skips:
        print(f"[skip]    {s.name:<18} no commits since {s.tag or 'the start'}", file=out)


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
                "servers_changed": list(p.servers_changed),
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
