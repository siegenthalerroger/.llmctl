"""How the packer materialises and audits a scratch export.

A plain `apm install` turns frozen when `CI` is set and a lockfile exists, so
the release would refuse every lockfile an older APM wrote. Only an
explicit `--no-frozen` keeps the install-then-compare check the packer relies on.

The audit tolerates exactly one APM false positive, still present on 1.0.0 (issue #95) and nothing
else, so these tests pin both edges of that exception.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from llmctl import pack_marketplace, workspace

from .support import write

SUBSET_MISS = "blader/humanizer: recorded skill subset path(s) not found in package tree: *"


def report(*checks: tuple[str, bool, list[str]]) -> dict:
    """An `apm audit --format json` report holding these (name, passed, details) checks."""
    return {
        "passed": all(passed for _, passed, _ in checks),
        "checks": [
            {"name": name, "passed": passed, "message": "", "details": details}
            for name, passed, details in checks
        ],
    }


def export_with(root: Path, *, subset: str, root_skill: bool) -> Path:
    """A scratch export whose lockfile records humanizer with `subset`."""
    write(
        root,
        "apm.lock.yaml",
        f"dependencies:\n- repo_url: blader/humanizer\n  skill_subset: {subset}\n",
    )
    write(root, "apm_modules/blader/humanizer/SKILL.md" if root_skill else "apm_modules/x", "x")
    return root


class InstallTest(unittest.TestCase):
    def test_install_opts_out_of_frozen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp)
            write(export, "apm.yml", "name: p\nversion: 0.0.0\n")
            with mock.patch.object(pack_marketplace, "run") as run:
                pack_marketplace.install_reproducibly(export, "p")
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["apm", "install"])
        self.assertIn("--no-frozen", args)


class AuditTest(unittest.TestCase):
    def failures(self, audit: dict, *, subset: str = '["*"]', root_skill: bool = True) -> tuple:
        with tempfile.TemporaryDirectory() as tmp:
            export = export_with(Path(tmp), subset=subset, root_skill=root_skill)
            return pack_marketplace.audit_failures(audit, export)

    def test_star_subset_on_a_root_skill_is_tolerated(self) -> None:
        audit = report(("skill-subset-consistency", False, [SUBSET_MISS]), ("drift", True, []))
        self.assertEqual(self.failures(audit), ([], [SUBSET_MISS]))

    def test_the_same_detail_without_a_root_skill_is_real(self) -> None:
        audit = report(("skill-subset-consistency", False, [SUBSET_MISS]))
        failures, tolerated = self.failures(audit, root_skill=False)
        self.assertEqual((len(failures), tolerated), (1, []))

    def test_the_same_detail_without_a_locked_star_is_real(self) -> None:
        audit = report(("skill-subset-consistency", False, [SUBSET_MISS]))
        failures, tolerated = self.failures(audit, subset="[humanizer]")
        self.assertEqual((len(failures), tolerated), (1, []))

    def test_every_other_failure_stays_real(self) -> None:
        audit = report(
            ("skill-subset-consistency", False, [SUBSET_MISS, "other/repo: mismatch"]),
            ("content-integrity", False, ["hidden unicode in SKILL.md"]),
            ("drift", False, []),
        )
        failures, tolerated = self.failures(audit)
        self.assertEqual(tolerated, [SUBSET_MISS])
        self.assertEqual(
            [f.split(":")[0] for f in failures],
            ["skill-subset-consistency", "content-integrity", "drift"],
        )


class BundleCurrencyTest(unittest.TestCase):
    """A bundle's folder never changes name, so its manifest decides whether it is current."""

    def setUp(self) -> None:
        self.plugins = Path(self.enterContext(tempfile.TemporaryDirectory())) / "plugins"

    def pack(self, folder: str, version: str) -> None:
        manifest = {"name": folder, "version": version}
        write(self.plugins, f"{folder}/.claude-plugin/plugin.json", json.dumps(manifest))

    def test_a_bundle_declaring_the_version_is_kept(self) -> None:
        self.pack("llmctl-demo", "2026.12.1")
        self.assertTrue(
            pack_marketplace.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1")
        )

    def test_a_bundle_declaring_another_version_is_packed_again(self) -> None:
        self.pack("llmctl-demo", "2026.11.1")
        self.assertFalse(
            pack_marketplace.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1")
        )

    def test_a_missing_bundle_is_packed(self) -> None:
        self.assertFalse(
            pack_marketplace.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1")
        )

    def test_a_folder_from_before_the_stable_names_does_not_count(self) -> None:
        self.pack("llmctl-demo-2026.12.1", "2026.12.1")
        self.assertFalse(
            pack_marketplace.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1")
        )

    def test_a_bundle_without_a_manifest_is_packed(self) -> None:
        write(self.plugins, "llmctl-demo/skills/s/SKILL.md", "x")
        self.assertIsNone(pack_marketplace.packed_version(self.plugins / "llmctl-demo"))
        self.assertFalse(
            pack_marketplace.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1")
        )


if __name__ == "__main__":
    unittest.main()


README = """\
# Marketplace

## Pick your plugins

| Plugin | What it helps with |
| --- | --- |
| `llmctl-a` | A |
| `llmctl-b` | B |

## Before you start

| `not-a-plugin` | ignored outside the section |
"""


class PackPlanTest(unittest.TestCase):
    """The preview and the pack read one decision: keep, or pack afresh."""

    def setUp(self) -> None:
        self.plugins = Path(self.enterContext(tempfile.TemporaryDirectory())) / "plugins"
        self.pack("llmctl-current", "2026.12.1")
        self.pack("llmctl-stale", "2026.11.1")
        write(self.plugins, "llmctl-old-2026.12.1/.claude-plugin/plugin.json", "{}")
        self.versions = {
            "llmctl-current": "2026.12.1",
            "llmctl-stale": "2026.12.2",
            "llmctl-old": "2026.12.1",
        }

    def pack(self, folder: str, version: str) -> None:
        write(
            self.plugins,
            f"{folder}/.claude-plugin/plugin.json",
            json.dumps({"name": folder, "version": version}),
        )

    def test_an_unselected_stale_bundle_is_packed_in_the_preview_too(self) -> None:
        plan = pack_marketplace.pack_plan(self.plugins, self.versions, repack=set())
        self.assertEqual(
            plan,
            [
                ("keep", "llmctl-current", "2026.12.1"),
                ("pack", "llmctl-stale", "2026.12.2"),
                ("pack", "llmctl-old", "2026.12.1"),
            ],
        )

    def test_a_selected_bundle_is_packed_even_when_current(self) -> None:
        plan = pack_marketplace.pack_plan(self.plugins, self.versions, repack={"llmctl-current"})
        self.assertEqual(plan[0], ("pack", "llmctl-current", "2026.12.1"))


class ReadmePluginTableTest(unittest.TestCase):
    def test_a_table_matching_the_catalogue_passes(self) -> None:
        pack_marketplace.check_readme_plugin_table(README, ["llmctl-a", "llmctl-b"])

    def test_a_package_missing_from_the_table_fails(self) -> None:
        with self.assertRaisesRegex(pack_marketplace.PackError, "missing llmctl-c"):
            pack_marketplace.check_readme_plugin_table(README, ["llmctl-a", "llmctl-b", "llmctl-c"])

    def test_a_row_for_no_package_fails(self) -> None:
        with self.assertRaisesRegex(pack_marketplace.PackError, "not in the catalogue: llmctl-b"):
            pack_marketplace.check_readme_plugin_table(README, ["llmctl-a"])

    def test_a_readme_without_the_section_is_not_checked(self) -> None:
        pack_marketplace.check_readme_plugin_table("# Marketplace\n", ["llmctl-a"])

    def test_this_repositorys_readme_lists_every_package(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        names = [package.name for package in workspace.packages(repo)]
        text = (repo / pack_marketplace.README_SOURCE).read_text(encoding="utf-8")
        pack_marketplace.check_readme_plugin_table(text, names)
