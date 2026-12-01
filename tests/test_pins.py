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

from llmctl import update, workspace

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
            workspace.pin_of({"git": "Blader/Humanizer", "ref": SHA, "skills": ["*"]}),
            workspace.pin_of(f"blader/humanizer#{SHA}"),
        )

    def test_object_path_is_the_subpath(self) -> None:
        self.assertEqual(
            workspace.pin_of({"git": "github.com/owner/repo", "path": "/skills/a/", "ref": SHA}),
            (("owner/repo", "skills/a"), SHA),
        )

    def test_forms_the_lockfile_cannot_be_keyed_against_are_refused(self) -> None:
        for dep in (
            {"path": "skills/a", "ref": SHA},
            {"git": "https://github.com/owner/repo.git", "ref": SHA},
            {"git": "git@github.com:owner/repo.git", "ref": SHA},
            42,
        ):
            with self.subTest(dep=dep), self.assertRaises(workspace.WorkspaceError):
                workspace.pin_of(dep)


class RewritePinTest(unittest.TestCase):
    def test_object_ref_moves_and_everything_else_stays(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = write(Path(tmp), "apm.yml", MANIFEST)
            update.rewrite_pin(manifest, ("blader/humanizer", ""), NEW)
            text = manifest.read_text(encoding="utf-8")
        self.assertEqual(text, MANIFEST.replace(SHA, NEW))


if __name__ == "__main__":
    unittest.main()
