"""Record the upstream revision a reviewer read, on the files the review covered.

`llmctl-accept-source --file F --url U --revision R` writes R as the pin of U in each F.
The revision is always the caller's: looking up the latest one could accept a change
nobody read. Nothing is requested and nothing is committed. Every file is validated
before any is written, so a refusal leaves the tree as it was.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import typer

from .core import cli_options
from .core import provenance as core_provenance
from .core.errors import LlmctlError
from .core.pin_writer import with_pin, write_pin
from .sources.base import Provider
from .sources.registry import entry_problems, offline_providers


class Refusal(LlmctlError):
    """Why nothing was recorded."""


def _only_declaration(record: core_provenance.Record, url: str) -> core_provenance.Entry:
    found = [entry for entry in record.entries if entry.url == url]
    if len(found) == 1:
        return found[0]
    what = (
        f"declared {len(found)} times, so the entry to pin is ambiguous"
        if found
        else "not declared"
    )
    unread = "".join(f"\n  {problem}" for problem in record.malformed)
    raise Refusal(f"{url} is {what}{unread}")


def _kind_to_pin(
    path: Path, url: str, pin: core_provenance.Pin, providers: Mapping[str, Provider]
) -> str:
    """The provenance key to write the pin under, once nothing stands against writing it."""
    entry = _only_declaration(core_provenance.parse(path), url)
    tracking = replace(entry.tracking or core_provenance.Tracking(), pin=pin)
    problems = entry_problems(replace(entry, tracking=tracking), providers)
    if problems:
        raise Refusal("; ".join(problems))
    with_pin(path.read_bytes().decode("utf-8"), kind=entry.kind, url=url, pin=pin)
    return entry.kind


def accept(
    repo: Path, files: list[str], url: str, pin: core_provenance.Pin
) -> list[tuple[str, bool]]:
    """Each file with whether it changed; `Refusal`, writing nothing, if any file fails."""
    providers = offline_providers()
    kinds: dict[str, str] = {}
    refusals = []
    for file in files:
        try:
            kinds[file] = _kind_to_pin(repo / file, url, pin, providers)
        except (LlmctlError, OSError, UnicodeError) as exc:
            refusals.append(f"{file}: {exc}")
    if refusals:
        raise Refusal("\n".join(refusals))
    return [
        (file, write_pin(repo / file, kind=kind, url=url, pin=pin)) for file, kind in kinds.items()
    ]


def main(
    repo: Path = cli_options.REPO_OPTION,
    files: list[str] = typer.Option(
        ...,
        "--file",
        metavar="PATH",
        help="A file the review covered, relative to --repo. Repeatable.",
    ),
    url: str = typer.Option(..., "--url", help="The source as the files declare it."),
    revision: str = typer.Option(
        ..., "--revision", help="The revision that was reviewed: `current` in the audit row."
    ),
) -> None:
    """Record the reviewed revision of one source on the named files."""
    try:
        results = accept(repo.resolve(), files, url, core_provenance.Pin(revision=revision))
    except LlmctlError as exc:
        raise cli_options.die(exc) from None
    for file, changed in results:
        print(f"{file}: {'recorded ' + revision if changed else 'already current'}")


def cli() -> None:
    typer.run(main)
