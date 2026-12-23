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
from types import SimpleNamespace
from unittest import mock

from llmctl import pack_marketplace
from llmctl.bundle import plan as bundle_plan
from llmctl.bundle.manifest import packed_version
from llmctl.core import workspace
from llmctl.core.errors import PackError, WorkspaceError
from llmctl.pack import install as pack_install
from llmctl.pack import marketplace as pack_marketplace_tree

from .support import write
from .test_pack_golden import make_workspace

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
            with mock.patch.object(pack_install, "run") as run:
                pack_install.install_reproducibly(export, "p")
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["apm", "install"])
        self.assertIn("--no-frozen", args)


class AuditTest(unittest.TestCase):
    def failures(self, audit: dict, *, subset: str = '["*"]', root_skill: bool = True) -> tuple:
        with tempfile.TemporaryDirectory() as tmp:
            export = export_with(Path(tmp), subset=subset, root_skill=root_skill)
            return pack_install.audit_failures(audit, export)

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
        self.assertTrue(bundle_plan.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1"))

    def test_a_bundle_declaring_another_version_is_packed_again(self) -> None:
        self.pack("llmctl-demo", "2026.11.1")
        self.assertFalse(bundle_plan.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1"))

    def test_a_missing_bundle_is_packed(self) -> None:
        self.assertFalse(bundle_plan.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1"))

    def test_a_folder_from_before_the_stable_names_does_not_count(self) -> None:
        self.pack("llmctl-demo-2026.12.1", "2026.12.1")
        self.assertFalse(bundle_plan.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1"))

    def test_a_bundle_without_a_manifest_is_packed(self) -> None:
        write(self.plugins, "llmctl-demo/skills/s/SKILL.md", "x")
        self.assertIsNone(packed_version(self.plugins / "llmctl-demo"))
        self.assertFalse(bundle_plan.bundle_is_current(self.plugins, "llmctl-demo", "2026.12.1"))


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
        plan = bundle_plan.pack_plan(self.plugins, self.versions, repack=set())
        self.assertEqual(
            plan,
            [
                ("keep", "llmctl-current", "2026.12.1"),
                ("pack", "llmctl-stale", "2026.12.2"),
                ("pack", "llmctl-old", "2026.12.1"),
            ],
        )

    def test_a_selected_bundle_is_packed_even_when_current(self) -> None:
        plan = bundle_plan.pack_plan(self.plugins, self.versions, repack={"llmctl-current"})
        self.assertEqual(plan[0], ("pack", "llmctl-current", "2026.12.1"))


class ReadmePluginTableTest(unittest.TestCase):
    def test_a_table_matching_the_catalogue_passes(self) -> None:
        pack_marketplace_tree.check_readme_plugin_table(README, ["llmctl-a", "llmctl-b"])

    def test_a_package_missing_from_the_table_fails(self) -> None:
        with self.assertRaisesRegex(PackError, "missing llmctl-c"):
            pack_marketplace_tree.check_readme_plugin_table(
                README, ["llmctl-a", "llmctl-b", "llmctl-c"]
            )

    def test_a_row_for_no_package_fails(self) -> None:
        with self.assertRaisesRegex(PackError, "not in the catalogue: llmctl-b"):
            pack_marketplace_tree.check_readme_plugin_table(README, ["llmctl-a"])

    def test_a_readme_without_the_section_is_not_checked(self) -> None:
        pack_marketplace_tree.check_readme_plugin_table("# Marketplace\n", ["llmctl-a"])


def package(manifest: dict[str, str]) -> workspace.Package:
    return workspace.Package("p", Path("/nowhere/p"), "p", manifest)


class CatalogueEntriesTest(unittest.TestCase):
    def test_each_entry_is_the_name_description_and_category_of_its_manifest(self) -> None:
        entries = pack_marketplace_tree.catalogue_entries(
            [
                package(
                    {
                        "name": "p",
                        "description": "Does p.",
                        "category": "productivity",
                        "version": "0.0.0",
                    }
                )
            ]
        )
        self.assertEqual(
            entries, [{"name": "p", "description": "Does p.", "category": "productivity"}]
        )

    def test_a_manifest_missing_entry_keys_names_every_one_of_them(self) -> None:
        with self.assertRaises(PackError) as raised:
            pack_marketplace_tree.catalogue_entries([package({"name": "p"})])
        self.assertIn("packages/p/apm.yml is missing", str(raised.exception))
        self.assertIn("`description`", str(raised.exception))
        self.assertIn("`category`", str(raised.exception))


class CopyMarketplaceFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.ws, "README.marketplace.md", "readme")
        write(self.ws, "LICENSE.marketplace", "license")
        write(self.ws, ".gitignore.marketplace", "ignore")
        write(self.ws, "LICENSES/MIT.txt", "mit")
        self.marketplace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.marketplace, "README.md", "old")
        write(self.marketplace, "LICENSES/STALE.txt", "stale")

    def test_each_marketplace_file_lands_under_its_published_name(self) -> None:
        pack_marketplace_tree.copy_marketplace_files(self.ws, self.marketplace)
        self.assertEqual((self.marketplace / "README.md").read_text(encoding="utf-8"), "readme")
        self.assertEqual((self.marketplace / "LICENSE").read_text(encoding="utf-8"), "license")
        self.assertEqual((self.marketplace / ".gitignore").read_text(encoding="utf-8"), "ignore")

    def test_the_licences_directory_is_replaced_not_merged(self) -> None:
        pack_marketplace_tree.copy_marketplace_files(self.ws, self.marketplace)
        self.assertEqual(
            sorted(p.name for p in (self.marketplace / "LICENSES").iterdir()), ["MIT.txt"]
        )

    def test_a_missing_marketplace_source_is_refused(self) -> None:
        (self.ws / "LICENSE.marketplace").unlink()
        with self.assertRaisesRegex(PackError, "no LICENSE.marketplace in"):
            pack_marketplace_tree.copy_marketplace_files(self.ws, self.marketplace)


REPACK_VERSIONS = {"a": "1", "b": "2"}


class NamedPackagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(self.enterContext(tempfile.TemporaryDirectory()))
        make_workspace(self.ws)

    def test_an_omitted_option_names_no_package(self) -> None:
        self.assertIsNone(pack_marketplace.named_packages(self.ws, []))

    def test_a_listed_package_is_named(self) -> None:
        self.assertEqual(pack_marketplace.named_packages(self.ws, ["demo"]), {"llmctl-demo"})

    def test_an_unknown_name_is_refused(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "no package matched nope"):
            pack_marketplace.named_packages(self.ws, ["nope"])


class RepackSetTest(unittest.TestCase):
    def test_named_packages_are_repacked_whatever_the_everything_flag_says(self) -> None:
        repack = pack_marketplace.repack_set(
            REPACK_VERSIONS,
            [SimpleNamespace(name="a")],
            everything=True,
            named={"b"},
        )
        self.assertEqual(repack, {"b"})

    def test_everything_repacks_every_bundle_and_otherwise_only_the_planned_ones(self) -> None:
        plans = [SimpleNamespace(name="a")]
        self.assertEqual(
            pack_marketplace.repack_set(REPACK_VERSIONS, plans, everything=True, named=None),
            {"a", "b"},
        )
        self.assertEqual(
            pack_marketplace.repack_set(REPACK_VERSIONS, plans, everything=False, named=None),
            {"a"},
        )
