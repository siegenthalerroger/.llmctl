"""Option declarations and the reporting helpers every command-line entry point here shares: the
`--repo` and `--marketplace` flags, the `--include` and `--exclude` filters, the `Log` type scripts
report through, and `die`, which turns a library error into an exit."""

from __future__ import annotations

import sys
from collections.abc import Callable

import typer

__all__ = [
    "EXCLUDE_OPTION",
    "INCLUDE_OPTION",
    "MARKETPLACE_OPTION",
    "REPO_OPTION",
    "Log",
    "die",
]

# Where a command sends its running commentary. Every script that reports as it
# works takes one of these rather than printing, so a caller can capture it.
Log = Callable[[str], None]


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
