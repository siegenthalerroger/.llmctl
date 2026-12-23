"""The packed bundle's manifest and the directory a bundle lives in."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl.bundle import manifest as bundle_manifest

from .support import write


class BundleManifestTest(unittest.TestCase):
    """A bundle's Claude manifest is read and written in one place, and only there."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "llmctl-demo"

    def test_a_bundle_declaring_a_version_reports_it(self) -> None:
        write(
            self.folder,
            ".claude-plugin/plugin.json",
            json.dumps({"name": "llmctl-demo", "version": "2026.12.1"}),
        )
        self.assertEqual(bundle_manifest.packed_version(self.folder), "2026.12.1")

    def test_a_manifest_without_a_version_has_no_version(self) -> None:
        write(self.folder, ".claude-plugin/plugin.json", json.dumps({"name": "llmctl-demo"}))
        self.assertIsNone(bundle_manifest.packed_version(self.folder))

    def test_a_bundle_names_itself_by_its_manifest_not_its_folder(self) -> None:
        staging = self.folder.parent / "staging"
        write(
            staging,
            ".claude-plugin/plugin.json",
            json.dumps({"name": "llmctl-demo", "version": "2026.12.1"}),
        )
        self.assertEqual(bundle_manifest.bundle_identity(staging), ("llmctl-demo", "2026.12.1"))

    def test_a_manifest_written_then_read_comes_back_unchanged(self) -> None:
        manifest = {"name": "llmctl-demo", "version": "2026.12.1", "keywords": ["a", "b"]}
        bundle_manifest.write_claude_manifest(self.folder, manifest)
        self.assertEqual(bundle_manifest.read_claude_manifest(self.folder), manifest)
        self.assertTrue((self.folder / ".claude-plugin" / "plugin.json").is_file())

    def test_a_bundle_directory_is_named_under_the_marketplace_plugins_folder(self) -> None:
        marketplace = Path("/marketplace")
        self.assertEqual(
            bundle_manifest.bundle_dir(marketplace, "llmctl-demo"),
            marketplace / "plugins" / "llmctl-demo",
        )
