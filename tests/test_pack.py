"""How the packer materialises and audits a scratch export.

A plain `apm install` turns frozen when `CI` is set and a lockfile exists, so
the release would refuse every lockfile an older APM wrote. Only an
explicit `--no-frozen` keeps the install-then-compare check the packer relies on.

The audit tolerates exactly one APM false positive, still present on 1.0.0 (issue #95) and nothing
else, so these tests pin both edges of that exception.
"""

from __future__ import annotations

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
