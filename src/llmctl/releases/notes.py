"""Release notes for one package, from its commits and the pull requests behind them.

The commits say what changed, grouped by conventional-commit type -- the whole job
the type still does now that it sizes no version. The pull request says why, in the
section under its `## Release notes` heading, and only that section, so review
chatter stays out. A commit with neither contributes its subject line.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from llmctl.core import commits as core_commits
from llmctl.core import workspace
from llmctl.core.cli_options import Log
from llmctl.core.errors import WorkspaceError
from llmctl.core.git import git
from llmctl.core.workspace import Package
from llmctl.harness import inputs as harness_inputs
from llmctl.harness import layout as harness_layout

from . import plan as release_plan
from .plan import Forced, LayoutChange, McpServerChanges, Plan

if TYPE_CHECKING:
    from pathlib import Path

    from llmctl.core.github import GitHub

__all__ = [
    "GROUPS",
    "build",
    "extract_release_notes",
    "group_of",
    "migration_notes",
    "pull_request_sections",
    "reason_paragraph",
    "tag_plan",
]

# Ordered, because the order is the message: what breaks, then what is new,
# then what is fixed, then everything else.
GROUPS = (
    ("breaking", "Breaking changes"),
    ("feat", "Features"),
    ("fix", "Fixes"),
    ("docs", "Documentation"),
    ("other", "Other changes"),
)

SECTION_RE = re.compile(r"(?mis)^##\s+release\s+notes\s*$\n(.*?)(?=^##\s|\Z)")


def extract_release_notes(body: str) -> str:
    """The `## Release notes` section of a pull request body, or ""."""
    match = SECTION_RE.search(body or "")
    return match.group(1).strip() if match else ""


def group_of(commit: core_commits.Commit) -> str:
    if core_commits.breaking(commit):
        return "breaking"
    parsed = core_commits.parse(commit.subject)
    if parsed and parsed.type in ("feat", "fix", "docs"):
        return parsed.type
    return "other"


def build(
    plan: Plan,
    owner: str = "",
    repo: str = "",
    *,
    client: GitHub | None = None,
    log: Log = print,
    cache: dict[str, list[dict]] | None = None,
) -> str:
    """The notes body for one release plan.

    `client` is optional: without a token there is no pull request lookup, so
    the notes are the commit list alone rather than nothing. `cache` is shared
    across the packages of one release, because a commit touching two of them
    is one pull request, not two lookups.
    """
    lines = [reason_paragraph(plan), ""]
    for text in migration_notes(plan.layout):
        lines += [text, ""]
    grouped = {key: [] for key, _ in GROUPS}
    for commit in plan.commits:
        grouped[group_of(commit)].append(commit)
    for key, heading in GROUPS:
        if not grouped[key]:
            continue
        lines.append(f"### {heading}")
        lines.append("")
        for commit in grouped[key]:
            lines.append(f"- {commit.subject} (`{commit.sha[:7]}`)")
        lines.append("")

    sections = pull_request_sections(plan, owner, repo, client, log=log, cache=cache)
    if sections:
        lines.append("## Release notes")
        lines.append("")
        for number, title, text in sections:
            lines.append(f"### #{number} {title}")
            lines.append("")
            lines.append(text)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def migration_notes(layout: LayoutChange | None) -> list[str]:
    """The steps a user takes for each layout the release moved through, oldest first."""
    if layout is None:
        return []
    return [
        harness_layout.LAYOUT_NOTES[number].rstrip()
        for number in range(layout.previous + 1, layout.current + 1)
        if number in harness_layout.LAYOUT_NOTES
    ]


def reason_paragraph(plan: Plan) -> str:
    """What the notes open with: where the commits below come from, or why there are none."""
    since = plan.previous or "the start of the package"
    match plan.reason:
        case McpServerChanges():
            changes = ", ".join(f"`{label}`" for label in plan.reason.labels())
            return (
                f"No commits in `packages/{plan.directory}` since {since}. Re-packed because "
                f"the marketplace's MCP servers or their plugin IDs changed ({changes}): "
                f"{McpServerChanges.EXPLANATION}."
            )
        case LayoutChange(previous=previous, current=current):
            return (
                f"No commits in `packages/{plan.directory}` since {since}. Re-packed for packer "
                f"layout {current} (it was {previous}) with no content change: "
                f"{LayoutChange.EXPLANATION}."
            )
        case Forced():
            return (
                f"No commits in `packages/{plan.directory}` since {since}; re-released on request."
            )
        case _:
            return f"Commits in `packages/{plan.directory}` since {since}."


def pull_request_sections(
    plan: Plan,
    owner: str,
    repo: str,
    client: GitHub | None,
    *,
    log: Log = print,
    cache: dict[str, list[dict]] | None = None,
) -> list[tuple[int, str, str]]:
    """(number, title, text) for every distinct PR behind these commits that
    carries a `## Release notes` section."""
    if not client or not owner or not repo:
        return []
    cache = {} if cache is None else cache
    seen, sections = set(), []
    for commit in plan.commits:
        if commit.sha in cache:
            pulls = cache[commit.sha]
        else:
            try:
                pulls = client.pulls_for_commit(owner, repo, commit.sha)
            except Exception as exc:  # notes must not fail a release
                log(f"[notes] could not read pull requests for {commit.sha[:7]}: {exc}")
                pulls = []
            cache[commit.sha] = pulls
        for pull in pulls:
            number = pull.get("number")
            if number in seen:
                continue
            seen.add(number)
            text = extract_release_notes(pull.get("body") or "")
            if text:
                sections.append((number, str(pull.get("title") or ""), text))
    return sections


def tag_plan(ws: Path, package: Package, tag: str) -> release_plan.Plan:
    """A Plan for a tag already cut, so its notes read like a fresh release's."""
    siblings = git(["tag", "--list", f"{package.name}@*", "--sort=-v:refname"], ws).split()
    target = release_plan.version_key(release_plan.version_of(tag))
    previous = next(
        (t for t in siblings if release_plan.version_key(release_plan.version_of(t)) < target), None
    )
    commits = core_commits.log(
        ws, f"{previous}..{tag}" if previous else tag, f"packages/{package.directory}"
    )
    changes = None
    if previous and not commits:
        changes = release_plan.server_changes_forcing_rerelease(
            ws,
            _package_at(ws, package, tag),
            previous,
            servers_at=lambda ref: harness_inputs.mcp_servers_at(ws, ref),
        )
    layout = _layout_between(ws, previous, tag) if previous else None
    # A tag that exists was released for some reason; without commits, a server
    # change or a layout change it was a forced one.
    reason = (
        release_plan.reason_for(commits, changes, forced=True, layout=layout)
        or release_plan.Forced()
    )
    return release_plan.Plan(
        directory=package.directory,
        name=package.name,
        previous=previous,
        next=release_plan.version_of(tag),
        reason=reason,
        mismatches=[],
        layout=layout,
    )


def _layout_between(ws: Path, previous: str, tag: str) -> release_plan.LayoutChange | None:
    """The layout change a release made over `previous`, None when the layout did not move."""
    before, after = release_plan.layout_of(ws, previous), release_plan.layout_of(ws, tag)
    if before >= after:
        return None
    return release_plan.LayoutChange(previous=before, current=after)


def _package_at(ws: Path, package: Package, tag: str) -> Package:
    """`package` as committed at its own `tag`, so its agents are the released ones."""
    for found in workspace.packages(ws, ref=tag):
        if found.name == package.name:
            return found
    raise WorkspaceError(f"{tag}: no package named {package.name} at that tag")
