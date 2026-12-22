"""One bundle packed end to end, offline, against a stored bundle tree.

`apm pack` is replaced by a stand-in that writes a canned bundle shaped like
APM 0.40.3's output (plugin.json at the root, an embedded apm.lock.yaml, a
vendored skill carrying its upstream's repository scaffolding); the install and
audit steps, which need the network, do nothing. Everything the packer does to
the bundle after that runs for real, and the result, with the marketplace's
ALWAYS_ON_INSTRUCTIONS.md beside it, must match tests/golden/marketplace/ file
for file. Packer.pack holds the canned bundle to apm_pack_shape, the same layout
the `pack` gate holds real APM output to, so the fixture cannot drift from APM
unnoticed.

Regenerate the golden tree with LLMCTL_UPDATE_GOLDEN=1, then read its diff:
every changed file is a change to what the release ships.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from llmctl import pack_marketplace
from llmctl.core import workspace
from llmctl.harness import mcp as harness_mcp

from .support import write

GOLDEN = Path(__file__).parent / "golden" / "marketplace"
NAME, VERSION = "llmctl-demo", "2026.12.1"
BUNDLE = pack_marketplace.bundle_dir_name(NAME)
APM_OUTPUT = pack_marketplace.apm_output_name(NAME, VERSION)
NEXT = "2026.12.2"

MANIFEST = """\
name: llmctl-demo
displayName: llmctl Demo
version: 0.0.0
description: Demo bundle for the golden pack test.
license: MIT AND CC-BY-SA-4.0
category: Development
pluginDependencies: [llmctl-baseline]
dependencies:
  apm:
    - example/upstream#0123456789abcdef0123456789abcdef01234567
  mcp: []
"""

# What `apm pack -o <dir>` leaves in <dir>/<name>-<version>/ for MANIFEST, which Packer.pack
# moves to plugins/<name>/. It is checked against apm_pack_shape, the layout the pack gate
# holds real APM output to.
CANNED_BUNDLE = {
    "plugin.json": (
        '{\n  "name": "llmctl-demo",\n  "version": "2026.12.1",\n'
        '  "description": "Demo bundle for the golden pack test.",\n'
        '  "license": "MIT AND CC-BY-SA-4.0"\n}'
    ),
    "apm.lock.yaml": (
        "pack:\n  format: claude-plugin\n  target: claude\n"
        "  packed_at: '2026-12-14T00:00:00+00:00'\n  bundle_files: {}\n  renderings: {}\n"
        "lockfile_version: '1'\napm_version: 0.40.3\ndependencies:\n"
        "- repo_url: example/upstream\n"
        "  resolved_commit: 0123456789abcdef0123456789abcdef01234567\n"
    ),
    "agents/helper.agent.md": (
        "---\nname: helper\ndescription: Answers questions about the demo.\n---\n\nHelp.\n"
    ),
    "instructions/style.instructions.md": "---\ndescription: Style.\n---\n\nBe brief.\n",
    "instructions/python.instructions.md": (
        "---\ndescription: Python rules.\napplyTo: '**/*.py'\n---\n\nType everything.\n"
    ),
    "skills/demo/SKILL.md": "---\nname: demo\ndescription: Demo skill.\n---\n\nDo it.\n",
    # A vendored upstream: kept are its licence, skill and references; the rest is cruft.
    "skills/vendored/SKILL.md": (
        "---\nname: vendored\ndescription: Vendored skill.\nlicense: Apache-2.0\n---\n\n"
        "See [the guide](references/guide.md).\n"
    ),
    "skills/vendored/LICENSE": "Apache licence of the upstream.\n",
    "skills/vendored/references/guide.md": "Guide.\n",
    "skills/vendored/.github/workflows/ci.yml": "on: push\n",
    "skills/vendored/CLAUDE.md": "Upstream's own instructions.\n",
    "skills/vendored/apm.yml": "name: upstream\n",
    "skills/vendored/.gitignore": "*.pyc\n",
}


def canned_run(version: str) -> Callable[[list[str], Path | str], None]:
    """A stand-in `apm pack -o <dir>` that writes the canned bundle under `version`'s folder.

    Any other command is a new dependency of the test, so it fails loudly.
    """

    def run(args: list[str], cwd: Path | str) -> None:
        if args[:3] != ["apm", "pack", "-o"]:
            raise AssertionError(f"unexpected command in {cwd}: {args}")
        for rel, text in CANNED_BUNDLE.items():
            write(Path(args[3]) / pack_marketplace.apm_output_name(NAME, version), rel, text)

    return run


fake_run = canned_run(VERSION)


def make_workspace(root: Path) -> workspace.Package:
    """A workspace with one package and licence texts kept short for the golden tree."""
    write(root, "packages/demo/apm.yml", MANIFEST)
    write(root, "packages/demo/apm.lock.yaml", "lockfile_version: '1'\ndependencies: []\n")
    write(root, "LICENSE", "MIT licence of the workspace.\n")
    for spdx in ("MIT", "CC-BY-SA-4.0", "Apache-2.0"):
        write(root, f"LICENSES/{spdx}.txt", f"{spdx} licence text.\n")
    write(root, "dependency-licenses.yml", "github.com/example/upstream:\n  spdx: Apache-2.0\n")
    (package,) = workspace.packages(root)
    return package


def tree(top: Path) -> dict[str, str]:
    return {
        path.relative_to(top).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(top.rglob("*"))
        if path.is_file()
    }


def pack(
    tmp: Path, run: Callable[[list[str], Path | str], None], version: str = VERSION
) -> list[str]:
    """Pack the one package into tmp/marketplace with `run` as `apm pack`; return the log."""
    package = make_workspace(tmp / "ws")
    logged: list[str] = []
    packer = pack_marketplace.Packer(
        root=tmp / "ws",
        plugins_dir=tmp / "marketplace" / "plugins",
        dep_map=pack_marketplace.gen_notices.read_license_map(tmp / "ws/dependency-licenses.yml"),
        scratch=tmp / "scratch",
        owners=harness_mcp.McpServerOwners({}),
        log=logged.append,
    )
    with (
        mock.patch.object(pack_marketplace, "install_reproducibly"),
        mock.patch.object(pack_marketplace, "audit_export"),
        mock.patch.object(pack_marketplace, "run", side_effect=run),
    ):
        built = packer.pack(package, version, "Development")
    pack_marketplace.swap_bundle(built, tmp / "marketplace" / "plugins" / BUNDLE)
    return logged


class GoldenBundleTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marketplace = tmp / "marketplace"
        self.logged = pack(tmp, fake_run)
        pack_marketplace.write_always_on_instructions(self.marketplace, [BUNDLE])

    def test_the_packed_bundle_matches_the_golden_tree(self) -> None:
        generated = tree(self.marketplace)
        if os.environ.get("LLMCTL_UPDATE_GOLDEN"):
            shutil.rmtree(GOLDEN, ignore_errors=True)
            for rel, text in generated.items():
                write(GOLDEN, rel, text)
        golden = tree(GOLDEN)
        self.assertEqual(sorted(generated), sorted(golden))
        for rel, text in generated.items():
            with self.subTest(file=rel):
                self.assertEqual(text, golden[rel])

    def test_the_strip_is_reported(self) -> None:
        stripped = "vendored/.github, vendored/.gitignore, vendored/CLAUDE.md, vendored/apm.yml"
        self.assertIn(f"       stripped 4 vendored path(s): {stripped}", self.logged)

    def test_the_bundle_lands_in_a_folder_without_its_version(self) -> None:
        self.assertEqual(sorted(p.name for p in (self.marketplace / "plugins").iterdir()), [BUNDLE])
        self.assertFalse(any(p.name.endswith(VERSION) for p in self.marketplace.rglob("*")))


class ShapeChangeTest(unittest.TestCase):
    def test_a_failed_replacement_leaves_the_live_bundle_as_it_was(self) -> None:
        def moved_manifest(args: list[str], cwd: Path | str) -> None:
            canned_run(NEXT)(args, cwd)
            bundle = Path(args[3]) / pack_marketplace.apm_output_name(NAME, NEXT)
            write(bundle, ".agent-plugin/plugin.json", (bundle / "plugin.json").read_text())
            (bundle / "plugin.json").unlink()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack(root, fake_run)
            live = tree(root / "marketplace" / "plugins")
            self.assertTrue(live[f"{BUNDLE}/.claude-plugin/plugin.json"])
            with self.assertRaises(pack_marketplace.PackError):
                pack(root, moved_manifest, version=NEXT)
            self.assertEqual(tree(root / "marketplace" / "plugins"), live)

    def test_a_changed_apm_layout_stops_the_pack_and_says_what_to_do(self) -> None:
        def moved_manifest(args: list[str], cwd: Path | str) -> None:
            fake_run(args, cwd)
            bundle = Path(args[3]) / APM_OUTPUT
            write(bundle, ".agent-plugin/plugin.json", (bundle / "plugin.json").read_text())
            (bundle / "plugin.json").unlink()

        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaises(pack_marketplace.PackError) as caught,
        ):
            pack(Path(tmp), moved_manifest)
        message = str(caught.exception)
        self.assertIn("no plugin.json at the bundle root", message)
        self.assertIn("unexpected .agent-plugin at the bundle root", message)
        self.assertIn("LLMCTL_UPDATE_GOLDEN=1", message)
