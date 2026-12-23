"""The GitHub provider: which commit counts as current, and what each answer means."""

from __future__ import annotations

import unittest

import httpx

from llmctl.core import github as core_github
from llmctl.core.tracking import Pin
from llmctl.sources.base import Source, Status
from llmctl.sources.git import GitProvider

URL = "https://github.com/o/r/blob/main/docs/guide.md"
OLD, MIDDLE, NEW = "1" * 40, "2" * 40, "3" * 40
COMPARE = "https://github.com/o/r/compare"


def commit(sha: str) -> dict:
    return {
        "sha": sha,
        "html_url": f"https://github.com/o/r/commit/{sha}",
        "commit": {
            "message": f"change {sha[0]}\n\nbody",
            "author": {"name": "A"},
            "committer": {"date": "2026-06-01T00:00:00Z"},
        },
    }


class Upstream:
    """The API of one repository: the path's history newest first, per ref."""

    def __init__(
        self,
        history: dict[str, list[str]] | None = None,
        *,
        exists: bool = True,
        release: str | None = None,
        status: int | None = None,
    ) -> None:
        self.history = history if history is not None else {"main": [NEW, MIDDLE, OLD]}
        self.exists = exists
        self.release = release
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status:
            return httpx.Response(self.status, json={"message": "no"})
        path = request.url.path
        if path.endswith("/releases/latest"):
            if self.release is None:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"tag_name": self.release})
        if "/contents/" in path:
            if self.exists:
                return httpx.Response(200, json={"type": "file"})
            return httpx.Response(404, json={"message": "Not Found"})
        shas = self.history[request.url.params.get("sha", "main")]
        limit = int(request.url.params["per_page"])
        return httpx.Response(200, json=[commit(sha) for sha in shas[:limit]])


def provider(upstream: object, **options: int) -> GitProvider:
    client = core_github.GitHub(
        "",
        "https://api.example.test",
        transport=httpx.MockTransport(upstream),  # ty: ignore[invalid-argument-type]
    )
    return GitProvider(client, **options)


def source(
    revision: str | None = None,
    *,
    url: str = URL,
    track: str | None = None,
    attachments: dict[str, int] | None = None,
) -> Source:
    pin = Pin(revision=revision, attachment_versions=attachments or {})
    return Source(url=url, type="git", track=track, accepted=pin)


class ObserveTest(unittest.TestCase):
    def test_the_accepted_commit_still_being_newest_is_up_to_date(self) -> None:
        upstream = Upstream()
        seen = provider(upstream).observe(source(NEW), details=True)
        self.assertEqual(seen.status, Status.UP_TO_DATE)
        self.assertEqual(seen.current, Pin(revision=NEW))
        self.assertEqual((seen.change_url, seen.changes), ("", ()))

    def test_history_is_read_for_the_declared_path_and_ref(self) -> None:
        upstream = Upstream()
        provider(upstream).observe(source(NEW), details=False)
        history = upstream.requests[-1]
        self.assertEqual(history.url.path, "/repos/o/r/commits")
        self.assertEqual(history.url.params["path"], "docs/guide.md")
        self.assertEqual(history.url.params["sha"], "main")

    def test_a_newer_commit_reports_an_update_with_a_compare_link(self) -> None:
        seen = provider(Upstream()).observe(source(OLD), details=False)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.current, Pin(revision=NEW))
        self.assertEqual(seen.change_url, f"{COMPARE}/{OLD}...{NEW}")
        self.assertEqual(seen.changes, ())

    def test_details_list_only_the_commits_newer_than_the_accepted_one(self) -> None:
        seen = provider(Upstream()).observe(source(OLD), details=True)
        self.assertEqual([c.revision for c in seen.changes], [NEW, MIDDLE])
        self.assertEqual(seen.changes[0].message, "change 3")

    def test_an_accepted_commit_beyond_the_cap_leaves_the_cap_of_newer_ones(self) -> None:
        seen = provider(Upstream(), max_changes=1).observe(source(OLD), details=True)
        self.assertEqual([c.revision for c in seen.changes], [NEW])

    def test_no_accepted_revision_is_unpinned_and_names_the_current_one(self) -> None:
        seen = provider(Upstream()).observe(source(), details=True)
        self.assertEqual(seen.status, Status.UNPINNED)
        self.assertEqual(seen.current, Pin(revision=NEW))
        self.assertEqual(seen.change_url, "")
        self.assertEqual(len(seen.changes), 3)

    def test_a_failure_listing_changes_keeps_the_verdict(self) -> None:
        upstream = Upstream()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.params.get("per_page") == "5":
                return httpx.Response(500, json={"message": "down"})
            return upstream(request)

        seen = provider(handler).observe(source(OLD), details=True)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.changes, ())
        self.assertIn("500", seen.changes_error)

    def test_a_removed_path_is_missing_and_its_history_is_not_read(self) -> None:
        upstream = Upstream(exists=False)
        seen = provider(upstream).observe(source(OLD), details=True)
        self.assertEqual(seen.status, Status.SOURCE_MISSING)
        self.assertEqual(len(upstream.requests), 1)

    def test_a_url_naming_a_commit_needs_no_pin_and_no_request(self) -> None:
        upstream = Upstream()
        url = f"https://github.com/o/r/blob/{OLD}/docs/guide.md"
        seen = provider(upstream).observe(source(url=url), details=True)
        self.assertEqual((seen.status, seen.reason), (Status.UP_TO_DATE, "url_names_a_commit"))
        self.assertEqual(seen.current, Pin(revision=OLD))
        self.assertEqual(upstream.requests, [])

    def test_tracking_releases_reads_the_path_at_the_latest_release_tag(self) -> None:
        upstream = Upstream({"main": [NEW, OLD], "v1": [MIDDLE, OLD]}, release="v1")
        seen = provider(upstream).observe(source(OLD, track="releases"), details=True)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.current, Pin(revision=MIDDLE))
        self.assertEqual([c.revision for c in seen.changes], [MIDDLE])
        refs = {
            r.url.params.get("sha") or r.url.params.get("ref")
            for r in upstream.requests
            if not r.url.path.endswith("/releases/latest")
        }
        self.assertEqual(refs, {"v1"})

    def test_tracking_releases_without_a_release_is_a_failed_fetch(self) -> None:
        seen = provider(Upstream()).observe(source(OLD, track="releases"), details=False)
        self.assertEqual((seen.status, seen.reason), (Status.FETCH_FAILED, "no_published_release"))

    def test_a_refusal_is_a_failed_fetch_and_not_a_missing_source(self) -> None:
        for status in (401, 403, 429, 500):
            for track in (None, "releases"):
                with self.subTest(status=status, track=track):
                    upstream = Upstream(status=status)
                    seen = provider(upstream).observe(source(OLD, track=track), details=True)
                    self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_a_network_error_is_a_failed_fetch(self) -> None:
        def unreachable(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        seen = provider(unreachable).observe(source(OLD), details=False)
        self.assertEqual(seen.status, Status.FETCH_FAILED)
        self.assertIn("refused", seen.reason)

    def test_an_unsupported_url_is_a_failed_fetch(self) -> None:
        seen = provider(Upstream()).observe(
            source(url="https://github.com/o/r/issues/1"), details=False
        )
        self.assertEqual(seen.status, Status.FETCH_FAILED)


class ProblemsTest(unittest.TestCase):
    def problems(self, declared: Source) -> list[str]:
        upstream = Upstream()
        found = provider(upstream).problems(declared)
        self.assertEqual(upstream.requests, [])
        return found

    def test_a_full_lowercase_sha_and_tracking_releases_are_accepted(self) -> None:
        self.assertEqual(self.problems(source(OLD, track="releases")), [])

    def test_each_rule_is_reported(self) -> None:
        cases = {
            "40 lowercase hex": source("abc123"),
            "lowercase hex digits": source("A" * 40),
            "only value is `releases`": source(track="tags"),
            "`attachmentVersions`": source(attachments={"1": 1}),
            "Unsupported GitHub URL": source(url="https://github.com/o/r/issues/1"),
            "Invalid GitHub URL": source(url="https://github.com/o"),
        }
        for message, declared in cases.items():
            with self.subTest(message=message):
                (found,) = self.problems(declared)
                self.assertIn(message, found)
