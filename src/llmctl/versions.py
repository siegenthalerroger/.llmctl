"""The `llmctl-versions` command: each package's next version and why. Writes nothing."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path

import typer

from .core import cli_options
from .core.errors import LlmctlError
from .releases.plan import Plan, Skip, as_json, plan, report


def print_plan(plans: Sequence[Plan], skips: Sequence[Skip], json_out: bool) -> None:
    """The plan as JSON, or as the report with a closing line when nothing is planned."""
    if json_out:
        json.dump(as_json(plans, skips), sys.stdout, indent=2)
        print()
        return
    report(plans, skips)
    if not plans:
        print("\nnothing to release")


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
    print_plan(plans, skips, json_out)


def cli() -> None:
    typer.run(main)
