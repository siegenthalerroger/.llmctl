"""What baseline's always-on SessionStart hook adds to a session, per route."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .support import write

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "packages/baseline/.apm/hooks/scripts/always-on-instructions.py"
)
ALWAYS_ON = "---\nname: Style\ndescription: Style.\n---\n\nBe brief.\n"
SCOPED = (
    "---\n"
    'description: "Loads the docs skill before any edit. Applies when editing Markdown."\n'
    'applyTo: "**/*.md"\n'
    "---\n\nLong conventions body.\n"
)


class AlwaysOnHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "instructions/style.instructions.md", ALWAYS_ON)
        write(self.root, "instructions/docs.instructions.md", SCOPED)

    def run_hook(
        self, *, plugin: bool, payload: dict | None = None, harness: str | None = None
    ) -> str:
        env = {
            k: v for k, v in os.environ.items() if k not in ("PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT")
        }
        env.pop("LLMCTL_HARNESS", None)
        if plugin:
            env["CLAUDE_PLUGIN_ROOT"] = str(self.root)
        if harness:
            env["LLMCTL_HARNESS"] = harness
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                str(self.root / "instructions/style.instructions.md"),
                str(self.root / "instructions/docs.instructions.md"),
            ],
            input=json.dumps(payload or {"hook_event_name": "SessionStart"}),
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        output = json.loads(result.stdout)
        return output["hookSpecificOutput"]["additionalContext"]

    def test_a_plugin_session_gets_the_bodies_and_an_index_of_scoped_files(self) -> None:
        context = self.run_hook(plugin=True)
        self.assertTrue(context.startswith("Be brief.\n\nPath-scoped instructions"))
        self.assertIn(
            "- Loads the docs skill before any edit. Applies when editing Markdown.", context
        )
        self.assertNotIn("Long conventions body.", context)

    def test_pi_gets_only_the_index_since_its_extension_injects_the_bodies(self) -> None:
        context = self.run_hook(plugin=True, harness="pi")
        self.assertTrue(context.startswith("Path-scoped instructions"))
        self.assertNotIn("Be brief.", context)
        self.assertEqual(context.count("- Loads the docs skill"), 1)

    def test_apm_install_leaves_scoped_files_to_the_harness(self) -> None:
        self.assertEqual(self.run_hook(plugin=False), "Be brief.")


if __name__ == "__main__":
    unittest.main()
