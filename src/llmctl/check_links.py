"""Check that every relative Markdown link in the repository's own files resolves.

A link `[text](path/to/file.md#heading)` fails when the file or directory it
names does not exist, or, for a Markdown target, when `#heading` matches no
heading (GitHub's slug) or explicit `<a id>` anchor in it. A bare `#heading`
is checked against the file it is in. URLs with a scheme, absolute paths and
queries-only targets are not relative links and are left alone; so are links
inside code. Whether a link still resolves once a prompt or agent is deployed
elsewhere is a different question, which the `frontmatter` gate asks.

check.py imports `check()` for its `links` gate.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Final, NamedTuple
from urllib.parse import unquote

import typer

from .core import cli_options
from .core.errors import WorkspaceError
from .core.git import git
from .core.markdown_links import _fence_blocks, link_targets

__all__ = ["Report", "check", "cli", "slugs"]

# Directories that hold copies or dependencies, never this repository's own files.
_SKIPPED_DIRS: Final = frozenset({".git", "node_modules", ".venv", "apm_modules"})
# Sources the packer copies to another root, where their links resolve; here they would not.
_DEPLOYED_ELSEWHERE: Final = frozenset({"README.marketplace.md"})
# Snapshots of a marketplace root, compared byte for byte by the tests, so their links
# resolve against the tree they were packed into.
_SNAPSHOT_DIRS: Final = ("tests/golden/",)
_NON_RELATIVE: Final = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|/|\?)", re.IGNORECASE)
_ATX_HEADING: Final = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_SETEXT_UNDERLINE: Final = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_EXPLICIT_ANCHOR: Final = re.compile(r"""<a\s[^>]*?\b(?:id|name)=["']([^"']+)["']""", re.IGNORECASE)
_LINK_TEXT: Final = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_NOT_SLUG: Final = re.compile(r"[^\w\- ]", re.UNICODE)


class Report(NamedTuple):
    """What one pass found. `errors` fail the gate."""

    errors: list[tuple[str, str]]
    checked: int


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading: markup dropped, lower-cased, spaces to hyphens."""
    text = _LINK_TEXT.sub(r"\1", heading)
    text = re.sub(r"<[^>]+>", "", text).replace("`", "").replace("*", "")
    text = re.sub(r"(?<!\w)_|_(?!\w)", "", text)
    return _NOT_SLUG.sub("", text.strip().lower()).replace(" ", "-")


def slugs(text: str) -> set[str]:
    """Every anchor `text` offers: heading slugs (repeats get `-1`, `-2`) and `<a id>`."""
    anchors: set[str] = set()
    seen: dict[str, int] = {}

    def add(heading: str) -> None:
        base = _slug(heading)
        count = seen.get(base, 0)
        seen[base] = count + 1
        anchors.add(base if count == 0 else f"{base}-{count}")

    for block, fenced in _fence_blocks(text):
        if fenced:
            continue
        lines = block.splitlines()
        for index, line in enumerate(lines):
            if match := _ATX_HEADING.match(line):
                add(match.group(1) or "")
            elif (
                index
                and _SETEXT_UNDERLINE.match(line)
                and lines[index - 1].strip()
                and not _ATX_HEADING.match(lines[index - 1])
            ):
                add(lines[index - 1])
        anchors.update(_EXPLICIT_ANCHOR.findall(block))
    return anchors


def _markdown_files(repo: Path) -> list[Path]:
    """The repository's tracked and unignored Markdown files; a walk where git is no help."""
    try:
        listed = git(
            ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.md"],
            repo,
            strip_whitespace=False,
        )
    except (WorkspaceError, OSError):
        found = [
            path
            for path in repo.rglob("*.md")
            if not _SKIPPED_DIRS.intersection(path.relative_to(repo).parts)
        ]
    else:
        found = [repo / name for name in listed.split("\0") if name]
    return sorted(
        path
        for path in found
        if path.is_file()
        and (rel := path.relative_to(repo).as_posix()) not in _DEPLOYED_ELSEWHERE
        and not rel.startswith(_SNAPSHOT_DIRS)
    )


def _problem(source: Path, target: str, repo: Path, anchors: dict[Path, set[str]]) -> str | None:
    """Why `target`, written in `source`, does not resolve; None when it does."""
    if _NON_RELATIVE.match(target):
        return None
    raw_path, _, raw_fragment = target.partition("#")
    raw_path = raw_path.split("?", 1)[0]
    destination = source
    if raw_path:
        # normpath, not resolve(): a symlink must not move the target out of the tree it names.
        destination = Path(os.path.normpath(source.parent / unquote(raw_path)))
        if not destination.exists():
            return f"link target `{target}` does not exist"
    fragment = unquote(raw_fragment)
    if not fragment or destination.suffix.lower() != ".md" or not destination.is_file():
        return None
    if destination not in anchors:
        anchors[destination] = slugs(destination.read_text(encoding="utf-8", errors="replace"))
    if fragment.lower() not in {a.lower() for a in anchors[destination]}:
        where = "this file" if destination == source else destination.relative_to(repo).as_posix()
        return f"link `{target}` names a heading that {where} does not have"
    return None


def check(repo: Path) -> Report:
    """Every unresolved relative link in `repo`'s Markdown files."""
    repo = repo.resolve()
    errors: list[tuple[str, str]] = []
    anchors: dict[Path, set[str]] = {}
    files = _markdown_files(repo)
    for path in files:
        rel = path.relative_to(repo).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for target in dict.fromkeys(link_targets(text)):
            if message := _problem(path, target, repo, anchors):
                errors.append((rel, message))
    return Report(errors, len(files))


def echo_report(report: Report) -> None:
    """Each broken link on its own line, then the count of files checked and links broken."""
    for rel, message in report.errors:
        typer.echo(f"{rel}: {message}")
    typer.echo(f"checked {report.checked} file(s), {len(report.errors)} broken link(s)")


def main(repo: Path = cli_options.REPO_OPTION) -> None:
    """Print every relative Markdown link that does not resolve. Exit 1 if any."""
    report = check(repo)
    echo_report(report)
    raise typer.Exit(1 if report.errors else 0)


def cli() -> None:
    typer.run(main)
