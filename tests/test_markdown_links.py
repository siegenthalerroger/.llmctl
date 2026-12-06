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

    def test_absolute_paths_are_left_alone(self) -> None:
        text = "[a](/abs/path.md)"
        self.assertEqual(relink(text, source_dir=Path("/b/x"), target_dir=Path("/b/y/z")), text)


if __name__ == "__main__":
    unittest.main()
