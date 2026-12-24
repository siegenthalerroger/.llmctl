"""Check that every declared source satisfies its provider's rules, without any request.

A declaration fails for a type no provider has or that contradicts its URL, a `track` or
`revision` its provider does not accept, a pin on a source nothing reads, or a URL
declared twice under one key, which leaves no single entry to pin. Shape errors, and a
URL under both keys, belong to the `licences` gate and are not repeated here. check.py
imports `check()` for its `provenance` gate.
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import typer

from .core import cli_options
from .core import provenance as core_provenance
from .sources.base import Provider
from .sources.registry import entry_problems, offline_providers, source_for


class Report(NamedTuple):
    """What one pass over the tree found, and how much it looked at."""

    errors: list[tuple[str, str]]
    files: int
    sources: int


def _repeated_urls(record: core_provenance.Record) -> list[str]:
    counts = Counter((entry.kind, entry.url) for entry in record.entries)
    return [
        f"{kind} -> {url}: declared {count} times, so no single entry can be pinned; merge them"
        for (kind, url), count in counts.items()
        if count > 1
    ]


def _file_problems(record: core_provenance.Record, providers: Mapping[str, Provider]) -> list[str]:
    found = [
        problem
        for entry in record.entries
        for problem in entry_problems(entry.kind, source_for(entry), providers)
    ]
    return found + _repeated_urls(record)


def check(root: Path) -> Report:
    """Every file's findings over the entries the parser could read."""
    providers = offline_providers()
    errors: list[tuple[str, str]] = []
    files = sources = 0
    for path in core_provenance.iter_files(root):
        record = core_provenance.parse(path)
        rel = os.path.relpath(record.path, root).replace("\\", "/")
        errors += [(rel, problem) for problem in _file_problems(record, providers)]
        files += 1
        sources += len(record.entries)
    return Report(errors, files, sources)


def summary(report: Report) -> str:
    return f"checked {report.files} file(s): {report.sources} declared source(s)"


def main(repo: Path = cli_options.REPO_OPTION) -> None:
    """Check every declared source against its provider's rules. Exit 1 if any fail."""
    report = check(repo.resolve())
    for rel, message in report.errors:
        print(f"error: {rel}: {message}", file=sys.stderr)
    print(summary(report))
    if report.errors:
        print(f"{len(report.errors)} error(s)", file=sys.stderr)
    else:
        print("provenance OK")
    raise typer.Exit(1 if report.errors else 0)


def cli() -> None:
    typer.run(main)
