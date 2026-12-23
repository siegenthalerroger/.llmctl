"""Web pages: probed so a dead one is reported, but no revision of them is tracked.

A page's `Last-Modified` reflects when the site was deployed or cached, not when its
content changed, so comparing it would report a change within hours of every review.
"""

from __future__ import annotations

import httpx

from llmctl.core import github as core_github
from llmctl.core.github import ApiError
from llmctl.core.tracking import Pin

from .base import Observation, Source, Status

__all__ = ["WebProvider", "probe"]

# Answers about this request rather than about the page. Any 5xx is one too.
_REFUSALS = frozenset(
    {httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN, httpx.codes.TOO_MANY_REQUESTS}
)


def probe(url: str, client: httpx.Client) -> httpx.Response:
    """HEAD (falling back to GET) an arbitrary URL."""
    headers = {"User-Agent": core_github.USER_AGENT}
    try:
        response = client.head(url, follow_redirects=True, timeout=30.0, headers=headers)
        if response.status_code in (405, 501):
            response = client.get(url, follow_redirects=True, timeout=30.0, headers=headers)
        return response
    # httpx lets URL errors out as its own non-HTTPError, or as whatever the
    # standard library and `idna` raise.
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, OverflowError) as exc:
        raise ApiError(f"request failed: {exc}") from exc


class WebProvider:
    """Checks that a web page still answers."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def problems(self, source: Source) -> list[str]:
        """What is wrong with the declaration, found without any request."""
        found = []
        if not _has_readable_host(source.url):
            found.append(f"`{source.url}` is not a URL a page can be read from")
        if source.track is not None:
            found.append("`track` applies only to GitHub sources")
        if source.accepted != Pin():
            found.append(
                "a web source takes no pin (`revision`, `attachmentVersions`): "
                "a page reports no stable revision to compare it with"
            )
        return found

    def observe(self, source: Source, *, details: bool) -> Observation:  # noqa: ARG002
        """Whether the page answers; with no revision to read, `details` adds nothing."""
        try:
            response = probe(source.url, self.client)
        except ApiError as exc:
            return Observation(status=Status.FETCH_FAILED, reason=str(exc))
        code = response.status_code
        if code >= httpx.codes.BAD_REQUEST:
            transient = code in _REFUSALS or code >= httpx.codes.INTERNAL_SERVER_ERROR
            status = Status.FETCH_FAILED if transient else Status.SOURCE_MISSING
            return Observation(status=status, reason=f"http_{code}")
        return Observation(
            status=Status.NOT_TRACKABLE, reason="web_page_reports_no_stable_revision"
        )


def _has_readable_host(url: str) -> bool:
    try:
        return bool(httpx.URL(url).host)
    except (httpx.InvalidURL, ValueError):
        return False
