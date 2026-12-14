"""What the pack gate reports as each bundle's discovery and always-on size (TODO 4w)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl import bundle_budget
from llmctl.bundle_budget import Size

from .support import write


def bundle(root: Path, name: str, *, skills: dict[str, str], instructions: dict[str, str]) -> Path:
    """A packed bundle named `name` holding these SKILL.md and instruction texts."""
    directory = root / f"{name}-0.0.0"
    write(directory, ".claude-plugin/plugin.json", json.dumps({"name": name}))
    for skill, text in skills.items():
        write(directory, f"skills/{skill}/SKILL.md", text)
    for file, text in instructions.items():
        write(directory, f"instructions/{file}.instructions.md", text)
    return directory


class Measure(unittest.TestCase):
    def test_counts_name_description_and_when_to_use_of_every_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = bundle(
                Path(tmp),
                "llmctl-x",
                skills={
                    "a": "---\nname: abc\ndescription: 12345\n---\nbody",
                    "b": "---\nname: b\ndescription: >\n  folded\n  text\nwhen_to_use: 1234\n---\n",
                },
                instructions={},
            )
            size = bundle_budget.measure(directory)
        # "abc" + "12345"; "b" + "folded text" + "1234"
        self.assertEqual(size, Size(name="llmctl-x", skills=2, discovery=8 + 16, always_on=0))

    def test_always_on_counts_only_instructions_without_apply_to(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = bundle(
                Path(tmp),
                "llmctl-x",
                skills={},
                instructions={
                    "always": "---\ndescription: d\n---\n\nten chars!\n",
                    "scoped": "---\ndescription: d\napplyTo: '**/*.py'\n---\n\nnot counted\n",
                },
            )
            self.assertEqual(bundle_budget.measure(directory).always_on, len("ten chars!"))


class Report(unittest.TestCase):
    def test_combines_the_common_pair_with_each_other_bundle(self) -> None:
        sizes = [
            Size(name="llmctl-baseline", skills=1, discovery=5_000, always_on=100),
            Size(name="llmctl-workflow", skills=1, discovery=1_000, always_on=0),
            Size(name="llmctl-ops", skills=2, discovery=2_500, always_on=7),
        ]
        (combined,) = bundle_budget.combinations(sizes)
        self.assertEqual(
            combined,
            Size(name="baseline + workflow + ops", skills=4, discovery=8_500, always_on=107),
        )
        self.assertEqual(bundle_budget.combinations(sizes[1:]), [])

    def test_warns_and_marks_only_rows_over_the_target(self) -> None:
        rows = [
            Size(name="llmctl-a", skills=1, discovery=8_000, always_on=0),
            Size(name="llmctl-b", skills=1, discovery=8_001, always_on=0),
        ]
        self.assertEqual(
            bundle_budget.warnings(rows),
            ["b: skill discovery is 8,001 characters, over the 8,000-character house target"],
        )
        lines = bundle_budget.table(rows).splitlines()
        self.assertEqual(lines[2], "| a | 1 | 8,000 | 0 |")
        self.assertEqual(lines[3], "| b | 1 | 8,001 ⚠ | 0 |")


if __name__ == "__main__":
    unittest.main()
