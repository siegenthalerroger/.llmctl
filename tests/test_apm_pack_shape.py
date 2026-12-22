"""The check that holds real `apm pack` output to the layout the golden test's fixture assumes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl.bundle import shape as apm_pack_shape

from .support import write
from .test_pack_golden import CANNED_BUNDLE


class ShapeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.bundle = Path(self.enterContext(tempfile.TemporaryDirectory())) / "b"
        for rel, text in CANNED_BUNDLE.items():
            write(self.bundle, rel, text)

    def test_the_canned_bundle_has_the_shape(self) -> None:
        self.assertEqual(apm_pack_shape.problems(self.bundle), [])

    def test_optional_root_entries_are_accepted(self) -> None:
        write(self.bundle, ".mcp.json", "{}")
        write(self.bundle, ".lsp.json", "{}")
        write(self.bundle, "hooks.json", "{}")
        write(self.bundle, "hooks/scripts/x.py")
        write(self.bundle, "commands/go.md")
        self.assertEqual(apm_pack_shape.problems(self.bundle), [])

    def test_a_manifest_moved_off_the_root_is_reported(self) -> None:
        (self.bundle / "plugin.json").rename(self.bundle / "manifest.json")
        self.assertEqual(
            apm_pack_shape.problems(self.bundle),
            ["no plugin.json at the bundle root", "unexpected manifest.json at the bundle root"],
        )

    def test_nested_components_and_skills_without_skill_md_are_reported(self) -> None:
        write(self.bundle, "agents/sub/helper.agent.md")
        write(self.bundle, "skills/empty/README.md")
        self.assertEqual(
            apm_pack_shape.problems(self.bundle),
            ["agents/sub is not a *.agent.md file", "skills/empty has no SKILL.md"],
        )

    def test_key_changes_are_reported(self) -> None:
        write(self.bundle, "plugin.json", json.dumps({"name": "x", "version": "1"}))
        lock = CANNED_BUNDLE["apm.lock.yaml"].replace("  target: claude\n", "  targets: claude\n")
        write(self.bundle, "apm.lock.yaml", lock.replace("apm_version:", "apm_release:"))
        self.assertEqual(
            apm_pack_shape.problems(self.bundle),
            [
                "plugin.json lacks description, license",
                "apm.lock.yaml lacks apm_version",
                "apm.lock.yaml has new apm_release",
                "apm.lock.yaml pack: lacks target",
                "apm.lock.yaml pack: has new targets",
            ],
        )

    def test_extra_plugin_keys_from_apm_yml_are_accepted(self) -> None:
        manifest = json.loads(CANNED_BUNDLE["plugin.json"]) | {"author": {"name": "a"}}
        write(self.bundle, "plugin.json", json.dumps(manifest))
        self.assertEqual(apm_pack_shape.problems(self.bundle), [])
