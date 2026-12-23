"""Web pages: the revision is the page's `Last-Modified`, as a UTC timestamp."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from llmctl.core import github as core_github
from llmctl.core.github import ApiError
from llmctl.core.tracking import Pin

from .base import Observation, Source, Status, compare_pins

__all__ = ["WebProvider", "probe"]

REVISION_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# `strptime` alone would accept unpadded fields, giving one instant two spellings.
_REVISION_SHAPE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

# Answers about this request rather than about the page. Any 5xx is one too.
_REFUSALS = frozenset(
    {httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN, httpx.codes.TOO_MANY_REQUESTS}
)


def probe(url: str, client: httpx.Client | None = None) -> httpx.Response:
    """HEAD (falling back to GET) an arbitrary URL."""
    if client is None:
        with httpx.Client() as own:
            return probe(url, own)
    headers = {"User-Agent": core_github.USER_AGENT}
    try:
        response = client.head(url, follow_redirects=True, timeout=30.0, headers=headers)
        if response.status_code in (405, 501):
            response = client.get(url, follow_redirects=True, timeout=30.0, headers=headers)
        return response
    except httpx.HTTPError as exc:
        raise ApiError(f"request failed: {exc}") from exc


class WebProvider:
    """Reads a web page's modification time."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def problems(self, source: Source) -> list[str]:
        """What is wrong with the declaration, found without any request."""
        found = []
        if source.track is not None:
            found.append("`track` applies only to GitHub sources")
        revision = source.accepted.revision
        if revision is not None and not _is_revision(revision):
            found.append(f"`revision` is `{revision}`, not a UTC time like `2026-01-02T03:04:05Z`")
        if source.accepted.attachment_versions:
            found.append("a web source has no `attachmentVersions`")
        return found

    def observe(self, source: Source, *, details: bool) -> Observation:  # noqa: ARG002
        """Where the page stands; a page keeps no history, so `details` adds nothing."""
        try:
            response = probe(source.url, self.client)
        except ApiError as exc:
            return Observation(status=Status.FETCH_FAILED, reason=str(exc))
        code = response.status_code
        if code >= httpx.codes.BAD_REQUEST:
            transient = code in _REFUSALS or code >= httpx.codes.INTERNAL_SERVER_ERROR
            status = Status.FETCH_FAILED if transient else Status.SOURCE_MISSING
            return Observation(status=status, reason=f"http_{code}")
        modified = response.headers.get("Last-Modified")
        if not modified:
            return Observation(status=Status.NOT_TRACKABLE, reason="no_last_modified_header")
        try:
            current = Pin(revision=_revision(modified))
        except ValueError:
            return Observation(status=Status.NOT_TRACKABLE, reason="unparsable_last_modified")
        status, reason = compare_pins(source.accepted, current)
        return Observation(status=status, reason=reason, current=current, change_url=source.url)


def _revision(last_modified: str) -> str:
    moment = parsedate_to_datetime(last_modified)
    # A date with no usable zone parses as naive; HTTP dates are GMT by definition.
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime(REVISION_FORMAT)


def _is_revision(text: str) -> bool:
    if not _REVISION_SHAPE.fullmatch(text):
        return False
    try:
        datetime.strptime(text, REVISION_FORMAT)
    except ValueError:
        return False
    return True
