"""What the pack gate reports as each bundle's discovery and always-on size."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from yaml import YAMLError

from llmctl.bundle import budget as bundle_budget
from llmctl.bundle.budget import Size
from llmctl.core.errors import LayoutError

from .support import write


def bundle(root: Path, name: str, *, skills: dict[str, str], instructions: dict[str, str]) -> Path:
    """A packed bundle named `name` holding these SKILL.md and instruction texts."""
    directory = root / name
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
        self.assertEqual(size, Size(name="llmctl-x", listed=2, discovery=8 + 16, always_on=0))

    def test_an_entry_only_the_user_invokes_is_not_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = bundle(
                Path(tmp),
                "llmctl-x",
                skills={
                    "a": "---\nname: a\ndescription: 12345\n---\n",
                    "hidden": (
                        "---\nname: hidden\ndescription: 123\ndisable-model-invocation: true\n---\n"
                    ),
                },
                instructions={},
            )
            size = bundle_budget.measure(directory)
        self.assertEqual(size, Size(name="llmctl-x", listed=1, discovery=1 + 5, always_on=0))

    def test_a_prompt_is_counted_by_its_command_not_its_hidden_skill_copy(self) -> None:
        hidden_copy = "---\nname: {}\ndescription: 123\ndisable-model-invocation: true\n---\n"
        with tempfile.TemporaryDirectory() as tmp:
            directory = bundle(
                Path(tmp),
                "llmctl-x",
                skills={name: hidden_copy.format(name) for name in ("listed", "unlisted")},
                instructions={},
            )
            write(directory, "commands/listed.md", "---\ndescription: 123\n---\n")
            write(
                directory,
                "commands/unlisted.md",
                "---\ndescription: 123\ndisable-model-invocation: true\n---\n",
            )
            size = bundle_budget.measure(directory)
        self.assertEqual(
            size, Size(name="llmctl-x", listed=1, discovery=len("listed") + 3, always_on=0)
        )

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


class ListingEntryTest(unittest.TestCase):
    def entry(self, *lines: str) -> Path:
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "SKILL.md"
        path.write_text("\n".join(("---", *lines, "---", "")), encoding="utf-8")
        return path

    def test_yes_disables_model_invocation_as_python_frontmatter_reads_it(self) -> None:
        path = self.entry("description: Show me the docs", "disable-model-invocation: yes")
        self.assertEqual(bundle_budget.listing_entry(path, name="demo"), 0)

    def test_a_malformed_block_still_stops_the_measurement(self) -> None:
        path = self.entry("description: Show me the docs", "x: [")
        with self.assertRaises(YAMLError):
            bundle_budget.listing_entry(path, name="demo")

    def test_whitespace_after_a_fence_is_read_past_with_the_same_count(self) -> None:
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "SKILL.md"
        for field, size in (("disable-model-invocation: yes", 0), ("x: 3", 20)):
            with self.subTest(field=field):
                text = f"---\ndescription: Show me the docs\n{field}\n--- \nBody\n"
                path.write_text(text, encoding="utf-8")
                self.assertEqual(bundle_budget.listing_entry(path, name="demo"), size)
        path.write_text("---\ndescription: Show me the docs\nx: [\n--- \n", encoding="utf-8")
        with self.assertRaises(YAMLError):
            bundle_budget.listing_entry(path, name="demo")

    def test_any_other_fence_the_rule_refuses_stops_the_measurement(self) -> None:
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "SKILL.md"
        path.write_text("---\ndescription: Show me the docs\nBody\n", encoding="utf-8")
        with self.assertRaisesRegex(LayoutError, "no closing"):
            bundle_budget.listing_entry(path, name="demo")

    def test_a_file_without_a_block_is_listed_by_its_name_alone(self) -> None:
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "SKILL.md"
        path.write_text("Body\n", encoding="utf-8")
        self.assertEqual(bundle_budget.listing_entry(path, name="demo"), 4)


class Report(unittest.TestCase):
    def test_combines_the_common_pair_with_each_other_bundle(self) -> None:
        sizes = [
            Size(name="llmctl-baseline", listed=1, discovery=5_000, always_on=100),
            Size(name="llmctl-workflow", listed=1, discovery=1_000, always_on=0),
            Size(name="llmctl-ops", listed=2, discovery=2_500, always_on=7),
        ]
        (combined,) = bundle_budget.combinations(sizes)
        self.assertEqual(
            combined,
            Size(name="baseline + workflow + ops", listed=4, discovery=8_500, always_on=107),
        )
        self.assertEqual(bundle_budget.combinations(sizes[1:]), [])

    def test_warns_and_marks_only_rows_over_the_target(self) -> None:
        rows = [
            Size(name="llmctl-a", listed=1, discovery=8_000, always_on=0),
            Size(name="llmctl-b", listed=1, discovery=8_001, always_on=0),
        ]
        self.assertEqual(
            bundle_budget.warnings(rows),
            ["b: skill discovery is 8,001 characters, over the 8,000-character house target"],
        )
        lines = bundle_budget.table(rows).splitlines()
        self.assertEqual(lines[2], "| a | 1 | 8,000 | 0 |")
        self.assertEqual(lines[3], "| b | 1 | 8,001 ⚠ | 0 |")
