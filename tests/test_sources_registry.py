"""Type inference and the offline rules that apply to a provenance entry."""

from __future__ import annotations

import unittest

import httpx

from llmctl.core import github as core_github
from llmctl.core.provenance import Entry
from llmctl.core.tracking import Pin, Tracking
from llmctl.sources import registry
from llmctl.sources.base import Provider, Source, Status
from llmctl.sources.git import GitProvider
from llmctl.sources.web import WebProvider

GITHUB = "https://github.com/o/r/blob/main/a.md"
PAGE = "https://example.com/spec"
NOT_CONTENT = (
    "https://github.com/o/r/issues/1",
    "https://github.com/o/r/releases/tag/v1",
    "https://github.com/o/r/wiki/Page",
    "https://github.com/o/r/discussions/2",
    "https://github.com/o",
)
CONTENT = (
    "https://github.com/o/r",
    "https://github.com/o/r/tree/main/docs",
    GITHUB,
    f"https://github.com/o/r/blob/{'a' * 40}/a.md",
)


def refuse(_request: httpx.Request) -> httpx.Response:
    raise AssertionError("no request expected")


def providers():
    transport = httpx.MockTransport(refuse)
    github = core_github.GitHub("", transport=transport)
    return registry.create_providers(github, httpx.Client(transport=transport))


def entry(url: str, tracking: Tracking | None = None) -> Entry:
    return Entry(url, "object", "adaptedFrom", tracking=tracking)


def problems(declared: Entry) -> list[str]:
    return registry.entry_problems(declared.kind, registry.source_for(declared), providers())


def provider_of(declared: Entry) -> Provider | None:
    return providers().get(registry.source_for(declared).type)


class InferenceTest(unittest.TestCase):
    def test_the_host_picks_the_provider(self) -> None:
        for url, name, kind in ((GITHUB, "git", GitProvider), (PAGE, "web", WebProvider)):
            with self.subTest(url=url):
                self.assertEqual(registry.source_for(entry(url)).type, name)
                self.assertIsInstance(provider_of(entry(url)), kind)

    def test_the_source_carries_the_declared_track_and_pin(self) -> None:
        pin = Pin(revision="a" * 40)
        declared = entry(GITHUB, Tracking(track="releases", pin=pin))
        self.assertEqual(
            registry.source_for(declared),
            Source(url=GITHUB, type="git", track="releases", accepted=pin),
        )

    def test_a_spelled_out_type_is_the_same_source_as_an_inferred_one(self) -> None:
        inferred = registry.source_for(entry(GITHUB))
        declared = registry.source_for(entry(GITHUB, Tracking(type="git")))
        self.assertEqual((inferred.declared_type, declared.declared_type), (None, "git"))
        self.assertEqual(inferred, declared)
        self.assertEqual(hash(inferred), hash(declared))

    def test_a_declaration_overrides_the_web_fallback(self) -> None:
        declared = entry(PAGE, Tracking(type="unknown"))
        self.assertIsNone(provider_of(declared))
        self.assertEqual(problems(declared), [])
        seen = registry.observe(registry.source_for(declared), providers(), details=True)
        self.assertEqual(seen.status, Status.NOT_TRACKABLE)

    def test_a_github_url_cannot_be_declared_as_anything_but_git(self) -> None:
        for name in ("web", "unknown", "paged"):
            with self.subTest(name=name):
                declared = entry(GITHUB, Tracking(type=name))
                found = problems(declared)
                self.assertTrue(any("contradicts the URL" in problem for problem in found), found)
                self.assertEqual(registry.source_for(declared).type, "git")
        self.assertEqual(problems(entry(GITHUB, Tracking(type="git"))), [])


class UnreadableGitHubUrlTest(unittest.TestCase):
    def test_it_may_be_declared_unknown_and_is_never_requested(self) -> None:
        for url in NOT_CONTENT:
            with self.subTest(url=url):
                declared = entry(url, Tracking(type="unknown"))
                self.assertEqual(problems(declared), [])
                self.assertIsNone(provider_of(declared))
                source = registry.source_for(declared)
                self.assertEqual(source.type, "unknown")
                seen = registry.observe(source, providers(), details=True)
                self.assertEqual(seen.status, Status.NOT_TRACKABLE)

    def test_without_a_type_it_is_refused_with_the_way_to_keep_it_listed(self) -> None:
        for url in NOT_CONTENT:
            with self.subTest(url=url):
                self.assertEqual(registry.source_for(entry(url)).type, "git")
                (found,) = problems(entry(url))
                self.assertIn("`tracking: {type: unknown}` keeps it listed", found)

    def test_it_still_takes_no_pin_and_no_track(self) -> None:
        tracking = Tracking(type="unknown", track="releases", pin=Pin(revision="a" * 40))
        found = problems(entry(NOT_CONTENT[0], tracking))
        self.assertEqual(len(found), 2, found)

    def test_it_cannot_be_declared_as_a_web_page(self) -> None:
        declared = entry(NOT_CONTENT[0], Tracking(type="web"))
        found = problems(declared)
        self.assertTrue(any("contradicts the URL" in problem for problem in found), found)

    def test_a_repository_tree_or_blob_url_cannot_be_declared_unknown(self) -> None:
        for url in CONTENT:
            with self.subTest(url=url):
                declared = entry(url, Tracking(type="unknown"))
                (found,) = problems(declared)
                self.assertIn("contradicts the URL", found)
                self.assertEqual(registry.source_for(declared).type, "git")


class ProblemsTest(unittest.TestCase):
    def test_an_unregistered_type_names_the_allowed_ones(self) -> None:
        (found,) = problems(entry(PAGE, Tracking(type="paged")))
        self.assertIn(f"adaptedFrom -> {PAGE}: unknown type `paged`", found)
        for name in ("git", "web", "unknown"):
            self.assertIn(f"`{name}`", found)

    def test_an_unknown_source_takes_no_pin_and_no_track(self) -> None:
        cases = {
            "takes no pin": Tracking(type="unknown", pin=Pin(revision="1")),
            "takes no `track`": Tracking(type="unknown", track="releases"),
        }
        for message, tracking in cases.items():
            with self.subTest(message=message):
                (found,) = problems(entry(PAGE, tracking))
                self.assertIn(message, found)

    def test_the_providers_own_rules_apply(self) -> None:
        declared = entry(PAGE, Tracking(track="releases"))
        (found,) = problems(declared)
        self.assertIn("`track`", found)

    def test_git_declared_for_another_host_is_refused(self) -> None:
        declared = entry("https://gitlab.com/acme/tool", Tracking(type="git"))
        (found,) = problems(declared)
        self.assertIn("github.com URLs only", found)
        seen = registry.observe(registry.source_for(declared), providers(), details=True)
        self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_an_untracked_entry_has_no_problem(self) -> None:
        for url in (GITHUB, PAGE):
            self.assertEqual(problems(entry(url)), [])
