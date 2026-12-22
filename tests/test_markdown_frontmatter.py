"""The one frontmatter rule: what counts as a block, where the body starts, what the keys are."""

from __future__ import annotations

import unittest

from llmctl.core.errors import LayoutError
from llmctl.core.markdown_frontmatter import frontmatter_block, keys_or_empty


class BodyTest(unittest.TestCase):
    def test_the_body_starts_after_the_closing_fence(self) -> None:
        self.assertEqual(frontmatter_block("---\nname: a\n---\nBody\n").body, "Body\n")

    def test_a_file_without_a_block_is_all_body(self) -> None:
        self.assertEqual(frontmatter_block("# Title\n").body, "# Title\n")

    def test_a_closing_fence_that_ends_the_file_leaves_an_empty_body(self) -> None:
        frontmatter = frontmatter_block("---\nname: a\n---")
        self.assertEqual((frontmatter.block, frontmatter.body), ("name: a", ""))

    def test_a_fence_the_rule_refuses_leaves_the_text_unsplit(self) -> None:
        text = "---\nname: a\n"
        frontmatter = frontmatter_block(text)
        self.assertEqual((frontmatter.block, frontmatter.body), (None, text))
        self.assertTrue(frontmatter.problems)


class MappingTest(unittest.TestCase):
    def test_whitespace_after_a_fence_is_refused_and_named(self) -> None:
        cases = {
            "---  \nname: x\n---\nbody\n": "whitespace follows the opening fence",
            "---\nname: x\n---\t\nbody\n": "whitespace follows the closing `---` fence",
        }
        for text, problem in cases.items():
            with self.subTest(text=text):
                found = frontmatter_block(text)
                self.assertIsNone(found.block)
                self.assertEqual(found.problems, (problem,))

    def test_the_keys_are_read_whatever_the_line_endings(self) -> None:
        for text in ("---\nname: a\n---\nBody\n", "---\r\nname: a\r\n---\r\nBody\r\n"):
            with self.subTest(text=text):
                self.assertEqual(keys_or_empty(text), {"name": "a"})

    def test_no_block_or_no_mapping_is_no_keys(self) -> None:
        for text in ("# Title\n", "---\n- a\n---\n", "---\na: [\n---\n"):
            with self.subTest(text=text):
                self.assertEqual(keys_or_empty(text), {})

    def test_a_block_the_fence_rule_refuses_is_an_error_not_no_keys(self) -> None:
        for text in ("---\nname: a\n", "---\nname: a\n--- \n", " ---\nname: a\n---\n"):
            with self.subTest(text=text), self.assertRaises(LayoutError):
                keys_or_empty(text)
