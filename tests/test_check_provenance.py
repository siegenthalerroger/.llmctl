"""The `provenance` gate: each provider rule over the declarations of a tree."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check, check_provenance
from llmctl.core import provenance as core_provenance

from .support import ROOT, SKILLS, block, frontmatter, write

GITHUB = "https://github.com/OWNER/REPO/blob/main/docs/guide.md"
PAGE = "https://example.com/docs"
SKILL = f"{SKILLS}/SKILL.md"
GOLDEN = Path(__file__).parent / "golden" / "provenance"


def tracked(url: str, **tracking: str) -> str:
    fields = "".join(f'\n          {name}: "{value}"' for name, value in tracking.items())
    return f'    adaptedFrom:\n      - url: "{url}"\n        tracking:{fields}'


class CheckProvenanceTest(unittest.TestCase):
    def errors(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), SKILL, text)
            report = check_provenance.check(Path(tmp))
        self.assertEqual({rel for rel, _ in report.errors} - {SKILL}, set())
        return [message for _, message in report.errors]

    def assert_rejected(self, body: str, url: str, saying: str) -> None:
        (message,) = self.errors(frontmatter(body))
        self.assertTrue(message.startswith(f"adaptedFrom -> {url}: "), message)
        self.assertIn(saying, message)

    def test_each_rule_names_the_source_it_rejects(self) -> None:
        cases = (
            (PAGE, {"type": "paged"}, "unknown type `paged`"),
            (GITHUB, {"type": "web"}, "contradicts the URL"),
            (PAGE, {"track": "releases"}, "`track` applies only to GitHub sources"),
            (GITHUB, {"track": "tags"}, "the only value is `releases`"),
            (GITHUB, {"revision": "abc"}, "not 40 lowercase hex digits"),
            (PAGE, {"revision": "2026-01-02T03:04:05Z"}, "takes no pin"),
            (PAGE, {"type": "unknown", "revision": "1"}, "takes no pin"),
        )
        for url, tracking, saying in cases:
            with self.subTest(saying=saying):
                self.assert_rejected(tracked(url, **tracking), url, saying)

    def test_a_github_url_that_is_no_repository_content_may_be_listed_as_unknown(self) -> None:
        issue = "https://github.com/OWNER/REPO/issues/1"
        self.assertEqual(self.errors(frontmatter(tracked(issue, type="unknown"))), [])
        self.assert_rejected(block(core_provenance.ADAPTED, issue), issue, "keeps it listed")

    def test_a_url_repeated_under_one_key_is_rejected(self) -> None:
        body = block(core_provenance.ADAPTED, PAGE, PAGE)
        self.assert_rejected(body, PAGE, "declared 2 times")

    def test_a_url_under_both_keys_is_left_to_the_licences_gate(self) -> None:
        body = f"{block(core_provenance.ADAPTED, PAGE)}\n{block(core_provenance.BINDING, PAGE)}"
        self.assertEqual(self.errors(frontmatter(body)), [])

    def test_the_entries_that_parse_in_a_malformed_file_are_still_checked(self) -> None:
        body = block(core_provenance.ADAPTED, {"url": GITHUB, "nonsense": "x"}, "not a url")
        self.assertEqual(self.errors(frontmatter(body)), [])
        self.assert_rejected(
            f'{tracked(GITHUB, revision="abc")}\n      - "not a url"', GITHUB, "hex digits"
        )

    def test_a_tree_of_valid_declarations_passes(self) -> None:
        body = block(core_provenance.ADAPTED, GITHUB, PAGE)
        self.assertEqual(self.errors(frontmatter(body)), [])

    def test_an_unregistered_type_parses_but_fails_the_gate(self) -> None:
        text = (GOLDEN / "pin-c.md").read_text(encoding="utf-8")
        self.assertEqual(core_provenance.parse_text(text, SKILL).malformed, ())
        (message,) = self.errors(text)
        self.assertIn("unknown type `paged`", message)

    def test_this_repository_passes(self) -> None:
        self.assertEqual(check_provenance.check(ROOT).errors, [])

    def test_the_gate_runs_offline(self) -> None:
        (gate,) = [g for g in check.GATES if g.key == "provenance"]
        self.assertEqual(gate.needs, ())


if __name__ == "__main__":
    unittest.main()
