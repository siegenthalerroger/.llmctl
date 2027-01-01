"""Audit the upstreams this repo copies from, rather than depends on. Writes nothing.

Two modes over `metadata.provenance`: `adaptedFrom` (ordinary adaptations) and
`--specs` for `authoritativeSpec` (binding normative sources). Both ask the same
providers whether the revision recorded under `tracking` is still the source's
current one, and read every Markdown file that declares provenance -- a skill's
`references/` pages included -- because a file declares its own upstream and
`SKILL.md` never stands in for it. A binding source is assessed for every changed
normative requirement, so its rows recommend that rather than a merge, whatever
`took` says. Pinned APM dependencies are update.py's half. The statuses and what
to do about each are in the meta-update-repo skill.

A fetch failure is a row, never an exit code: a rate limit on one upstream must
not discard the other twenty-seven answers.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import typer

from .core import cli_options, workspace
from .core import github as core_github
from .core import provenance as core_provenance
from .core.tracking import Pin
from .sources.base import Change, Observation, Provider, Source, Status
from .sources.git import DEFAULT_MAX_CHANGES
from .sources.registry import UNKNOWN, create_providers, entry_problems, observe, source_for

# The JSON this prints, so it stays a dict.
Row = dict[str, Any]

_RECOMMENDATIONS = {
    Status.UP_TO_DATE: "none",
    Status.SOURCE_MISSING: "repoint_or_drop_provenance",
    Status.FETCH_FAILED: "check_source_url",
}


class Declaration(NamedTuple):
    """One upstream as one file declares it."""

    file: str
    entry: core_provenance.Entry


def source_declarations(root: Path, kind: str) -> list[Declaration]:
    """One declaration per upstream URL of `kind`, across every Markdown file that declares one.

    Primitives and reference pages alike: a reference is where a reproduced spec
    most often lands, and it declares that itself.
    """
    declarations = []
    for path in core_provenance.iter_files(root):
        relative = os.path.relpath(path, root).replace("\\", "/")
        declarations += [
            Declaration(relative, entry)
            for entry in core_provenance.parse(path).entries
            if entry.kind == kind
        ]
    return declarations


def recommend_update(kind: str, *, bootstrap: bool = False) -> str:
    """What to do about a source that moved, which depends on what the source is.

    A binding source is assessed for every changed or newly introduced normative
    requirement relevant to the declared subject; `took` is not consulted, so it
    cannot narrow that. An adaptation is merged, and the reviewer may scope it.
    """
    if kind == core_provenance.BINDING:
        return (
            "bootstrap_assess_all_normative_content"
            if bootstrap
            else "assess_all_normative_content"
        )
    return (
        "bootstrap_review_and_merge_from_upstream"
        if bootstrap
        else "review_and_merge_from_upstream"
    )


def recommend(kind: str, source_type: str, status: Status) -> str:
    """What the reader of a row should do next."""
    if status in (Status.UPDATE_AVAILABLE, Status.UNPINNED):
        return recommend_update(kind, bootstrap=status == Status.UNPINNED)
    if status == Status.NOT_TRACKABLE:
        return (
            "none_source_has_no_revision_history"
            if source_type == UNKNOWN
            else "none_source_reports_no_revision"
        )
    return _RECOMMENDATIONS[status]


def _pin_payload(pin: Pin | None) -> dict[str, Any] | None:
    if pin is None or pin == Pin():
        return None
    return {"revision": pin.revision, "attachmentVersions": dict(pin.attachment_versions)}


def _change_payload(change: Change) -> dict[str, str]:
    return {
        "sha": change.revision,
        "shortSha": change.revision[:10],
        "date": change.date,
        "author": change.author,
        "message": change.message,
        "url": change.url,
    }


def row(
    declaration: Declaration,
    source: Source,
    observation: Observation,
    recommendation: str,
) -> Row:
    entry = declaration.entry
    commits = [_change_payload(change) for change in observation.changes]
    if observation.changes_error:
        commits.append({"error": observation.changes_error})
    return {
        "file": declaration.file,
        "kind": entry.kind,
        "source": source.url,
        "took": entry.took or "",
        "license": entry.license or "",
        "fidelity": entry.fidelity or "",
        "type": source.type,
        "status": observation.status.value,
        "recommendation": recommendation,
        "reason": observation.reason,
        "accepted": _pin_payload(source.accepted),
        "current": _pin_payload(observation.current),
        "change_url": observation.change_url,
        "commits": commits,
        "warning": observation.warning,
    }


def audit_all(
    declarations: Sequence[Declaration],
    providers: Mapping[str, Provider],
    *,
    details: bool,
) -> list[Row]:
    """One row per declaration, observing each distinct source once.

    A declaration that breaks its provider's rules is not observed: a verdict
    against a pin or type it cannot mean would be a guess.
    """
    observations: dict[Source, Observation] = {}
    results = []
    for declaration in declarations:
        source = source_for(declaration.entry)
        problems = entry_problems(declaration.entry.kind, source, providers)
        if problems:
            invalid = Observation(
                status=Status.NOT_TRACKABLE,
                reason="invalid_declaration: " + "; ".join(problems),
            )
            results.append(row(declaration, source, invalid, "fix_provenance_declaration"))
            continue
        if source not in observations:
            observations[source] = observe(source, providers, details=details)
        observation = observations[source]
        recommendation = recommend(declaration.entry.kind, source.type, observation.status)
        results.append(row(declaration, source, observation, recommendation))
    return results


def summarize(results: Sequence[Row]) -> dict[str, int]:
    def count(status: Status) -> int:
        return sum(1 for r in results if r["status"] == status)

    return {
        "files": len({r["file"] for r in results}),
        "upstreams": len(results),
        "up_to_date": count(Status.UP_TO_DATE),
        "update_available": count(Status.UPDATE_AVAILABLE),
        "unpinned": count(Status.UNPINNED),
        "source_missing": count(Status.SOURCE_MISSING),
        "not_trackable": count(Status.NOT_TRACKABLE),
        "failed": count(Status.FETCH_FAILED),
        "warnings": sum(1 for r in results if r["warning"]),
    }


def report(output: dict[str, Any]) -> None:
    s = output["summary"]
    print("Upstream audit complete ({})".format(output["mode"]))
    print(
        "Auth: {} | Files: {} | Upstreams: {} | Up-to-date: {} | Update-available: "
        "{} | Unpinned: {} | Source-missing: {} | Not-trackable: {} | Failed: {} | "
        "Warnings: {}".format(
            output["auth"],
            s["files"],
            s["upstreams"],
            s["up_to_date"],
            s["update_available"],
            s["unpinned"],
            s["source_missing"],
            s["not_trackable"],
            s["failed"],
            s["warnings"],
        )
    )
    if output["auth"] == "unauthenticated":
        print(
            "Tip: run 'gh auth login' (or set GITHUB_TOKEN/GH_TOKEN, or pass "
            "--github-token) to avoid GitHub API rate-limit 403 errors."
        )
    for result in output["results"]:
        commits = len(result["commits"])
        extra = f" | {commits} upstream commit(s) listed" if commits else ""
        warning = f" | WARNING: {result['warning']}" if result["warning"] else ""
        print(
            "[{}] {} <- {} | {}{}{} | recommendation: {}".format(
                result["status"],
                result["file"],
                result["source"],
                result["reason"],
                warning,
                extra,
                result["recommendation"],
            )
        )


def no_sources_message(kind: str, include: str, exclude: Sequence[str]) -> str:
    """Why nothing matched, naming the --include and --exclude that narrowed it."""
    scope = "".join(
        [f" for --include '{include}'" if include else ""]
        + [f" after --exclude '{drop}'" for drop in exclude]
    )
    return f"no {kind} sources found{scope}.\n"


def audit_output(
    kind: str,
    root: Path,
    include: str,
    exclude: Sequence[str],
    token: str,
    results: list[Row],
) -> dict[str, Any]:
    """The whole audit as one document: what was asked, who asked, and every row."""
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "repo": str(root),
        "mode": kind,
        "include": include,
        "exclude": list(exclude),
        "auth": "token" if token else "unauthenticated",
        "summary": summarize(results),
        "results": results,
    }


@contextmanager
def network_providers(
    token: str, *, max_changes: int
) -> Generator[Mapping[str, Provider], None, None]:
    """The registered providers over real HTTP clients."""
    with httpx.Client() as http:
        yield create_providers(core_github.GitHub(token), http, max_changes=max_changes)


def main(
    repo: Path = cli_options.REPO_OPTION,
    specs: bool = typer.Option(
        False, "--specs", help="Audit authoritativeSpec sources instead of adaptedFrom."
    ),
    include: str = cli_options.INCLUDE_OPTION,
    exclude: list[str] = cli_options.EXCLUDE_OPTION,
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
    change_details: bool = typer.Option(
        False, "--change-details", help="Also collect the upstream commits behind a change."
    ),
    max_change_commits: int = typer.Option(
        DEFAULT_MAX_CHANGES, "--max-change-commits", min=1, max=100, help="Cap that payload."
    ),
    github_token: str = typer.Option(
        "", "--github-token", help="Overrides GITHUB_TOKEN / GH_TOKEN / `gh auth token`."
    ),
) -> None:
    """Audit adapted files and cited specifications for upstream drift."""
    root = repo.resolve()
    token = core_github.token(github_token)

    kind = core_provenance.BINDING if specs else core_provenance.ADAPTED
    declarations = [
        d for d in source_declarations(root, kind) if workspace.included(d.file, include, exclude)
    ]
    if not declarations:
        sys.stderr.write(no_sources_message(kind, include, exclude))
        raise typer.Exit(1)

    with network_providers(token, max_changes=max_change_commits) as providers:
        results = audit_all(declarations, providers, details=change_details)
    output = audit_output(kind, root, include, exclude, token, results)
    if json_out:
        print(json.dumps(output, indent=2))
    else:
        report(output)


def cli() -> None:
    typer.run(main)
