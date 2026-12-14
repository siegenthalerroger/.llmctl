"""The `links` gate: relative Markdown links, and the headings they name, resolve."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check_links as links

from .support import ROOT, write


class SlugsTest(unittest.TestCase):
    def test_headings_follow_github_slugs(self) -> None:
        text = (
            "# Plain heading\n"
            "## `code` and *emphasis* & [a link](x.md)\n"
            "### Why: the 4e/4m split?\n"
            "Setext\n======\n"
            "## Plain heading\n"
            "```\n# not a heading\n```\n"
            '<a id="explicit"></a>\n'
        )
        self.assertEqual(
            links.slugs(text),
            {
                "plain-heading",
                "code-and-emphasis--a-link",
                "why-the-4e4m-split",
                "setext",
                "plain-heading-1",
                "explicit",
            },
        )


class LinksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "docs/guide.md", "# Guide\n\n## Second part\n")
        write(self.root, "src/code.py", "")

    def errors(self, body: str, rel: str = "README.md") -> list[tuple[str, str]]:
        write(self.root, rel, body)
        return links.check(self.root).errors

    def test_links_that_resolve_pass(self) -> None:
        body = (
            "[a](docs/guide.md) [b](./docs/guide.md#second-part) [c](docs/) "
            "[d](src/code.py#L10) [e](https://example.com/x) [f](#top) "
            '[g](docs/guide.md?plain=1#guide) [h](docs/guide.md "title")\n'
            "![i](src/code.py)\n[ref]: docs/guide.md#guide\n# Top\n"
        )
        self.assertEqual(self.errors(body), [])

    def test_a_missing_file_fails(self) -> None:
        ((path, message),) = self.errors("[a](docs/missing.md)")
        self.assertEqual(path, "README.md")
        self.assertIn("does not exist", message)

    def test_links_resolve_from_the_file_they_are_in(self) -> None:
        write(self.root, "README.md")
        self.assertEqual(self.errors("[up](../README.md) [sib](guide.md)", "docs/other.md"), [])
        self.assertEqual(len(self.errors("[x](docs/guide.md)", "docs/other.md")), 1)

    def test_a_missing_heading_fails_in_another_file_and_in_this_one(self) -> None:
        ((_, other),) = self.errors("[a](docs/guide.md#third-part)")
        self.assertIn("docs/guide.md does not have", other)
        ((_, own),) = self.errors("# Real\n\n[a](#imaginary)")
        self.assertIn("this file does not have", own)

    def test_a_missing_reference_definition_target_fails(self) -> None:
        self.assertEqual(len(self.errors("[label]: nowhere.md")), 1)

    def test_links_in_code_are_not_links(self) -> None:
        body = "`[a](nowhere.md)`\n\n```md\n[b](nowhere.md)\n```\n"
        self.assertEqual(self.errors(body), [])

    def test_a_fragment_into_a_non_markdown_file_is_not_checked(self) -> None:
        self.assertEqual(self.errors("[a](src/code.py#no-such-anchor)"), [])

    def test_the_marketplace_readme_is_not_checked_here(self) -> None:
        self.assertEqual(self.errors("[a](CATALOG.md)", "README.marketplace.md"), [])

    def test_a_marketplace_snapshot_is_not_checked_here(self) -> None:
        self.assertEqual(self.errors("[a](README.md#x)", "tests/golden/m/NOTES.md"), [])

    def test_this_repository_has_no_broken_link(self) -> None:
        self.assertEqual(links.check(ROOT).errors, [])
