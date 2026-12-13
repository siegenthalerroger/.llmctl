"""Relative Markdown links in a copy that lives in another directory."""

from __future__ import annotations

import unittest
from pathlib import Path

from llmctl.markdown_links import relink


class RelinkTest(unittest.TestCase):
    def test_links_follow_the_copy_one_level_deeper(self) -> None:
        text = "See [s](../skills/x/SKILL.md#a), [u](https://e.x/y) and [h](#top)."
        moved = relink(
            text,
            source_dir=Path("/b/commands"),
            target_dir=Path("/b/com.github.copilot/commands"),
        )
        self.assertEqual(
            moved, "See [s](../../skills/x/SKILL.md#a), [u](https://e.x/y) and [h](#top)."
        )

    def test_code_is_left_alone(self) -> None:
        text = (
            "Run `fns[0](arg)` or ``a`[b](c)`` then [s](../s.md).\n"
            "```py\n"
            "f = fns[0](arg)\n"
            "~~~\n"
            "g = fns[1](arg)\n"
            "```\n"
            "After the fence: [t](../t.md).\n"
            "~~~~\n"
            "h = fns[2](arg)\n"
        )
        moved = relink(text, source_dir=Path("/b/x"), target_dir=Path("/b/y/z"))
        self.assertEqual(
            moved,
            text.replace("[s](../s.md)", "[s](../../s.md)").replace(
                "[t](../t.md)", "[t](../../t.md)"
            ),
        )

    def test_titled_links_and_reference_definitions_follow_the_copy(self) -> None:
        text = '[a](../x.md "t") [b](../y.md \'u\')\n\n[r]: ../z.md#h\n  [q]: <../w.md> "t"\n'
        moved = relink(text, source_dir=Path("/a/b"), target_dir=Path("/a/b/c"))
        self.assertEqual(
            moved,
            "[a](../../x.md \"t\") [b](../../y.md 'u')\n\n[r]: ../../z.md#h\n"
            '  [q]: <../../w.md> "t"\n',
        )

    def test_a_query_or_anchor_only_target_is_left_alone(self) -> None:
        text = "[q](?tab=1) [h](#top) [p](../x.md?raw=1#l2)"
        self.assertEqual(
            relink(text, source_dir=Path("/a/b"), target_dir=Path("/a/b/c")),
            "[q](?tab=1) [h](#top) [p](../../x.md?raw=1#l2)",
        )

    def test_an_unmatched_backtick_shields_only_its_own_paragraph(self) -> None:
        text = "a `x\n\nb [l](../skills/a.md)\n\nc `y`\n"
        moved = relink(text, source_dir=Path("/b/agents"), target_dir=Path("/b/com/agents"))
        self.assertEqual(moved, text.replace("../skills/a.md", "../../skills/a.md"))

    def test_crlf_text_keeps_its_line_endings_and_its_fences(self) -> None:
        text = "[s](../s.md)\r\n\r\n```\r\nf = fns[0](arg)\r\n```\r\n[t](../t.md)\r\n"
        moved = relink(text, source_dir=Path("/b/x"), target_dir=Path("/b/y/z"))
        self.assertEqual(
            moved, text.replace("(../s.md)", "(../../s.md)").replace("(../t.md)", "(../../t.md)")
        )

    def test_an_unclosed_fence_runs_to_the_end(self) -> None:
        text = "[s](../s.md)\n```\nf = fns[0](../arg)\n"
        moved = relink(text, source_dir=Path("/b/x"), target_dir=Path("/b/y/z"))
        self.assertEqual(moved, text.replace("(../s.md)", "(../../s.md)"))

    def test_absolute_paths_are_left_alone(self) -> None:
        text = "[a](/abs/path.md)"
        self.assertEqual(relink(text, source_dir=Path("/b/x"), target_dir=Path("/b/y/z")), text)


if __name__ == "__main__":
    unittest.main()
