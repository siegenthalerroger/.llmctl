"""The web provider: no page revision is tracked, and what each status code means."""

from __future__ import annotations

import unittest

import httpx

from llmctl.core.tracking import Pin
from llmctl.sources.base import Observation, Source, Status
from llmctl.sources.web import WebProvider

URL = "https://example.com/spec"
MODIFIED = "Fri, 02 Jan 2026 03:04:05 GMT"
NOT_TRACKABLE = (Status.NOT_TRACKABLE, "web_page_reports_no_stable_revision")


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


def source() -> Source:
    return Source(url=URL, type="web")


class ObserveTest(unittest.TestCase):
    def observe(self, **answer: object) -> Observation:
        handler, _ = page(**answer)  # ty: ignore[invalid-argument-type]
        return provider(handler).observe(source(), details=True)

    def test_a_page_that_answers_is_not_trackable_whatever_headers_it_sends(self) -> None:
        for modified in (MODIFIED, None, "yesterday", "Fri, 31 Dec 9999 23:59:59 -0100"):
            with self.subTest(modified=modified):
                seen = self.observe(modified=modified)
                self.assertEqual((seen.status, seen.reason), NOT_TRACKABLE)
                self.assertIsNone(seen.current)
                self.assertEqual(seen.change_url, "")

    def test_a_refused_head_is_retried_as_get(self) -> None:
        for refusal in (405, 501):
            with self.subTest(refusal=refusal):
                handler, methods = page(head=refusal)
                seen = provider(handler).observe(source(), details=False)
                self.assertEqual((seen.status, seen.reason), NOT_TRACKABLE)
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

        seen = provider(unreachable).observe(source(), details=False)
        self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_an_unreadable_url_is_a_failed_fetch(self) -> None:
        for url in ("https://example.com:abc/x", "https://xn--/", "https:///x"):
            with self.subTest(url=url):
                handler, _ = page()
                declared = Source(url=url, type="web")
                seen = provider(handler).observe(declared, details=False)
                self.assertEqual(seen.status, Status.FETCH_FAILED)


class ProblemsTest(unittest.TestCase):
    def test_a_declaration_without_a_pin_is_accepted(self) -> None:
        self.assertEqual(provider(page()[0]).problems(source()), [])

    def test_an_unreadable_url_is_reported_without_a_request(self) -> None:
        handler, methods = page()
        for url in ("https://example.com:abc/x", "https://xn--/", "https:///x"):
            with self.subTest(url=url):
                (found,) = provider(handler).problems(Source(url=url, type="web"))
                self.assertIn("not a URL", found)
        self.assertEqual(methods, [])

    def test_each_rule_is_reported_without_a_request(self) -> None:
        handler, methods = page()
        cases = (
            (Pin(revision="2026-01-02T03:04:05Z"), None, "takes no pin"),
            (Pin(attachment_versions={"1": 1}), None, "takes no pin"),
            (Pin(), "releases", "`track`"),
        )
        for accepted, track, message in cases:
            with self.subTest(accepted=accepted, track=track):
                declared = Source(url=URL, type="web", accepted=accepted, track=track)
                (found,) = provider(handler).problems(declared)
                self.assertIn(message, found)
        self.assertEqual(methods, [])
