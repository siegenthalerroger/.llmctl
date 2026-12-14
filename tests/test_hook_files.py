"""The always-on hook's file list against the instruction files baseline carries."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl import check_hook_files

from .support import ROOT, write

HOOK = "packages/baseline/.apm/hooks/always-on-instructions.hook.json"
INSTRUCTIONS = "packages/baseline/.apm/instructions"


def hook_json(*names: str) -> str:
    args = " ".join(f'"${{CLAUDE_PLUGIN_ROOT}}/.apm/instructions/{n}"' for n in names)
    command = f'python3 "${{CLAUDE_PLUGIN_ROOT}}/.apm/hooks/scripts/x.py" {args}'
    return json.dumps(
        {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": command}]}]}}
    )


class HookFilesTest(unittest.TestCase):
    def repo(self, hook: list[str], files: dict[str, str]) -> Path:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(root, HOOK, hook_json(*hook))
        for name, text in files.items():
            write(root, f"{INSTRUCTIONS}/{name}", text)
        return root

    def test_agreeing_sets_pass(self) -> None:
        root = self.repo(
            ["a.instructions.md", "b.instructions.md"],
            {"a.instructions.md": "Be brief.\n", "b.instructions.md": "---\napplyTo: x\n---\nB\n"},
        )
        self.assertEqual(check_hook_files.check(root), [])

    def test_always_on_file_missing_from_hook_is_reported(self) -> None:
        root = self.repo(
            ["a.instructions.md"], {"a.instructions.md": "A\n", "new.instructions.md": "N\n"}
        )
        (error,) = check_hook_files.check(root)
        self.assertIn("new.instructions.md", error[1])

    def test_scoped_file_missing_from_hook_is_reported(self) -> None:
        scoped = "---\napplyTo: x\n---\nS\n"
        root = self.repo([], {"s.instructions.md": scoped})
        (error,) = check_hook_files.check(root)
        self.assertIn("s.instructions.md", error[1])

    def test_listed_file_that_does_not_exist_and_duplicates_are_reported(self) -> None:
        root = self.repo(
            ["a.instructions.md", "a.instructions.md", "gone.instructions.md"],
            {"a.instructions.md": "A\n"},
        )
        messages = [m for _, m in check_hook_files.check(root)]
        self.assertEqual(len(messages), 2)
        self.assertTrue(any("gone.instructions.md" in m for m in messages))
        self.assertTrue(any("more than once" in m for m in messages))

    def test_this_repository_agrees(self) -> None:
        self.assertEqual(check_hook_files.check(ROOT), [])


if __name__ == "__main__":
    unittest.main()
