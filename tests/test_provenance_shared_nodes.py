"""YAML anchors and aliases that make a provenance entry share text with another place."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check_licenses
from llmctl.core import provenance as core_provenance
from llmctl.core.pin_writer import PinError, write_pin

from .support import SKILLS, write

URL = "https://example.org"
OTHER = "https://example.org/other"
REVISION = "2026-01-02T03:04:05Z"

ALIAS_OUTSIDE = f"""\
metadata:
  provenance:
    authoritativeSpec:
      - url: {URL}
        tracking: &pin
          revision: "{REVISION}"
  snapshot: *pin
"""


def message(where: str, anchor: str) -> str:
    return (
        f"{where}: the entry shares the YAML node `&{anchor}` with another place in the "
        "frontmatter through an alias - a revision recorded there would change both"
    )


SPEC = f"authoritativeSpec -> {URL}"
OTHER_SPEC = f"authoritativeSpec -> {OTHER}"


class SharedNodeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def file(self, block: str) -> Path:
        return write(self.root, f"{SKILLS}/SKILL.md", f"---\n{block}---\n")

    def malformed(self, block: str) -> tuple[str, ...]:
        return core_provenance.parse(self.file(block)).malformed

    def shared(self, block: str) -> tuple[str, ...]:
        """Without the misplaced-block reports an alias of a provenance block also earns."""
        return tuple(p for p in self.malformed(block) if "shares the YAML node" in p)

    def test_anchor_inside_the_entry_and_alias_outside(self) -> None:
        record = core_provenance.parse(self.file(ALIAS_OUTSIDE))
        self.assertEqual(record.malformed, (message(SPEC, "pin"),))
        (entry,) = record.entries
        self.assertEqual(
            entry.tracking, core_provenance.Tracking(pin=core_provenance.Pin(revision=REVISION))
        )

    def test_anchor_outside_and_alias_inside_the_entry(self) -> None:
        for shared, entry, anchor in (
            (f'shared: &t\n  revision: "{REVISION}"\n', f"url: {URL}\n        tracking: *t", "t"),
            (
                f'shared: &r "{REVISION}"\n',
                f"url: {URL}\n        tracking:\n          revision: *r",
                "r",
            ),
            (f"shared: &u {URL}\n", "url: *u", "u"),
        ):
            with self.subTest(entry=entry):
                block = (
                    f"{shared}metadata:\n  provenance:\n    authoritativeSpec:\n      - {entry}\n"
                )
                self.assertEqual(self.malformed(block), (message(SPEC, anchor),))

    def test_a_merge_key(self) -> None:
        for block in (
            f"base: &base\n  url: {URL}\nmetadata:\n  provenance:\n"
            "    authoritativeSpec:\n      - <<: *base\n",
            f'base: &base\n  revision: "{REVISION}"\nmetadata:\n  provenance:\n'
            f"    authoritativeSpec:\n      - url: {URL}\n        tracking:\n          <<: *base\n",
            f"base: &base\n  provenance:\n    authoritativeSpec:\n      - {URL}\n"
            "metadata:\n  <<: *base\n",
        ):
            with self.subTest(block=block):
                self.assertEqual(self.shared(block), (message(SPEC, "base"),))

    def test_two_entries_sharing_one_tracking_node(self) -> None:
        block = (
            "metadata:\n  provenance:\n    authoritativeSpec:\n"
            f'      - url: {URL}\n        tracking: &pin\n          revision: "{REVISION}"\n'
            f"      - url: {OTHER}\n        tracking: *pin\n"
        )
        self.assertEqual(self.malformed(block), (message(SPEC, "pin"), message(OTHER_SPEC, "pin")))

    def test_one_node_twice_within_an_entry(self) -> None:
        block = (
            "metadata:\n  provenance:\n    authoritativeSpec:\n"
            f'      - url: {URL}\n        took: &x "text"\n        license: *x\n'
        )
        self.assertEqual(self.malformed(block), (message(SPEC, "x"),))

    def test_an_alias_of_a_whole_container_reaches_every_entry(self) -> None:
        entries = f"      - {URL}\n      - {OTHER}\n"
        for anchor, block in (
            (
                "list",
                f"metadata:\n  provenance:\n    authoritativeSpec: &list\n{entries}x: *list\n",
            ),
            ("all", f"metadata:\n  provenance: &all\n    authoritativeSpec:\n{entries}x: *all\n"),
            (
                "meta",
                f"metadata: &meta\n  provenance:\n    authoritativeSpec:\n{entries}x: *meta\n",
            ),
        ):
            with self.subTest(anchor=anchor):
                self.assertEqual(
                    self.shared(block), (message(SPEC, anchor), message(OTHER_SPEC, anchor))
                )

    def test_an_alias_away_from_provenance_is_accepted(self) -> None:
        block = (
            "a: &a [1]\nb: *a\nmetadata:\n  provenance:\n    authoritativeSpec:\n"
            f"      - url: {URL}\n        took: &unused text\n  c: *a\n"
        )
        self.assertEqual(self.malformed(block), ())

    def test_the_licences_gate_fails_and_names_the_file_and_source(self) -> None:
        self.file(ALIAS_OUTSIDE)
        report = check_licenses.check(self.root)
        ((path, problem),) = report.errors
        self.assertEqual(path, f"{SKILLS}/SKILL.md")
        self.assertIn(message(SPEC, "pin"), problem)

    def test_the_writer_refuses_without_writing(self) -> None:
        path = self.file(ALIAS_OUTSIDE)
        before = path.read_bytes()
        with self.assertRaisesRegex(PinError, "shares the YAML node `&pin`"):
            write_pin(
                path,
                kind=core_provenance.BINDING,
                url=URL,
                pin=core_provenance.Pin(revision="2027"),
            )
        self.assertEqual(path.read_bytes(), before)
