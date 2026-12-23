"""The web provider: `Last-Modified` as the revision, and what each status code means."""

from __future__ import annotations

import unittest

import httpx

from llmctl.core.tracking import Pin
from llmctl.sources.base import Source, Status
from llmctl.sources.web import WebProvider

URL = "https://example.com/spec"
MODIFIED = "Fri, 02 Jan 2026 03:04:05 GMT"
REVISION = "2026-01-02T03:04:05Z"


def page(status: int = 200, modified: str | None = MODIFIED, *, head: int | None = None):
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if head and request.method == "HEAD":
            return httpx.Response(head)
        headers = {"Last-Modified": modified} if modified else {}
        return httpx.Response(status, headers=headers)

    return handler, methods


def provider(handler: object) -> WebProvider:
    transport = httpx.MockTransport(handler)  # ty: ignore[invalid-argument-type]
    return WebProvider(httpx.Client(transport=transport))


def source(revision: str | None = None, **fields: str) -> Source:
    return Source(url=URL, type="web", accepted=Pin(revision=revision), **fields)


class ObserveTest(unittest.TestCase):
    def observe(self, revision: str | None = None, **answer: object):
        handler, _ = page(**answer)  # ty: ignore[invalid-argument-type]
        return provider(handler).observe(source(revision), details=True)

    def test_the_accepted_time_is_up_to_date(self) -> None:
        seen = self.observe(REVISION)
        self.assertEqual(seen.status, Status.UP_TO_DATE)
        self.assertEqual(seen.current, Pin(revision=REVISION))

    def test_another_time_is_an_update_linking_the_page(self) -> None:
        seen = self.observe("2025-01-01T00:00:00Z")
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.change_url, URL)

    def test_no_accepted_time_is_unpinned(self) -> None:
        seen = self.observe()
        self.assertEqual(seen.status, Status.UNPINNED)
        self.assertEqual(seen.current, Pin(revision=REVISION))

    def test_an_offset_is_normalised_to_utc(self) -> None:
        seen = self.observe(modified="Fri, 02 Jan 2026 04:04:05 +0100")
        self.assertEqual(seen.current, Pin(revision=REVISION))

    def test_a_page_reporting_no_usable_time_is_not_trackable(self) -> None:
        for modified, reason in (
            (None, "no_last_modified_header"),
            ("yesterday", "unparsable_last_modified"),
        ):
            with self.subTest(modified=modified):
                seen = self.observe(REVISION, modified=modified)
                self.assertEqual((seen.status, seen.reason), (Status.NOT_TRACKABLE, reason))
                self.assertIsNone(seen.current)

    def test_a_refused_head_is_retried_as_get(self) -> None:
        for refusal in (405, 501):
            with self.subTest(refusal=refusal):
                handler, methods = page(head=refusal)
                seen = provider(handler).observe(source(REVISION), details=False)
                self.assertEqual(seen.status, Status.UP_TO_DATE)
                self.assertEqual(methods, ["HEAD", "GET"])

    def test_a_refusal_or_server_error_is_a_failed_fetch_and_not_a_missing_source(self) -> None:
        for status in (401, 403, 429, 500, 503):
            with self.subTest(status=status):
                seen = self.observe(status=status)
                self.assertEqual(
                    (seen.status, seen.reason), (Status.FETCH_FAILED, f"http_{status}")
                )

    def test_a_page_that_is_gone_is_a_missing_source(self) -> None:
        for status in (404, 410):
            with self.subTest(status=status):
                seen = self.observe(status=status)
                self.assertEqual(
                    (seen.status, seen.reason), (Status.SOURCE_MISSING, f"http_{status}")
                )

    def test_a_network_error_is_a_failed_fetch(self) -> None:
        def unreachable(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        seen = provider(unreachable).observe(source(REVISION), details=False)
        self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_an_unreadable_url_is_a_failed_fetch(self) -> None:
        for url in ("https://example.com:abc/x", "https://xn--/", "https:///x"):
            with self.subTest(url=url):
                handler, _ = page()
                declared = Source(url=url, type="web")
                seen = provider(handler).observe(declared, details=False)
                self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_a_time_that_cannot_be_moved_to_utc_is_not_trackable(self) -> None:
        seen = self.observe(modified="Fri, 31 Dec 9999 23:59:59 -0100")
        self.assertEqual(seen.status, Status.NOT_TRACKABLE)


class ProblemsTest(unittest.TestCase):
    def test_the_canonical_time_is_accepted(self) -> None:
        self.assertEqual(provider(page()[0]).problems(source(REVISION)), [])

    def test_an_unreadable_url_is_reported_without_a_request(self) -> None:
        handler, methods = page()
        for url in ("https://example.com:abc/x", "https://xn--/", "https:///x"):
            with self.subTest(url=url):
                (found,) = provider(handler).problems(Source(url=url, type="web"))
                self.assertIn("not a URL", found)
        self.assertEqual(methods, [])

    def test_each_rule_is_reported_without_a_request(self) -> None:
        handler, methods = page()
        cases = {
            "not a UTC time": source("2026-01-02"),
            "not a UTC time ": source("2026-01-02T03:04:05+00:00"),
            "not a UTC time  ": source("2026-1-2T3:4:5Z"),
            "not a UTC time   ": source("2026-02-30T00:00:00Z"),
            "`track`": source(track="releases"),
            "`attachmentVersions`": Source(
                url=URL, type="web", accepted=Pin(attachment_versions={"1": 1})
            ),
        }
        for message, declared in cases.items():
            with self.subTest(revision=declared.accepted.revision, message=message):
                (found,) = provider(handler).problems(declared)
                self.assertIn(message.strip(), found)
        self.assertEqual(methods, [])
