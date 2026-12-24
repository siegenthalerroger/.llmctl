"""GitHub sources: the revision is the newest commit touching the declared path."""

from __future__ import annotations

import re
import urllib.parse
from typing import NamedTuple

import httpx

from llmctl.core import github as core_github
from llmctl.core.github import ApiError
from llmctl.core.tracking import Pin

from .base import Change, Observation, Source, Status, compare_pins

__all__ = ["GitProvider", "Query", "github_query", "is_github", "names_repository_content"]

TRACK_RELEASES = "releases"
DEFAULT_MAX_CHANGES = 5

# Path-segment counts in a GitHub web URL: `owner/repo`, and the four a
# `owner/repo/blob|tree/<ref>/<path>` URL needs before the path itself.
OWNER_REPO = 2
OWNER_REPO_REF_PATH = 4

_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
_KEEP_LISTED = "`tracking: {type: unknown}` keeps it listed"
_NO_ANSWER = "source_does_not_answer"
# A refusal or a failed request says nothing about the source, so it must not read as dead.
_NOT_CHECKED = "source_not_checked"


class Query(NamedTuple):
    """A GitHub URL taken apart into what the API asks for."""

    owner: str
    repo: str
    ref: str
    path: str


def is_github(url: str) -> bool:
    """Whether the URL's host is GitHub's web host."""
    try:
        return urllib.parse.urlparse(url).hostname == "github.com"
    except ValueError:
        return False


def github_query(url: str) -> Query:
    """A repository, tree, or blob URL taken apart, percent-decoded."""
    if not is_github(url):
        raise ApiError(f"The git provider reads github.com URLs only, not '{url}'")
    path = urllib.parse.urlparse(url).path
    # Split before decoding, so an encoded slash stays inside its segment (a ref).
    segments = [urllib.parse.unquote(s) for s in path.strip("/").split("/") if s]
    if len(segments) < OWNER_REPO:
        raise ApiError(f"Invalid GitHub URL path: '{url}'. {_KEEP_LISTED}.")
    owner, repo = segments[0], segments[1]
    if len(segments) == OWNER_REPO:
        # A bare repository URL names no branch. Leaving the ref empty lets the
        # API use the repository's own default; hardcoding `main` 404s on every
        # repo still using `master`, which reads like a broken URL.
        return Query(owner, repo, "", "")
    if len(segments) >= OWNER_REPO_REF_PATH and segments[2] in ("blob", "tree"):
        return Query(owner, repo, segments[3], "/".join(segments[4:]))
    raise ApiError(
        f"Unsupported GitHub URL structure: '{url}'. Use repository, tree, or blob URLs; "
        f"for anything else, {_KEEP_LISTED}."
    )


def names_repository_content(url: str) -> bool:
    """Whether the URL is a github.com repository, tree or blob URL."""
    try:
        github_query(url)
    except ApiError:
        return False
    return True


class GitProvider:
    """Reads a GitHub source through the API."""

    def __init__(
        self, client: core_github.GitHub, *, max_changes: int = DEFAULT_MAX_CHANGES
    ) -> None:
        self.client = client
        self.max_changes = max_changes

    def problems(self, source: Source) -> list[str]:
        """What is wrong with the declaration, found without any request."""
        found = []
        named = None
        try:
            named = _named_commit(github_query(source.url))
        except ApiError as exc:
            found.append(str(exc))
        if named:
            found += _named_commit_problems(source, named)
        if source.track not in (None, TRACK_RELEASES):
            found.append(f"`track` is `{source.track}`; the only value is `{TRACK_RELEASES}`")
        revision = source.accepted.revision
        if revision is not None and not _COMMIT_SHA.fullmatch(revision):
            found.append(f"`revision` is `{revision}`, not 40 lowercase hex digits")
        if source.accepted.attachment_versions:
            found.append("a GitHub source has no `attachmentVersions`")
        return found

    def observe(self, source: Source, *, details: bool) -> Observation:
        """Where the declared path stands at the declared ref, or at the latest release."""
        try:
            return self._observe(source, details=details)
        except ApiError as exc:
            return Observation(status=Status.FETCH_FAILED, reason=str(exc))

    def _observe(self, source: Source, *, details: bool) -> Observation:
        query = github_query(source.url)
        if named := _named_commit(query):
            return Observation(
                status=Status.UP_TO_DATE,
                reason="url_names_a_commit",
                current=Pin(revision=named),
                warning=self._no_answer_warning(query._replace(ref=named)),
            )
        if source.track == TRACK_RELEASES:
            tag = (self.client.latest_release(query.owner, query.repo) or {}).get("tag_name")
            if not tag:
                return Observation(status=Status.FETCH_FAILED, reason="no_published_release")
            query = query._replace(ref=str(tag))
        # Before reading history: a path that no longer exists still has a newest
        # commit -- the one that removed it -- and would report healthy.
        if not self.client.path_exists(query.owner, query.repo, query.path, query.ref):
            return Observation(
                status=Status.SOURCE_MISSING, reason="upstream_path_no_longer_exists"
            )
        head = self.client.latest_commit(query.owner, query.repo, query.path, query.ref)
        current = Pin(revision=head["commitSha"])
        status, reason = compare_pins(source.accepted, current)
        changes: tuple[Change, ...] = ()
        changes_error = ""
        if details and status != Status.UP_TO_DATE:
            try:
                # At the commit just read: the ref may have moved since, and the row
                # must list what its `current` revision holds.
                at_current = query._replace(ref=head["commitSha"])
                changes = self._changes_since(at_current, source.accepted.revision)
            except ApiError as exc:
                changes_error = str(exc)
        return Observation(
            status=status,
            reason=reason,
            current=current,
            change_url=_compare_url(query, source.accepted, current),
            changes=changes,
            changes_error=changes_error,
        )

    def _no_answer_warning(self, query: Query) -> str:
        """What probing the commit its URL names found wrong, or "" when the source answers."""
        try:
            answers = self._commit_target_exists(query)
        except ApiError as exc:
            if exc.status != httpx.codes.NOT_FOUND:
                return f"{_NOT_CHECKED}: {exc}"
            answers = False
        return "" if answers else f"{_NO_ANSWER}: not_found"

    def _commit_target_exists(self, query: Query) -> bool:
        if query.path:
            return self.client.path_exists(query.owner, query.repo, query.path, query.ref)
        # `path_exists` takes the repository root for granted, so read the commit itself.
        self.client.latest_commit(query.owner, query.repo, ref=query.ref)
        return True

    def _changes_since(self, query: Query, accepted: str | None) -> tuple[Change, ...]:
        # The path's history is newest first, so everything ahead of the accepted
        # commit is newer than it. An accepted commit beyond the cap needs no further
        # page: all the listed ones are newer. The compare API cannot replace this,
        # because it has no path filter.
        rows = self.client.commit_rows(
            query.owner,
            query.repo,
            path=query.path,
            ref=query.ref,
            max_commits=self.max_changes,
        )
        newer = []
        for row in rows:
            if row["sha"] == accepted:
                break
            newer.append(
                Change(
                    revision=row["sha"],
                    date=row["date"],
                    author=row["author"],
                    message=row["message"],
                    url=row["url"],
                )
            )
        return tuple(newer)


def _named_commit(query: Query) -> str | None:
    """The full commit SHA the URL fixes the source at, if it names one."""
    ref = query.ref.lower()
    return ref if _COMMIT_SHA.fullmatch(ref) else None


def _named_commit_problems(source: Source, named: str) -> list[str]:
    found = []
    if source.track == TRACK_RELEASES:
        found.append("the URL names a commit, so there is no release to follow")
    revision = source.accepted.revision
    if revision is not None and revision != named:
        found.append(f"`revision` is `{revision}`, but the URL names the commit `{named}`")
    return found


def _compare_url(query: Query, accepted: Pin, current: Pin) -> str:
    if accepted.revision is None or accepted.revision == current.revision:
        return ""
    # Two dots compare the two snapshots. Three would start from their merge base, which
    # shows nothing when a rolled-back release moves the source to an ancestor.
    return (
        f"https://github.com/{query.owner}/{query.repo}/compare/"
        f"{accepted.revision}..{current.revision}"
    )
