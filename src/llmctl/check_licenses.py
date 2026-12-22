"""Check that every file's licence can carry the upstream terms it inherits.

Per provenance entry: does the fidelity mean expression was copied, and if so can
this file's effective licence satisfy that upstream's? Every declaration the parser
could not read, and every borrowing whose fidelity is left to a default that denies it,
fails here: this gate is the one place those show. check.py imports `check()` for its
`licences` gate. Rules: CONTRIBUTING.md#licensing.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import NamedTuple

import typer

from .core import cli_options
from .core import provenance as prov


class Report(NamedTuple):
    """What one pass over the tree found. `errors` fail the gate; `warnings` do not."""

    errors: list[tuple[str, str]]
    warnings: list[tuple[str, str]]
    records: list[prov.Record]
    tracked: list[prov.Entry]
    obligated: list[prov.Entry]


class _EntryView(NamedTuple):
    """One provenance entry, with the file it sits in and what the file declares."""

    rel: str
    record: prov.Record
    entry: prov.Entry

    @property
    def fidelity(self) -> str:
        return prov.effective_fidelity(self.entry)

    @property
    def upstream(self) -> str:
        return self.entry.license or ""

    @property
    def where(self) -> str:
        return f"{self.entry.kind} -> {self.entry.url}"


class _Verdict(NamedTuple):
    """What one entry rule found. Returning one ends that entry's checks."""

    errors: list[tuple[str, str]]
    warnings: list[tuple[str, str]]


def _malformed(record: prov.Record, rel: str) -> list[tuple[str, str]]:
    # Each problem already says what it costs: a block, an entry or a field.
    return [(rel, problem) for problem in record.malformed]


def _unknown_declared(record: prov.Record, rel: str) -> list[tuple[str, str]]:
    declared = record.declared
    if not declared or declared in prov.KNOWN_LICENSES:
        return []
    return [
        (
            rel,
            "declares unknown licence `{}`; known: {}".format(
                declared, ", ".join(prov.KNOWN_LICENSES)
            ),
        )
    ]


def _took_without_fidelity(view: _EntryView) -> _Verdict | None:
    entry = view.entry
    if not (entry.kind == prov.BINDING and entry.took and not entry.fidelity):
        return None
    # `took` records a borrowing; the binding default says nothing was reproduced.
    # Nothing in `took` tells an idea from copied wording, so the gate does not
    # guess: left to the default, reproduced wording would pass obligation-free.
    return _Verdict(
        [
            (
                view.rel,
                f"{view.where}: `took` is set but `fidelity` is not - state it: "
                "`inspiration-only` or `structural-echo` if no wording was copied, "
                "`partly-derived` or `largely-derived` plus the upstream `license` "
                "if it was",
            )
        ],
        [],
    )


def _unknown_fidelity(view: _EntryView) -> _Verdict | None:
    entry = view.entry
    if not entry.fidelity or entry.fidelity in prov.FIDELITIES:
        return None
    return _Verdict(
        [
            (
                view.rel,
                "{}: unknown fidelity `{}`; allowed: {}".format(
                    view.where, entry.fidelity, ", ".join(prov.FIDELITIES)
                ),
            )
        ],
        [],
    )


def _without_obligation(view: _EntryView) -> _Verdict | None:
    entry = view.entry
    if prov.OBLIGATION.get(view.fidelity, True):
        return None
    # Nothing protected was copied, so no upstream terms attach. A licence
    # may still be recorded for the notices, but is not required.
    if entry.license and entry.license not in prov.KNOWN_LICENSES:
        return _Verdict([], [(view.rel, f"{view.where}: unrecognised licence `{entry.license}`")])
    return _Verdict([], [])


def _missing_upstream(view: _EntryView) -> _Verdict | None:
    if view.upstream:
        return None
    return _Verdict(
        [
            (
                view.rel,
                f"{view.where}: fidelity `{view.fidelity}` copies expression, so the "
                "upstream `license:` is required",
            )
        ],
        [],
    )


def _unknown_upstream(view: _EntryView) -> _Verdict | None:
    if view.upstream in prov.PERMITTED_OUTBOUND:
        return None
    return _Verdict([(view.rel, f"{view.where}: unknown upstream licence `{view.upstream}`")], [])


def _no_grant(view: _EntryView) -> _Verdict | None:
    if prov.PERMITTED_OUTBOUND[view.upstream]:
        return None
    return _Verdict(
        [
            (
                view.rel,
                f"{view.where}: upstream is `{view.upstream}` - no grant of rights, so no "
                "licence can carry it. Reduce the borrowing to a fidelity that "
                "attaches no terms (inspiration-only or structural-echo), or drop it",
            )
        ],
        [],
    )


def _not_permitted(view: _EntryView) -> _Verdict | None:
    permitted = prov.PERMITTED_OUTBOUND[view.upstream]
    effective = view.record.effective
    if effective in permitted:
        return None
    source = " (declared)" if view.record.declared else " (repo default)"
    return _Verdict(
        [
            (
                view.rel,
                "{}: upstream `{}` at fidelity `{}` requires this file "
                "to be one of [{}], but it is `{}`{}".format(
                    view.where,
                    view.upstream,
                    view.fidelity,
                    ", ".join(permitted),
                    effective,
                    source,
                ),
            )
        ],
        [],
    )


_ENTRY_RULES = (
    _took_without_fidelity,
    _unknown_fidelity,
    _without_obligation,
    _missing_upstream,
    _unknown_upstream,
    _no_grant,
    _not_permitted,
)


def _entry_verdict(view: _EntryView) -> _Verdict:
    """The first rule that speaks for an entry decides it; none means it passes."""
    for rule in _ENTRY_RULES:
        if (verdict := rule(view)) is not None:
            return verdict
    return _Verdict([], [])


def check_file(
    record: prov.Record, root: Path
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return (errors, warnings) for one parsed file."""
    rel = os.path.relpath(record.path, root).replace("\\", "/")
    errors = [*_malformed(record, rel), *_unknown_declared(record, rel)]
    warnings = []
    for entry in record.entries:
        verdict = _entry_verdict(_EntryView(rel=rel, record=record, entry=entry))
        errors.extend(verdict.errors)
        warnings.extend(verdict.warnings)
    return errors, warnings


def check(root: Path) -> Report:
    """Every file's findings, plus the counts the summary line reports."""
    errors, warnings, records = [], [], []
    for path in prov.iter_files(root):
        record = prov.parse(path)
        records.append(record)
        e, w = check_file(record, root)
        errors.extend(e)
        warnings.extend(w)
    tracked = [e for r in records for e in r.entries if e.kind == "adaptedFrom"]
    obligated = [
        e
        for r in records
        for e in r.entries
        if prov.OBLIGATION.get(prov.effective_fidelity(e), True)
    ]
    return Report(errors, warnings, records, tracked, obligated)


def summary(report: Report) -> str:
    entries = sum(len(r.entries) for r in report.records)
    return (
        f"checked {len(report.records)} file(s): {entries} provenance entr(ies), "
        f"{len(report.obligated)} carrying an upstream obligation"
    )


def entry_payload(root: Path, report: Report) -> list[dict[str, object]]:
    """One row per provenance entry, with the file it sits in and the fidelity it resolves to."""
    return [
        {
            "file": os.path.relpath(r.path, root).replace("\\", "/"),
            "kind": e.kind,
            "url": e.url,
            "license": e.license,
            "fidelity": prov.effective_fidelity(e),
            "effectiveLicense": r.effective,
        }
        for r in report.records
        for e in r.entries
    ]


def report_payload(root: Path, report: Report) -> dict[str, object]:
    """The `--json` document: the counts, every finding, and each entry's resolved terms."""
    return {
        "files": len(report.records),
        "trackedEntries": len(report.tracked),
        "obligationBearing": len(report.obligated),
        "errors": [{"file": f, "message": m} for f, m in report.errors],
        "warnings": [{"file": f, "message": m} for f, m in report.warnings],
        "entries": entry_payload(root, report),
    }


def print_text_report(report: Report) -> None:
    """Warnings and errors to stderr, then the summary and the verdict on stdout."""
    for rel, message in report.warnings:
        print(f"warning: {rel}: {message}", file=sys.stderr)
    for rel, message in report.errors:
        print(f"error: {rel}: {message}", file=sys.stderr)
    print(summary(report))
    if report.errors:
        print(f"{len(report.errors)} error(s)", file=sys.stderr)
    else:
        print("licences OK")


def main(
    repo: Path = cli_options.REPO_OPTION,
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output on stdout."),
) -> None:
    """Check every file's licence against the upstream terms its provenance records."""
    root = repo.resolve()
    report = check(root)

    if json_out:
        print(json.dumps(report_payload(root, report), indent=2))
    else:
        print_text_report(report)
    raise typer.Exit(1 if report.errors else 0)


def cli() -> None:
    typer.run(main)
