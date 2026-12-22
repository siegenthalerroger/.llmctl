"""What each package's next version would be, and why. Writes nothing.

A package is planned when `packages/<dir>/` has commits since its last
`<name>@<version>` tag, when its bundle's agent copies would go stale
(`McpServerChanges.EXPLANATION`), or when its last tag was packed with an
older packer layout (`LayoutChange.EXPLANATION`). The version is `YYYY.M.N`, counting that
package's releases within the UTC month. Packages, their agents, their servers
and the catalogue are read from one snapshot: HEAD for a release, which is what
it exports, or the worktree for a local pack. release.py imports `plan()`
rather than keeping a second copy, so the preview cannot disagree with what is
published. The scheme is in CONTRIBUTING.md#releasing.
"""

from __future__ import annotations

import functools
import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar, NamedTuple, TextIO, assert_never

import typer

from . import cli_options, harness_layout, workspace
from . import commits as commitlib
from .bundle_inputs import McpServers, agent_copies_depend_on_servers, mcp_servers_at
from .cli_options import Log
from .errors import LlmctlError, WorkspaceError
from .git import fetch_tags, git
from .workspace import Package

CALVER_RE = re.compile(r"^(?P<y>\d{4})\.(?P<m>\d{1,2})\.(?P<n>\d+)$")


@dataclass(frozen=True, slots=True)
class Commits:
    """Released because commits touched the package since its last tag."""

    commits: tuple[commitlib.Commit, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class McpServerChanges:
    """Released with no commit of its own, because the servers its agent copies name changed."""

    EXPLANATION: ClassVar[str] = (
        "its restricted agents' Claude, Copilot and Codex copies name the marketplace's MCP "
        "servers and the plugins that bundle them, so its bundle is re-packed when those change"
    )

    added: McpServers
    removed: McpServers

    def labels(self) -> list[str]:
        """`+server (plugin ID)` for each server added, then `-server (plugin ID)` per removal."""
        return [f"+{s.server} ({s.plugin_id})" for s in sorted(self.added)] + [
            f"-{s.server} ({s.plugin_id})" for s in sorted(self.removed)
        ]


@dataclass(frozen=True, slots=True, kw_only=True)
class LayoutChange:
    """Released with no commit of its own, because its last tag was packed with an older layout."""

    EXPLANATION: ClassVar[str] = (
        "the files the packer writes into every bundle beside the package's own content "
        "changed shape, and a plugin host only picks up a bundle whose version moved; "
        "the package's content did not change"
    )

    previous: int
    current: int


@dataclass(frozen=True, slots=True)
class Forced:
    """Released with neither, because `--force` or `--version` asked for it."""


Reason = Commits | McpServerChanges | LayoutChange | Forced


@dataclass(frozen=True, slots=True, kw_only=True)
class Plan:
    """A package that will be released, and why.

    `mismatches` is [(subject, scope)]: commits whose scope names a package
    other than the one whose paths they touched.

    `layout` is the layout change this release carries whatever its reason, so a
    release with commits still says how its bundle moved; None when it carries none.
    """

    directory: str
    name: str
    previous: str | None
    next: str
    reason: Reason
    mismatches: list[tuple[str, str]]
    layout: LayoutChange | None = None

    @property
    def commits(self) -> tuple[commitlib.Commit, ...]:
        return self.reason.commits if isinstance(self.reason, Commits) else ()


def reason_for(
    history: Sequence[commitlib.Commit],
    changes: McpServerChanges | None,
    *,
    forced: bool,
    layout: LayoutChange | None = None,
) -> Reason | None:
    """Why a package is released, the strongest reason first; None when it is not."""
    if history:
        return Commits(tuple(history))
    if changes is not None:
        return changes
    if layout is not None:
        return layout
    return Forced() if forced else None


LAYOUT_TRAILER = "Packer-Layout"
_LAYOUT_RE = re.compile(rf"^{LAYOUT_TRAILER}: (\d+)$", re.MULTILINE)


def tag_message(name: str, version: str, notes: str = "") -> str:
    """The annotation of a release tag: the release, its notes, and the packer layout.

    The notes ride along so the marketplace changelog can be rebuilt from tags
    alone, pull request prose included, in a workspace that cannot publish a
    release page. The layout trailer stays last, where `layout_of` reads it.
    """
    body = f"{notes.strip()}\n\n" if notes.strip() else ""
    return f"{name} {version}\n\n{body}{LAYOUT_TRAILER}: {harness_layout.LAYOUT}"


def annotation(repo: Path | str, tag: str) -> str | None:
    """The message of an annotated `tag`; None for a lightweight one.

    A lightweight tag has no annotation of its own (`%(contents)` would be the
    commit message), so it has none to report.
    """
    out = git(["for-each-ref", f"refs/tags/{tag}", "--format=%(objecttype)%00%(contents)"], repo)
    kind, _, contents = out.partition("\0")
    return contents if kind == "tag" else None


def layout_of(repo: Path | str, tag: str) -> int:
    """The packer layout `tag` records; 0 for a tag cut before layouts were recorded."""
    found = _LAYOUT_RE.findall(annotation(repo, tag) or "")
    return int(found[-1]) if found else 0


def notes_of(repo: Path | str, tag: str) -> str:
    """The release notes `tag` records; "" for a tag cut before notes were recorded."""
    contents = annotation(repo, tag) or ""
    body = contents.partition("\n")[2]
    trailers = list(_LAYOUT_RE.finditer(body))
    if trailers:
        body = body[: trailers[-1].start()]
    return body.strip()


def layout_forcing_rerelease(repo: Path | str, tag: str) -> LayoutChange | None:
    """The layout change since `tag` that re-releases its package; None when it is current."""
    previous = layout_of(repo, tag)
    if previous >= harness_layout.LAYOUT:
        return None
    return LayoutChange(previous=previous, current=harness_layout.LAYOUT)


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


def server_changes_forcing_rerelease(
    repo: Path | str,
    package: Package,
    previous: str,
    *,
    servers_at: Callable[[str | None], McpServers],
) -> McpServerChanges | None:
    """The MCP server changes from `previous` to where `package` was read that re-release it.

    None when the servers did not change or no agent copy in `package` names
    them. `servers_at` looks the servers up by ref (None: the worktree).
    """
    before, after = servers_at(previous), servers_at(package.ref)
    if before == after or not agent_copies_depend_on_servers(repo, package):
        return None
    return McpServerChanges(added=after - before, removed=before - after)


def plan(
    repo: Path | str,
    *,
    ref: str | None,
    only: Sequence[str] = (),
    force: bool = False,
    version: str | None = None,
    fetch: bool = True,
    log: Log = print,
) -> tuple[list[Plan], list[Skip]]:
    """(plans, skips): the selected packages, plus every package a layout change moves.

    `only` narrows which packages a release is about, but not a layout change: a
    bundle packed under an older layout moves to new paths, and a plugin host only
    picks that up at a new version. So a package whose last tag records an older
    layout is planned whether or not `only` names it, and every such package gets
    a new version in the same run. The skips are the selected packages with nothing
    to release.

    Packages, agents, servers and the catalogue are read at `ref`, or from the
    worktree when it is None: the snapshot the caller then packs.
    """
    repo = Path(repo)
    selected = {p.name for p in workspace.select(repo, list(only), ref=ref)}
    if (force or version) and not only:
        raise WorkspaceError("--force/--version need --package to say which")
    if version and len(selected) != 1:
        raise WorkspaceError("--version applies to exactly one --package")

    if fetch:
        fetch_tags(repo, log=log)

    servers_at = functools.cache(functools.partial(mcp_servers_at, repo))
    plans, skips = [], []
    for package in workspace.packages(repo, ref=ref):
        tag = last_tag(repo, package.name)
        history = commitlib.log(
            repo, f"{tag}..HEAD" if tag else "", f"packages/{package.directory}"
        )
        if package.name in selected:
            reason, layout = _selected_reason(
                repo, package, tag, history, servers_at=servers_at, forced=force or bool(version)
            )
        else:
            reason, layout = _layout_reason(repo, tag, history)
        if reason is None:
            if package.name in selected:
                skips.append(Skip(package.directory, package.name, tag, version_of(tag)))
            continue
        if version and package.name in selected:
            check_forced(repo, package.name, tag, version)
            target = version
        else:
            target = next_version(repo, package.name)
        plans.append(
            Plan(
                directory=package.directory,
                name=package.name,
                previous=tag,
                next=target,
                reason=reason,
                mismatches=_mismatches(history, package),
                layout=layout,
            )
        )
    return plans, skips


def _selected_reason(
    repo: Path | str,
    package: Package,
    tag: str | None,
    history: Sequence[commitlib.Commit],
    *,
    servers_at: Callable[[str | None], McpServers],
    forced: bool,
) -> tuple[Reason | None, LayoutChange | None]:
    """Why a selected package is released, and the layout change it carries, if any."""
    changes = layout = None
    if tag and not history:
        changes = server_changes_forcing_rerelease(repo, package, tag, servers_at=servers_at)
    if tag:
        layout = layout_forcing_rerelease(repo, tag)
    return reason_for(history, changes, forced=forced, layout=layout), layout


def _layout_reason(
    repo: Path | str, tag: str | None, history: Sequence[commitlib.Commit]
) -> tuple[Reason | None, LayoutChange | None]:
    """Why an unselected package is released: commits or a layout change, never a server."""
    layout = layout_forcing_rerelease(repo, tag) if tag else None
    if layout is None:
        return None, None
    return reason_for(history, None, forced=False, layout=layout), layout


def _mismatches(history: Sequence[commitlib.Commit], package: Package) -> list[tuple[str, str]]:
    """Commits whose scope names a package other than the one whose paths they touched."""
    return [
        (c.subject, parsed.scope)
        for c in history
        for parsed in [commitlib.parse(c.subject)]
        if parsed and parsed.scope and parsed.scope != package.directory
    ]


def _reason_label(reason: Reason) -> str:
    match reason:
        case Commits(commits):
            return f"{len(commits)} commit(s)"
        case McpServerChanges():
            return "MCP servers changed"
        case LayoutChange():
            return "packer layout changed"
        case Forced():
            return "forced"
        case _:
            assert_never(reason)


def line(p: Plan) -> str:
    """The one-line summary, shared so release.py and this CLI cannot diverge."""
    previous = version_of(p.previous) or "unreleased"
    return (
        f"[release] {p.name:<18} {previous} -> {p.next:<10} "
        f"({_reason_label(p.reason)} since {p.previous or 'the start'})"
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
        if isinstance(p.reason, McpServerChanges):
            labels = ", ".join(p.reason.labels())
            print(f"          ~ MCP servers: {labels}", file=out)
        if p.layout is not None:
            print(f"          ~ packer layout {p.layout.previous} -> {p.layout.current}", file=out)
    for s in skips:
        print(f"[skip]    {s.name:<18} no commits since {s.tag or 'the start'}", file=out)


def _changes_json(reason: Reason) -> dict[str, list[dict[str, str]]] | None:
    if not isinstance(reason, McpServerChanges):
        return None
    return {
        side: [pair._asdict() for pair in sorted(pairs)]
        for side, pairs in (("added", reason.added), ("removed", reason.removed))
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
                "forced": isinstance(p.reason, Forced),
                "mcp_server_changes": _changes_json(p.reason),
                "layout_change": (
                    {"previous": p.layout.previous, "current": p.layout.current}
                    if p.layout is not None
                    else None
                ),
                "scope_mismatches": [{"subject": s, "scope": c} for s, c in p.mismatches],
            }
            for p in plans
        ],
        "skipped": [{"name": s.name, "since": s.tag, "version": s.version} for s in skips],
    }


def main(
    repo: Path = cli_options.REPO_OPTION,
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
            repo.resolve(),
            ref="HEAD",
            only=package,
            force=force,
            version=version or None,
            fetch=not no_fetch,
        )
    except LlmctlError as exc:
        raise cli_options.die(exc) from None
    if json_out:
        json.dump(as_json(plans, skips), sys.stdout, indent=2)
        print()
        return
    report(plans, skips)
    if not plans:
        print("\nnothing to release")


def cli() -> None:
    typer.run(main)
