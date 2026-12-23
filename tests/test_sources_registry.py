"""Type inference and the offline rules that apply to a provenance entry."""

from __future__ import annotations

import unittest

import httpx

from llmctl.core import github as core_github
from llmctl.core.provenance import Entry
from llmctl.core.tracking import Pin, Tracking
from llmctl.sources import registry
from llmctl.sources.base import Source, Status
from llmctl.sources.git import GitProvider
from llmctl.sources.web import WebProvider

GITHUB = "https://github.com/o/r/blob/main/a.md"
PAGE = "https://example.com/spec"


def refuse(_request: httpx.Request) -> httpx.Response:
    raise AssertionError("no request expected")


def providers():
    transport = httpx.MockTransport(refuse)
    github = core_github.GitHub("", transport=transport)
    return registry.create_providers(github, httpx.Client(transport=transport))


def entry(url: str, tracking: Tracking | None = None) -> Entry:
    return Entry(url, "object", "adaptedFrom", tracking=tracking)


class InferenceTest(unittest.TestCase):
    def test_the_host_picks_the_provider(self) -> None:
        for url, name, kind in ((GITHUB, "git", GitProvider), (PAGE, "web", WebProvider)):
            with self.subTest(url=url):
                self.assertEqual(registry.source_for(entry(url)).type, name)
                self.assertIsInstance(registry.provider_for(entry(url), providers()), kind)

    def test_the_source_carries_the_declared_track_and_pin(self) -> None:
        pin = Pin(revision="a" * 40)
        declared = entry(GITHUB, Tracking(track="releases", pin=pin))
        self.assertEqual(
            registry.source_for(declared),
            Source(url=GITHUB, type="git", track="releases", accepted=pin),
        )

    def test_a_declaration_overrides_the_web_fallback(self) -> None:
        declared = entry(PAGE, Tracking(type="unknown"))
        self.assertIsNone(registry.provider_for(declared, providers()))
        self.assertEqual(registry.entry_problems(declared, providers()), [])
        seen = registry.observe(registry.source_for(declared), providers(), details=True)
        self.assertEqual(seen.status, Status.NOT_TRACKABLE)

    def test_a_github_url_cannot_be_declared_as_anything_but_git(self) -> None:
        for name in ("web", "unknown", "paged"):
            with self.subTest(name=name):
                declared = entry(GITHUB, Tracking(type=name))
                found = registry.entry_problems(declared, providers())
                self.assertTrue(any("contradicts the URL" in problem for problem in found), found)
                self.assertEqual(registry.source_for(declared).type, "git")
        self.assertEqual(
            registry.entry_problems(entry(GITHUB, Tracking(type="git")), providers()), []
        )


class ProblemsTest(unittest.TestCase):
    def test_an_unregistered_type_names_the_allowed_ones(self) -> None:
        (found,) = registry.entry_problems(entry(PAGE, Tracking(type="paged")), providers())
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
                (found,) = registry.entry_problems(entry(PAGE, tracking), providers())
                self.assertIn(message, found)

    def test_the_providers_own_rules_apply(self) -> None:
        declared = entry(PAGE, Tracking(track="releases"))
        (found,) = registry.entry_problems(declared, providers())
        self.assertIn("`track`", found)

    def test_git_declared_for_another_host_is_refused(self) -> None:
        declared = entry("https://gitlab.com/acme/tool", Tracking(type="git"))
        (found,) = registry.entry_problems(declared, providers())
        self.assertIn("github.com URLs only", found)
        seen = registry.observe(registry.source_for(declared), providers(), details=True)
        self.assertEqual(seen.status, Status.FETCH_FAILED)

    def test_an_untracked_entry_has_no_problem(self) -> None:
        for url in (GITHUB, PAGE):
            self.assertEqual(registry.entry_problems(entry(url), providers()), [])
