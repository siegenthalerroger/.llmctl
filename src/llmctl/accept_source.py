"""Record the upstream revision a reviewer read, on the files the review covered.

`llmctl-accept-source --file F --url U --revision R` writes R as the pin of U in each F.
The revision is always the caller's: looking up the latest one could accept a change
nobody read. Nothing is requested and nothing is committed. Every file is validated
before any is written, and a failed write restores those already written, so a refusal
leaves the tree as it was unless it names a file it could not restore.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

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


def _inside(repo: Path, file: str) -> Path:
    path = (repo / file).resolve()
    if not path.is_relative_to(repo.resolve()):
        raise Refusal(f"is outside {repo}")
    return path


class Planned(NamedTuple):
    """One write that nothing stands against."""

    file: str
    path: Path
    kind: str
    pin: core_provenance.Pin


def _plan(
    repo: Path, file: str, url: str, revision: str, providers: Mapping[str, Provider]
) -> Planned:
    path = _inside(repo, file)
    entry = _only_declaration(core_provenance.parse(path), url)
    tracking = entry.tracking or core_provenance.Tracking()
    pin = replace(tracking.pin, revision=revision)
    problems = entry_problems(replace(entry, tracking=replace(tracking, pin=pin)), providers)
    if problems:
        raise Refusal("; ".join(problems))
    with_pin(path.read_bytes().decode("utf-8"), kind=entry.kind, url=url, pin=pin)
    return Planned(file, path, entry.kind, pin)


def _restore(originals: Mapping[Path, bytes]) -> list[Path]:
    """Put back every file that differs from its original; the ones that could not be."""
    stuck = []
    for path, original in originals.items():
        try:
            if path.read_bytes() != original:
                path.write_bytes(original)
        except OSError:
            stuck.append(path)
    return stuck


def _write_all(planned: list[Planned], url: str) -> list[tuple[str, bool]]:
    originals: dict[Path, bytes] = {}
    results = []
    for write in planned:
        try:
            originals.setdefault(write.path, write.path.read_bytes())
            changed = write_pin(write.path, kind=write.kind, url=url, pin=write.pin)
        except OSError as exc:
            stuck = "".join(f"\nnot restored, still changed: {p}" for p in _restore(originals))
            raise Refusal(f"{write.file}: {exc}{stuck}") from exc
        results.append((write.file, changed))
    return results


def accept(repo: Path, files: list[str], url: str, revision: str) -> list[tuple[str, bool]]:
    """Each file with whether it changed; `Refusal` if any file fails validation or writing."""
    providers = offline_providers()
    planned = []
    refusals = []
    for file in files:
        try:
            planned.append(_plan(repo, file, url, revision, providers))
        except (LlmctlError, OSError, UnicodeError) as exc:
            refusals.append(f"{file}: {exc}")
    if refusals:
        raise Refusal("\n".join(refusals))
    return _write_all(planned, url)


def main(
    repo: Path = cli_options.REPO_OPTION,
    files: list[str] = typer.Option(
        ...,
        "--file",
        metavar="PATH",
        help="A file the review covered, inside --repo and relative to it. Repeatable.",
    ),
    url: str = typer.Option(..., "--url", help="The source as the files declare it."),
    revision: str = typer.Option(
        ..., "--revision", help="The revision that was reviewed: `current` in the audit row."
    ),
) -> None:
    """Record the reviewed revision of one source on the named files."""
    try:
        results = accept(repo.resolve(), files, url, revision)
    except LlmctlError as exc:
        raise cli_options.die(exc) from None
    for file, changed in results:
        print(f"{file}: {'recorded ' + revision if changed else 'already current'}")


def cli() -> None:
    typer.run(main)
