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
        shas = self._history_at(request.url.params.get("sha", "main"))
        limit = int(request.url.params["per_page"])
        return httpx.Response(200, json=[commit(sha) for sha in shas[:limit]])

    def _history_at(self, ref: str) -> list[str]:
        """The history of a named ref, or from a commit in one of them onwards."""
        if ref in self.history:
            return self.history[ref]
        shas = next(shas for shas in self.history.values() if ref in shas)
        return shas[shas.index(ref) :]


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
        self.assertEqual(seen.change_url, f"{COMPARE}/{OLD}..{NEW}")
        self.assertEqual(seen.changes, ())

    def test_a_rolled_back_release_links_a_comparison_of_the_two_snapshots(self) -> None:
        upstream = Upstream({"v1": [OLD]}, release="v1")
        seen = provider(upstream).observe(source(NEW, track="releases"), details=False)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.change_url, f"{COMPARE}/{NEW}..{OLD}")

    def test_details_list_only_the_commits_newer_than_the_accepted_one(self) -> None:
        seen = provider(Upstream()).observe(source(OLD), details=True)
        self.assertEqual([c.revision for c in seen.changes], [NEW, MIDDLE])
        self.assertEqual(seen.changes[0].message, "change 3")

    def test_a_ref_that_moves_between_requests_lists_the_changes_of_the_current_revision(
        self,
    ) -> None:
        upstream = Upstream({"main": [MIDDLE, OLD]})

        def handler(request: httpx.Request) -> httpx.Response:
            response = upstream(request)
            if request.url.path.endswith("/commits"):
                upstream.history["main"] = [NEW, MIDDLE, OLD]
            return response

        seen = provider(handler, max_changes=1).observe(source(OLD), details=True)
        self.assertEqual(seen.current, Pin(revision=MIDDLE))
        self.assertEqual([c.revision for c in seen.changes], [MIDDLE])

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

    def test_a_url_naming_a_commit_needs_no_pin_and_reads_no_history(self) -> None:
        upstream = Upstream()
        url = f"https://github.com/o/r/blob/{OLD}/docs/guide.md"
        seen = provider(upstream).observe(source(url=url), details=True)
        self.assertEqual((seen.status, seen.reason), (Status.UP_TO_DATE, "url_names_a_commit"))
        self.assertEqual((seen.current, seen.warning), (Pin(revision=OLD), ""))
        (probed,) = upstream.requests
        self.assertEqual(probed.url.path, "/repos/o/r/contents/docs/guide.md")
        self.assertEqual(probed.url.params["ref"], OLD)

    def test_a_repository_at_a_commit_is_probed_by_reading_that_commit(self) -> None:
        upstream = Upstream()
        url = f"https://github.com/o/r/tree/{OLD}"
        seen = provider(upstream).observe(source(url=url), details=True)
        self.assertEqual((seen.status, seen.warning), (Status.UP_TO_DATE, ""))
        (probed,) = upstream.requests
        self.assertEqual(probed.url.path, "/repos/o/r/commits")
        self.assertEqual((probed.url.params["sha"], probed.url.params["per_page"]), (OLD, "1"))

    def test_a_path_that_is_not_at_the_named_commit_is_a_warning_not_a_verdict(self) -> None:
        url = f"https://github.com/o/r/blob/{OLD}/docs/guide.md"
        seen = provider(Upstream(exists=False)).observe(source(url=url), details=True)
        self.assertEqual((seen.status, seen.reason), (Status.UP_TO_DATE, "url_names_a_commit"))
        self.assertEqual(seen.warning, "source_does_not_answer: not_found")

    def test_a_failed_probe_of_a_named_commit_is_a_warning(self) -> None:
        def unreachable(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        handlers = {
            "404": Upstream(status=404),
            "401": Upstream(status=401),
            "403": Upstream(status=403),
            "refused": unreachable,
            "not JSON": lambda _request: httpx.Response(200, text="<html>"),
        }
        for url in (
            f"https://github.com/o/r/blob/{OLD}/docs/guide.md",
            f"https://github.com/o/r/tree/{OLD}",
        ):
            for detail, handler in handlers.items():
                # A 404 on the path probe is the "not found" answer, tested above.
                if detail == "404" and "/blob/" in url:
                    continue
                with self.subTest(url=url, detail=detail):
                    seen = provider(handler).observe(source(url=url), details=True)
                    self.assertEqual(seen.status, Status.UP_TO_DATE)
                    expected = (
                        "^source_does_not_answer: not_found$"
                        if detail == "404"
                        else f"^source_not_checked: .*{detail}"
                    )
                    self.assertRegex(seen.warning, expected)

    def test_tracking_releases_reads_the_path_at_the_latest_release_tag(self) -> None:
        upstream = Upstream({"main": [NEW, OLD], "v1": [MIDDLE, OLD]}, release="v1")
        seen = provider(upstream).observe(source(OLD, track="releases"), details=True)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.current, Pin(revision=MIDDLE))
        self.assertEqual([c.revision for c in seen.changes], [MIDDLE])
        refs = [
            r.url.params.get("sha") or r.url.params.get("ref")
            for r in upstream.requests
            if not r.url.path.endswith("/releases/latest")
        ]
        self.assertEqual(refs, ["v1", "v1", MIDDLE])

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

    def test_a_url_on_another_host_is_not_asked_of_github(self) -> None:
        upstream = Upstream()
        seen = provider(upstream).observe(source(url="https://gitlab.com/acme/tool"), details=False)
        self.assertEqual(seen.status, Status.FETCH_FAILED)
        self.assertIn("github.com URLs only", seen.reason)
        self.assertEqual(upstream.requests, [])

    def test_a_reply_that_is_not_json_is_a_failed_fetch(self) -> None:
        seen = provider(lambda _request: httpx.Response(200, text="<html>")).observe(
            source(OLD), details=True
        )
        self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_a_commit_without_a_committer_still_names_the_revision(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "/contents/" in request.url.path:
                return httpx.Response(200, json={"type": "file"})
            row = commit(NEW)
            row["commit"]["committer"] = None
            row["commit"]["author"] = None
            return httpx.Response(200, json=[row])

        seen = provider(handler).observe(source(OLD), details=True)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.current, Pin(revision=NEW))
        self.assertEqual([(c.date, c.author) for c in seen.changes], [("", "")])

    def test_a_release_without_a_tag_is_a_failed_fetch(self) -> None:
        seen = provider(lambda _request: httpx.Response(200, json={})).observe(
            source(OLD, track="releases"), details=False
        )
        self.assertEqual((seen.status, seen.reason), (Status.FETCH_FAILED, "no_published_release"))

    def test_an_encoded_path_is_asked_for_encoded_once(self) -> None:
        upstream = Upstream()
        url = "https://github.com/o/r/blob/main/docs/a%20b%23c.md"
        provider(upstream).observe(source(NEW, url=url), details=False)
        contents, history = upstream.requests
        self.assertEqual(contents.url.raw_path, b"/repos/o/r/contents/docs/a%20b%23c.md?ref=main")
        self.assertEqual(history.url.params["path"], "docs/a b#c.md")

    def test_an_encoded_ref_is_decoded(self) -> None:
        upstream = Upstream({"feature/x": [NEW]})
        url = "https://github.com/o/r/blob/feature%2Fx/docs/guide.md"
        seen = provider(upstream).observe(source(NEW, url=url), details=False)
        self.assertEqual(seen.status, Status.UP_TO_DATE)

    def test_a_url_naming_a_commit_ignores_track(self) -> None:
        upstream = Upstream(release="v1")
        url = f"https://github.com/o/r/blob/{OLD}/docs/guide.md"
        seen = provider(upstream).observe(source(url=url, track="releases"), details=True)
        self.assertEqual(seen.reason, "url_names_a_commit")
        (probed,) = upstream.requests
        self.assertIn("/contents/", probed.url.path)


class ProblemsTest(unittest.TestCase):
    def problems(self, declared: Source) -> list[str]:
        upstream = Upstream()
        found = provider(upstream).problems(declared)
        self.assertEqual(upstream.requests, [])
        return found

    def test_a_full_lowercase_sha_and_tracking_releases_are_accepted(self) -> None:
        self.assertEqual(self.problems(source(OLD, track="releases")), [])

    def test_a_url_naming_a_commit_may_be_pinned_to_that_commit_only(self) -> None:
        url = f"https://github.com/o/r/blob/{OLD}/docs/guide.md"
        self.assertEqual(self.problems(source(url=url)), [])
        self.assertEqual(self.problems(source(OLD, url=url)), [])
        (found,) = self.problems(source(NEW, url=url))
        self.assertIn("the URL names", found)

    def test_a_url_naming_a_commit_has_no_release_to_track(self) -> None:
        url = f"https://github.com/o/r/blob/{OLD}/docs/guide.md"
        (found,) = self.problems(source(url=url, track="releases"))
        self.assertIn("no release to follow", found)

    def test_a_url_on_another_host_is_a_problem(self) -> None:
        for url in ("https://gitlab.com/acme/tool", "https://[::1/o/r"):
            with self.subTest(url=url):
                (found,) = self.problems(source(url=url))
                self.assertIn("github.com URLs only", found)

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


class MalformedReplyTest(unittest.TestCase):
    """A reply that is not shaped as the API documents it is a failed fetch, not a crash."""

    def assert_fetch_failed(self, handler: object, **options: object) -> None:
        seen = provider(handler).observe(source(OLD, **options), details=True)
        self.assertEqual(seen.status, Status.FETCH_FAILED, seen.reason)

    def answering_commits(self, body: object) -> object:
        upstream = Upstream()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/commits"):
                return httpx.Response(200, json=body)
            return upstream(request)

        return handler

    def test_commits_that_are_not_objects(self) -> None:
        nested = {"sha": NEW, "commit": "text"}
        committer = {"sha": NEW, "commit": {"committer": "text"}}
        for body in ([None], ["x"], "text", [nested], [committer]):
            with self.subTest(body=body):
                self.assert_fetch_failed(self.answering_commits(body))

    def test_a_malformed_commit_in_the_change_list_keeps_the_verdict(self) -> None:
        upstream = Upstream()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.params.get("per_page") == "5":
                return httpx.Response(200, json=[{"sha": NEW, "commit": {"author": "A"}}])
            return upstream(request)

        seen = provider(handler).observe(source(OLD), details=True)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertIn("author", seen.changes_error)

    def test_a_latest_release_that_is_not_an_object(self) -> None:
        for body in ([], [{"tag_name": "v1"}], "v1"):
            with self.subTest(body=body):
                self.assert_fetch_failed(
                    lambda _request, body=body: httpx.Response(200, json=body), track="releases"
                )

    def test_an_error_reply_whose_errors_are_not_a_list(self) -> None:
        body = {"message": "no", "errors": 1}
        self.assert_fetch_failed(lambda _request: httpx.Response(422, json=body))

    def test_a_redirect_to_a_host_that_cannot_be_encoded(self) -> None:
        location = "https://xn--/elsewhere"
        self.assert_fetch_failed(
            lambda _request: httpx.Response(302, headers={"Location": location})
        )
