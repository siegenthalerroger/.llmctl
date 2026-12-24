"""Record the upstream revision a reviewer read, on the files the review covered.

`llmctl-accept-source --file F --url U --revision R` writes R as the pin of U in each F.
The revision is always the caller's: looking up the latest one could accept a change
nobody read. Nothing is requested and nothing is committed. Every file is validated and
its new content rendered before any is written, and exactly that content is written. A
file is written only if it still holds what was validated when checked just before the
write. A file that has changed, or a failed write, restores the files already written, so
a refusal leaves this command's changes undone unless it names a file it could not
restore. A restore overwrites only content this run stored or, after an interrupted write,
a beginning of it. Check and write are not atomic: an edit made between them is lost.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import typer

from .core import cli_options
from .core import provenance as core_provenance
from .core.errors import LlmctlError
from .core.pin_writer import pinned_bytes
from .sources.base import Provider
from .sources.registry import entry_problems, offline_providers, source_for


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


def _resolve_repo_file(repo: Path, file: str) -> Path:
    path = (repo / file).resolve()
    if not path.is_relative_to(repo.resolve()):
        raise Refusal(f"is outside {repo}")
    return path


class PlannedEdit(NamedTuple):
    """One validated write: the content it was made from and the content to store."""

    file: str
    path: Path
    original: bytes
    rendered: bytes


def _plan(
    repo: Path, file: str, url: str, revision: str, providers: Mapping[str, Provider]
) -> PlannedEdit:
    path = _resolve_repo_file(repo, file)
    original = path.read_bytes()
    text = original.decode("utf-8")
    entry = _only_declaration(core_provenance.parse_text(text, path), url)
    source = source_for(entry)
    pin = replace(source.accepted, revision=revision)
    problems = entry_problems(entry.kind, replace(source, accepted=pin), providers)
    if problems:
        raise Refusal("; ".join(problems))
    rendered = pinned_bytes(original, kind=entry.kind, url=url, pin=pin)
    return PlannedEdit(file, path, original, rendered)


def _write_bytes(path: Path, data: bytes) -> None:
    path.write_bytes(data)


def _undo(edit: PlannedEdit, *, interrupted: bool) -> str:
    """Put the original back, returning what stands in the way, if anything.

    Only content this run stored is overwritten: all of what it rendered or, after an
    interrupted write, any beginning of it.
    """
    try:
        current = edit.path.read_bytes()
        if current == edit.original:
            return ""
        ours = edit.rendered.startswith(current) if interrupted else current == edit.rendered
        if not ours:
            return f"\nnot restored, changed by something else: {edit.path}"
        _write_bytes(edit.path, edit.original)
    except OSError:
        return f"\nnot restored, still changed: {edit.path}"
    return ""


def _rolled_back(
    reason: str, written: Iterable[PlannedEdit], *, interrupted: PlannedEdit | None = None
) -> Refusal:
    stuck = [_undo(edit, interrupted=False) for edit in written]
    if interrupted:
        stuck.append(_undo(interrupted, interrupted=True))
    return Refusal(reason + "".join(stuck))


def _write_all(planned: list[PlannedEdit]) -> list[tuple[str, bool]]:
    written: dict[Path, PlannedEdit] = {}
    results = []
    for edit in planned:
        if edit.path in written:
            results.append((edit.file, False))
            continue
        try:
            current = edit.path.read_bytes()
        except OSError as exc:
            raise _rolled_back(f"{edit.file}: {exc}", written.values()) from exc
        if current != edit.original:
            reason = f"{edit.file}: changed since it was validated, so it was left as it is"
            raise _rolled_back(reason, written.values())
        changed = edit.rendered != edit.original
        if changed:
            try:
                _write_bytes(edit.path, edit.rendered)
            except OSError as exc:
                reason = f"{edit.file}: {exc}"
                raise _rolled_back(reason, written.values(), interrupted=edit) from exc
            written[edit.path] = edit
        results.append((edit.file, changed))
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
    return _write_all(planned)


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
