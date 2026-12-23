"""The GitHub client: what a reply becomes, which errors keep their status, and token sources.

Every request goes through an `httpx.MockTransport`, so no test leaves the process.
"""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from collections.abc import Callable
from datetime import UTC, datetime
from unittest import mock

import httpx

from llmctl.core import github as core_github

BASE = "https://api.example.test"
Handler = Callable[[httpx.Request], httpx.Response]


def answering(status: int, *, json_body: object = None, text: str | None = None) -> Handler:
    def handler(_request: httpx.Request) -> httpx.Response:
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=json_body)

    return handler


def client(handler: Handler, auth: str = "") -> core_github.GitHub:
    return core_github.GitHub(auth, BASE, transport=httpx.MockTransport(handler))


class MalformedReplyTest(unittest.TestCase):
    def test_a_reply_that_is_not_json_raises_the_api_error(self) -> None:
        with self.assertRaises(core_github.ApiError) as raised:
            client(answering(200, text="<html>")).get("/x")
        self.assertEqual(raised.exception.status, 200)

    def test_a_commit_without_a_date_still_has_its_revision(self) -> None:
        for committer in (None, {}, {"date": "soon"}):
            with self.subTest(committer=committer):
                body = [{"sha": "a" * 40, "commit": {"committer": committer}}]
                head = client(answering(200, json_body=body)).latest_commit("o", "r")
                self.assertEqual(head, {"commitSha": "a" * 40, "commitDate": ""})

    def test_the_contents_path_is_percent_encoded(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={})

        client(handler).path_exists("o", "r", "a b/c?d%20.md")
        self.assertEqual(seen[0].url.raw_path, b"/repos/o/r/contents/a%20b/c%3Fd%2520.md")


class GetTest(unittest.TestCase):
    def test_a_successful_get_returns_the_json_payload(self) -> None:
        self.assertEqual(client(answering(200, json_body={"a": 1})).get("/x"), {"a": 1})

    def test_parameters_without_a_value_are_left_out_of_the_query(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=[])

        client(handler).get("/repos/o/r/commits", path="", sha="main", per_page=1)
        self.assertEqual(dict(seen[0].url.params), {"sha": "main", "per_page": "1"})

    def test_an_error_status_raises_carrying_that_status_and_the_api_message(self) -> None:
        for status in (403, 404, 500):
            with self.subTest(status=status), self.assertRaises(core_github.ApiError) as raised:
                client(answering(status, json_body={"message": "Not Found"})).get("/repos/o/r")
            self.assertEqual(raised.exception.status, status)
            self.assertIn("Not Found", str(raised.exception))
            self.assertIn("/repos/o/r", str(raised.exception))

    def test_an_unauthenticated_forbidden_reply_suggests_logging_in(self) -> None:
        with self.assertRaises(core_github.ApiError) as raised:
            client(answering(403, json_body={"message": "limit"})).get("/x")
        self.assertIn("gh auth login", str(raised.exception))

    def test_an_authenticated_forbidden_reply_says_to_check_the_token(self) -> None:
        with self.assertRaises(core_github.ApiError) as raised:
            client(answering(403, json_body={"message": "denied"}), auth="t").get("/x")
        self.assertIn("Verify the token", str(raised.exception))

    def test_a_missing_resource_is_none_when_the_caller_asked_for_that(self) -> None:
        self.assertIsNone(
            client(answering(404, json_body={"message": "gone"})).get("/x", ok_404=True)
        )

    def test_a_non_json_error_body_falls_back_to_its_trimmed_text(self) -> None:
        with self.assertRaises(core_github.ApiError) as raised:
            client(answering(500, text="  upstream exploded \n")).get("/x")
        self.assertTrue(str(raised.exception).endswith("upstream exploded"))

    def test_a_long_non_json_error_body_is_cut_to_two_hundred_characters(self) -> None:
        with self.assertRaises(core_github.ApiError) as raised:
            client(answering(500, text="x" * 500)).get("/x")
        self.assertIn("x" * 200, str(raised.exception))
        self.assertNotIn("x" * 201, str(raised.exception))

    def test_a_transport_failure_becomes_an_api_error_without_a_status(self) -> None:
        def refused(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        with self.assertRaises(core_github.ApiError) as raised:
            client(refused).get("/x")
        self.assertIsNone(raised.exception.status)
        self.assertIn("request failed", str(raised.exception))


class PostTest(unittest.TestCase):
    def test_a_post_sends_the_payload_as_json_and_returns_the_reply(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(201, json={"id": 7})

        self.assertEqual(client(handler).post("/x", {"tag_name": "t"}), {"id": 7})
        self.assertEqual(seen[0].method, "POST")
        self.assertEqual(json.loads(seen[0].content), {"tag_name": "t"})

    def test_a_rejected_post_names_the_offending_field_from_the_errors_array(self) -> None:
        body = {
            "message": "Validation Failed",
            "errors": [{"resource": "Release", "field": "tag_name", "code": "already_exists"}],
        }
        with self.assertRaises(core_github.ApiError) as raised:
            client(answering(422, json_body=body)).post("/x", {})
        self.assertIn("Validation Failed; tag_name: already_exists", str(raised.exception))
        self.assertEqual(raised.exception.status, 422)


class PathExistsTest(unittest.TestCase):
    def test_an_empty_path_exists_without_asking_github(self) -> None:
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(500)

        self.assertTrue(client(handler).path_exists("o", "r", ""))
        self.assertEqual(calls, [])

    def test_a_path_that_is_there_exists_and_one_that_is_not_does_not(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/contents/here.md"):
                return httpx.Response(200, json={"type": "file"})
            return httpx.Response(404, json={"message": "Not Found"})

        upstream = client(handler)
        self.assertTrue(upstream.path_exists("o", "r", "here.md"))
        self.assertFalse(upstream.path_exists("o", "r", "gone.md"))

    def test_a_failure_other_than_not_found_is_not_read_as_absence(self) -> None:
        with self.assertRaises(core_github.ApiError):
            client(answering(500, json_body={"message": "down"})).path_exists("o", "r", "x.md")


class LatestReleaseTest(unittest.TestCase):
    def test_the_latest_release_is_read_from_its_own_endpoint(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"tag_name": "v2"})

        self.assertEqual(client(handler).latest_release("o", "r"), {"tag_name": "v2"})
        self.assertEqual(seen[0].url.path, "/repos/o/r/releases/latest")

    def test_a_repository_without_a_release_has_no_latest_one(self) -> None:
        upstream = client(answering(404, json_body={"message": "Not Found"}))
        self.assertIsNone(upstream.latest_release("o", "r"))

    def test_a_refusal_is_not_read_as_having_no_release(self) -> None:
        with self.assertRaises(core_github.ApiError):
            client(answering(403, json_body={"message": "no"})).latest_release("o", "r")


class RepoLicenseTest(unittest.TestCase):
    def test_the_detected_spdx_identifier_is_returned(self) -> None:
        upstream = client(answering(200, json_body={"license": {"spdx_id": "MIT"}}))
        self.assertEqual(upstream.repo_license("o", "r"), "MIT")

    def test_a_repository_with_no_detected_licence_reads_as_none(self) -> None:
        upstream = client(answering(200, json_body={"license": None}))
        self.assertEqual(upstream.repo_license("o", "r"), "NONE")


class TokenTest(unittest.TestCase):
    def test_the_first_non_blank_source_wins(self) -> None:
        gh_ok = subprocess.CompletedProcess(["gh"], 0, "from-gh\n", "")
        cases = (
            ("explicit", {"GITHUB_TOKEN": "env", "GH_TOKEN": "other"}, "explicit"),
            ("  padded  ", {}, "padded"),
            ("", {"GITHUB_TOKEN": "env", "GH_TOKEN": "other"}, "env"),
            ("", {"GITHUB_TOKEN": "  ", "GH_TOKEN": "other"}, "other"),
            ("", {}, "from-gh"),
        )
        for explicit, env, expected in cases:
            with (
                self.subTest(explicit=explicit, env=sorted(env)),
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(core_github.proc, "run_text", return_value=gh_ok),
            ):
                self.assertEqual(core_github.token(explicit), expected)

    def test_gh_refusing_to_answer_leaves_no_token(self) -> None:
        failed = subprocess.CompletedProcess(["gh"], 1, "", "not logged in")
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(core_github.proc, "run_text", return_value=failed),
        ):
            self.assertEqual(core_github.token(), "")

    def test_gh_missing_from_the_machine_leaves_no_token(self) -> None:
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(core_github.proc, "run_text", side_effect=OSError("no gh")),
        ):
            self.assertEqual(core_github.token(), "")


class ParseDateTest(unittest.TestCase):
    def test_the_trailing_z_is_read_as_utc(self) -> None:
        self.assertEqual(
            core_github.parse_date("2026-06-01T10:00:00Z"), datetime(2026, 6, 1, 10, tzinfo=UTC)
        )

    def test_a_timestamp_without_a_zone_is_read_as_utc(self) -> None:
        self.assertEqual(
            core_github.parse_date("2026-06-01T10:00:00"), datetime(2026, 6, 1, 10, tzinfo=UTC)
        )

    def test_an_empty_value_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "empty date"):
            core_github.parse_date("")
