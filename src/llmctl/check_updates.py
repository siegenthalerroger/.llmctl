"""Audit the upstreams this repo copies from, rather than depends on. Writes nothing.

Two modes over `metadata.provenance`: `adaptedFrom` (ordinary adaptations,
dated from the upstream's commits) and `--specs` for `authoritativeSpec` (binding
normative sources; mostly vendor docs, which have no history, so a dead link and
`Last-Modified` are all HTTP can answer). Both read every Markdown file that
declares provenance -- a skill's `references/` pages included -- because a file
declares its own upstream and `SKILL.md` never stands in for it. A binding source
is assessed for every changed normative requirement, so its rows recommend that
rather than a merge, whatever `took` says. Pinned APM dependencies are update.py's
half. The statuses and what to do about each are in the meta-update-repo skill.

A fetch failure is a row, never an exit code: a rate limit on one upstream must
not discard the other twenty-seven answers.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import typer

from .core import cli_options, workspace
from .core import github as core_github
from .core import provenance as core_provenance
from .core.git import git
from .core.github import ApiError

# The audit's own vocabulary. `Item` is one tracked upstream of one file, `Row`
# is that item plus a verdict -- both are the JSON this prints, so they stay
# dicts; `Query` and `Options` never leave the process, so they do not.
Item = dict[str, str]
Row = dict[str, Any]


class Query(NamedTuple):
    """A GitHub URL taken apart into what the API asks for."""

    owner: str
    repo: str
    ref: str
    path: str


class Options(NamedTuple):
    """What the caller asked for, as every audit function reads it."""

    change_details: bool
    max_change_commits: int
    allow_no_local_commit: bool


# A source with no revision history to diff against -- a book, a paper, a vendor
# doc page. A permanent property of the URL rather than a failure, so it is kept
# out of the failure count: filing these as failures parks unfixable rows in the
# audit, which is how an audit stops being read.
NOT_TRACKABLE = "not_trackable"


def is_github(url: str) -> bool:
    try:
        return urllib.parse.urlparse(url).hostname == "github.com"
    except ValueError:
        return False


# Path-segment counts in a GitHub web URL: `owner/repo`, and the four a
# `owner/repo/blob|tree/<ref>/<path>` URL needs before the path itself.
OWNER_REPO = 2
OWNER_REPO_REF_PATH = 4


def github_query(url: str) -> Query:
    """A repository, tree, or blob URL taken apart."""
    parts = urllib.parse.urlparse(url)
    segments = [s for s in parts.path.strip("/").split("/") if s]
    if len(segments) < OWNER_REPO:
        raise ApiError(f"Invalid GitHub URL path: '{url}'")
    owner, repo = segments[0], segments[1]
    if len(segments) == OWNER_REPO:
        # A bare repository URL names no branch. Leaving the ref empty lets the
        # API use the repository's own default; hardcoding `main` 404s on every
        # repo still using `master`, which reads like a broken URL.
        return Query(owner, repo, "", "")
    if len(segments) >= OWNER_REPO_REF_PATH and segments[2] in ("blob", "tree"):
        return Query(owner, repo, segments[3], "/".join(segments[4:]))
    raise ApiError(
        f"Unsupported GitHub URL structure: '{url}'. Use repository, tree, or blob URLs."
    )


def probe(url: str) -> httpx.Response:
    """HEAD (falling back to GET) an arbitrary URL, for the spec audit."""
    headers = {"User-Agent": core_github.USER_AGENT}
    try:
        response = httpx.head(url, follow_redirects=True, timeout=30.0, headers=headers)
        if response.status_code in (405, 501):
            response = httpx.get(url, follow_redirects=True, timeout=30.0, headers=headers)
        return response
    except httpx.HTTPError as exc:
        raise ApiError(f"request failed: {exc}") from exc


def last_commit(repo: Path | str, path: str) -> dict[str, str]:
    """The local file's last commit, or empty strings when it has none."""
    out = git(["log", "-n", "1", "--format=%H|%cI", "--", str(path)], repo, check=False)
    sha, _, date = out.partition("|")
    return {"sha": sha, "date": date}


def tracked_entries(root: Path, kind: str) -> list[dict]:
    """One record per upstream URL of `kind`, across every Markdown file that declares one.

    Primitives and reference pages alike: a reference is where a reproduced spec
    most often lands, and it declares that itself.
    """
    entries = []
    for path in core_provenance.iter_files(root):
        record = core_provenance.parse(path)
        relative = os.path.relpath(path, root).replace("\\", "/")
        for entry in record.entries:
            if entry.kind == kind:
                entries.append(
                    {
                        "file": relative,
                        "kind": entry.kind,
                        "source": entry.url,
                        "took": entry.took or "",
                        "license": entry.license or "",
                        "fidelity": entry.fidelity or "",
                    }
                )
    return entries


def row(
    item: Item,
    status: str,
    recommendation: str,
    reason: str,
    *,
    local: dict[str, str] | None = None,
    upstream: dict[str, str] | None = None,
    days: float | None = None,
    commits: list[dict] | None = None,
) -> Row:
    return dict(
        item,
        status=status,
        recommendation=recommendation,
        reason=reason,
        local=local or {"sha": "", "date": ""},
        upstream=upstream or {"sha": "", "date": ""},
        days_behind=days,
        commits=commits or [],
    )


def recommend_update(item: Item, *, bootstrap: bool = False) -> str:
    """What to do about a source that moved, which depends on what the source is.

    A binding source is assessed for every changed or newly introduced normative
    requirement relevant to the declared subject; `took` is not consulted, so it
    cannot narrow that. An adaptation is merged, and the reviewer may scope it.
    """
    if item["kind"] == core_provenance.BINDING:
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


def audit_adapted(item: Item, root: Path, client: core_github.GitHub, options: Options) -> Row:
    """Has the upstream file moved since the local one last did?"""
    if not is_github(item["source"]):
        return row(
            item,
            NOT_TRACKABLE,
            "none_source_has_no_revision_history",
            "source_host_is_not_revision_controlled",
        )

    local = last_commit(root, item["file"])
    bootstrap = not local["date"]
    if bootstrap and not options.allow_no_local_commit:
        return row(
            item,
            "missing_local_commit",
            "commit_local_file_first",
            "local_file_not_in_git_history",
            local=local,
        )

    try:
        query = github_query(item["source"])
        # Before any date comparison: a path that no longer exists still has a
        # newest commit -- the one that removed it -- and would report healthy.
        if not client.path_exists(query.owner, query.repo, query.path, query.ref):
            return row(
                item,
                "source_missing",
                "repoint_or_drop_provenance",
                "upstream_path_no_longer_exists",
                local=local,
            )
        head = client.latest_commit(query.owner, query.repo, query.path, query.ref)
        upstream = {"sha": head["commitSha"], "date": head["commitDate"]}
    except ApiError as exc:
        return row(item, "fetch_failed", "check_source_url", str(exc), local=local)

    if bootstrap:
        return row(
            item,
            "update_available",
            recommend_update(item, bootstrap=True),
            "local_file_not_in_git_history_bootstrap_allowed",
            local=local,
            upstream=upstream,
            commits=changes(client, query, options),
        )

    local_date = core_github.parse_date(local["date"])
    upstream_date = core_github.parse_date(upstream["date"])
    days = round((upstream_date - local_date).total_seconds() / 86400.0, 3)
    if local_date >= upstream_date:
        return row(
            item,
            "up_to_date",
            "none",
            "local_commit_date_is_not_older_than_upstream",
            local=local,
            upstream=upstream,
            days=days,
        )
    return row(
        item,
        "update_available",
        recommend_update(item),
        "upstream_commit_newer_than_local_commit",
        local=local,
        upstream=upstream,
        days=days,
        commits=changes(client, query, options, since=local_date),
    )


def audit_spec(item: Item, root: Path, client: core_github.GitHub, options: Options) -> Row:
    """Is the specification still there, and has it moved since we read it?"""
    if is_github(item["source"]):
        return audit_adapted(item, root, client, options)

    local = last_commit(root, item["file"])
    try:
        response = probe(item["source"])
    except ApiError as exc:
        return row(item, "fetch_failed", "check_source_url", str(exc), local=local)

    if response.status_code >= httpx.codes.BAD_REQUEST:
        return row(
            item,
            "source_missing",
            "repoint_or_drop_provenance",
            f"http_{response.status_code}",
            local=local,
        )

    modified = response.headers.get("Last-Modified")
    if not modified or not local["date"]:
        return row(
            item,
            NOT_TRACKABLE,
            "none_source_reports_no_date",
            "no_last_modified_header" if not modified else "local_file_not_in_git_history",
            local=local,
        )
    try:
        upstream_date = datetime.strptime(modified, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=UTC)
    except ValueError:
        return row(
            item,
            NOT_TRACKABLE,
            "none_source_reports_no_date",
            "unparsable_last_modified",
            local=local,
        )

    local_date = core_github.parse_date(local["date"])
    upstream = {"sha": "", "date": upstream_date.isoformat()}
    days = round((upstream_date - local_date).total_seconds() / 86400.0, 3)
    if local_date >= upstream_date:
        return row(
            item,
            "up_to_date",
            "none",
            "page_not_modified_since_local_commit",
            local=local,
            upstream=upstream,
            days=days,
        )
    return row(
        item,
        "update_available",
        recommend_update(item),
        "page_modified_since_local_commit",
        local=local,
        upstream=upstream,
        days=days,
    )


def changes(
    client: core_github.GitHub,
    query: Query,
    options: Options,
    since: datetime | None = None,
) -> list[dict]:
    """Upstream commit rows, when --change-details asked for them."""
    if not options.change_details:
        return []
    try:
        return client.commit_rows(
            query.owner,
            query.repo,
            path=query.path,
            ref=query.ref,
            max_commits=options.max_change_commits,
            since=since,
        )
    except ApiError as exc:
        return [{"error": str(exc)}]


def summarize(results: Sequence[Row]) -> dict[str, int]:
    def count(status: str) -> int:
        return sum(1 for r in results if r["status"] == status)

    return {
        "files": len({r["file"] for r in results}),
        "upstreams": len(results),
        "up_to_date": count("up_to_date"),
        "update_available": count("update_available"),
        "source_missing": count("source_missing"),
        "not_trackable": count(NOT_TRACKABLE),
        "failed": count("fetch_failed") + count("missing_local_commit"),
    }


def report(output: dict[str, Any]) -> None:
    s = output["summary"]
    print("Upstream audit complete ({})".format(output["mode"]))
    print(
        "Auth: {} | Files: {} | Upstreams: {} | Up-to-date: {} | Update-available: "
        "{} | Source-missing: {} | Not-trackable: {} | Failed: {}".format(
            output["auth"],
            s["files"],
            s["upstreams"],
            s["up_to_date"],
            s["update_available"],
            s["source_missing"],
            s["not_trackable"],
            s["failed"],
        )
    )
    if output["auth"] == "unauthenticated":
        print(
            "Tip: run 'gh auth login' (or set GITHUB_TOKEN/GH_TOKEN, or pass "
            "--github-token) to avoid GitHub API rate-limit 403 errors."
        )
    for result in output["results"]:
        commits = len(result["commits"])
        extra = f" | {commits} upstream commit(s) since local" if result["commits"] else ""
        print(
            "[{}] {} <- {} | {}{} | recommendation: {}".format(
                result["status"],
                result["file"],
                result["source"],
                result["reason"],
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


def audit_all(
    items: Sequence[Item],
    root: Path,
    client: core_github.GitHub,
    options: Options,
    *,
    specs: bool,
) -> list[Row]:
    """Audit every tracked upstream with the auditor for its mode."""
    auditor = audit_spec if specs else audit_adapted
    return [auditor(item, root, client, options) for item in items]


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
        5, "--max-change-commits", min=1, max=100, help="Cap that payload."
    ),
    allow_no_local_commit: bool = typer.Option(
        False,
        "--allow-no-local-commit",
        help="Treat an uncommitted local file as a bootstrap candidate rather than an error.",
    ),
    github_token: str = typer.Option(
        "", "--github-token", help="Overrides GITHUB_TOKEN / GH_TOKEN / `gh auth token`."
    ),
) -> None:
    """Audit adapted files and cited specifications for upstream drift."""
    root = repo.resolve()
    token = core_github.token(github_token)
    client = core_github.GitHub(token)

    kind = core_provenance.BINDING if specs else core_provenance.ADAPTED
    items = [
        i for i in tracked_entries(root, kind) if workspace.included(i["file"], include, exclude)
    ]
    if not items:
        sys.stderr.write(no_sources_message(kind, include, exclude))
        raise typer.Exit(1)

    options = Options(change_details, max_change_commits, allow_no_local_commit)
    results = audit_all(items, root, client, options, specs=specs)
    output = audit_output(kind, root, include, exclude, token, results)
    if json_out:
        print(json.dumps(output, indent=2))
    else:
        report(output)


def cli() -> None:
    typer.run(main)
