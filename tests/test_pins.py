"""A pin reads the same whether `dependencies.apm` writes it as a string or an object.

The object form exists for entries that carry more than a location, such as
`skills: ["*"]`, which keeps a Claude-format plugin's skills loose so `apm pack`
bundles them. The lockfiles gate, the packer and the updater must key it exactly
like the string form, or a pin moved in one would go unnoticed by the others.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

from llmctl import update
from llmctl.core import pins
from llmctl.core.errors import WorkspaceError

from .support import write

SHA = "523374dee72d67c7b2b5f858ea0094ffda49c3ac"
NEW = "0123456789abcdef0123456789abcdef01234567"
OTHER = "2ab958093e83e0ec752e6c1c5932da465bf23e0c"

MANIFEST = f"""\
name: p
dependencies:
  apm:
    # why this upstream
    - owner/skills/skills/one#{OTHER}
    - git: Blader/Humanizer
      ref: {SHA}
      skills: ["*"]
"""


class PinOfTest(unittest.TestCase):
    def test_object_form_keys_like_the_string_form(self) -> None:
        self.assertEqual(
            pins.pin_of({"git": "Blader/Humanizer", "ref": SHA, "skills": ["*"]}),
            pins.pin_of(f"blader/humanizer#{SHA}"),
        )

    def test_object_path_is_the_subpath(self) -> None:
        self.assertEqual(
            pins.pin_of({"git": "github.com/owner/repo", "path": "/skills/a/", "ref": SHA}),
            (("owner/repo", "skills/a"), SHA),
        )

    def test_forms_the_lockfile_cannot_be_keyed_against_are_refused(self) -> None:
        for dep in (
            {"path": "skills/a", "ref": SHA},
            {"git": "https://github.com/owner/repo.git", "ref": SHA},
            {"git": "git@github.com:owner/repo.git", "ref": SHA},
            42,
        ):
            with self.subTest(dep=dep), self.assertRaises(WorkspaceError):
                pins.pin_of(dep)


class RewritePinTest(unittest.TestCase):
    def test_object_ref_moves_and_everything_else_stays(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = write(Path(tmp), "apm.yml", MANIFEST)
            update.rewrite_pin(manifest, ("blader/humanizer", ""), NEW)
            text = manifest.read_text(encoding="utf-8")
        self.assertEqual(text, MANIFEST.replace(SHA, NEW))


class ParsePinTest(unittest.TestCase):
    def test_a_leading_host_is_dropped_and_the_subpath_kept(self) -> None:
        self.assertEqual(
            pins.parse_pin(f"github.com/Owner/Repo/skills/a#{SHA}"),
            (("owner/repo", "skills/a"), SHA),
        )

    def test_a_location_without_an_owner_and_repo_is_refused(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "not an owner/repo dependency"):
            pins.parse_pin(f"owner#{SHA}")

    def test_pins_of_keys_every_entry_of_the_manifest(self) -> None:
        manifest = YAML(typ="safe").load(MANIFEST)
        self.assertEqual(
            pins.pins_of(manifest),
            {
                ("owner/skills", "skills/one"): OTHER,
                ("blader/humanizer", ""): SHA,
            },
        )


class LockedOfTest(unittest.TestCase):
    def test_a_resolved_git_dependency_is_keyed_by_its_lowercased_location(self) -> None:
        lock = {
            "dependencies": [
                {"repo_url": "Owner/Repo", "resolved_commit": OTHER},
                {
                    "repo_url": "blader/humanizer",
                    "virtual_path": "skills/h",
                    "resolved_commit": SHA,
                },
            ]
        }
        self.assertEqual(
            pins.locked_of(lock),
            {("owner/repo", ""): OTHER, ("blader/humanizer", "skills/h"): SHA},
        )

    def test_local_entries_and_entries_without_a_location_are_not_locked_pins(self) -> None:
        lock = {
            "dependencies": [
                {"repo_url": "a/b", "source": "local", "resolved_commit": SHA},
                {"repo_url": "c/d", "local_path": "./d", "resolved_commit": SHA},
                {"resolved_commit": SHA},
            ]
        }
        self.assertEqual(pins.locked_of(lock), {})

    def test_no_lockfile_locks_nothing(self) -> None:
        self.assertEqual(pins.locked_of({}), {})


class DiffPinsTest(unittest.TestCase):
    def test_identical_pins_differ_in_nothing(self) -> None:
        self.assertEqual(pins.diff_pins({("a/b", ""): SHA}, {("a/b", ""): SHA}), [])

    def test_a_sha_differing_only_in_case_is_not_a_move(self) -> None:
        self.assertEqual(pins.diff_pins({("a/b", ""): SHA}, {("a/b", ""): SHA.upper()}), [])

    def test_a_key_only_on_one_side_is_gone_or_new(self) -> None:
        gone = pins.diff_pins({("owner/repo", "skills/a"): SHA}, {})
        new = pins.diff_pins({}, {("owner/repo", "skills/a"): SHA})
        self.assertEqual(gone, ["owner/repo/skills/a is gone"])
        self.assertEqual(new, ["owner/repo/skills/a appeared"])

    def test_a_moved_sha_is_shown_twelve_characters_each_side(self) -> None:
        problems = pins.diff_pins({("a/b", ""): SHA}, {("a/b", ""): NEW})
        self.assertEqual(problems, [f"a/b {SHA[:12]} -> {NEW[:12]}"])

    def test_the_wording_of_each_difference_is_the_callers(self) -> None:
        problems = pins.diff_pins(
            {("a/b", ""): SHA},
            {("a/b", ""): NEW},
            moved="%s pinned at %s but locked at %s",
        )
        self.assertEqual(problems, [f"a/b pinned at {SHA[:12]} but locked at {NEW[:12]}"])


class ReadLockTest(unittest.TestCase):
    def test_a_missing_lockfile_reads_as_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(pins.read_lock(Path(tmp) / "apm.lock.yaml"))

    def test_a_lockfile_reads_as_plain_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock = write(Path(tmp), "apm.lock.yaml", "dependencies:\n- repo_url: a/b\n")
            self.assertEqual(pins.read_lock(lock), {"dependencies": [{"repo_url": "a/b"}]})
