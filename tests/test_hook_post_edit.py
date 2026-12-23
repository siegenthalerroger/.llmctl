"""The PostToolUse hook mermaid-check (baseline)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.hook_support import ROOT, run

CHECKER = (
    ROOT / "packages/baseline/.apm/skills/authoring-mermaid-diagrams/scripts/check-mermaid.mjs"
)


def edit(path: Path) -> dict:
    return {
        "hook_event_name": "PostToolUse",
        "tool_name": "Edit",
        "tool_input": {"file_path": str(path)},
    }


class TempDir(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / ".git").mkdir()


@unittest.skipUnless(shutil.which("node"), "node is not on PATH")
class MermaidCheckTest(TempDir):
    def hook(self, path: Path, *, native_cli: bool = False, env: dict[str, str] | None = None):
        payload = (
            {"toolName": "edit", "toolArgs": json.dumps({"path": str(path)})}
            if native_cli
            else edit(path)
        )
        return run("baseline", "mermaid-check.py", payload, env, args=(str(CHECKER),))

    def doc(self, body: str, name: str = "doc.md") -> Path:
        path = self.dir / name
        path.write_text(f"# Title\n\n{body}\n", encoding="utf-8")
        return path

    def test_reports_an_error_as_feedback(self) -> None:
        path = self.doc("```mermaid\nflowchrt TD\n  A-->B\n```")
        answer = json.loads(self.hook(path).stdout)
        self.assertEqual(answer["decision"], "block")
        self.assertIn("flowchrt", answer["reason"])
        copilot = json.loads(self.hook(path, native_cli=True).stdout)
        self.assertIn("flowchrt", copilot["additionalContext"])

    def test_quiet_on_clean_diagrams_and_other_files(self) -> None:
        for path in (
            self.doc("```mermaid\nflowchart TD\n  accTitle: t\n  A-->B\n```"),
            self.doc("No diagram here."),
            self.doc("```mermaid\nflowchrt\n```", name="notes.txt"),
        ):
            with self.subTest(path=path.name):
                done = self.hook(path)
                self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_reads_the_codex_patch_shape(self) -> None:
        path = self.doc("```mermaid\nflowchrt TD\n```", name="patched.md")
        patch = f"*** Begin Patch\n*** Update File: {path.name}\n@@\n+x\n*** End Patch"
        done = run(
            "baseline",
            "mermaid-check.py",
            {"tool_name": "apply_patch", "cwd": str(self.dir), "tool_input": {"command": patch}},
            args=(str(CHECKER),),
        )
        self.assertIn("flowchrt", json.loads(done.stdout)["reason"])

    def test_silent_no_op_without_a_node_binary(self) -> None:
        path = self.doc("```mermaid\nflowchrt TD\n```")
        empty = self.dir / "empty-path"
        empty.mkdir()
        done = run(
            "baseline", "mermaid-check.py", edit(path), {"PATH": str(empty)}, args=(str(CHECKER),)
        )
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_switch_off(self) -> None:
        path = self.doc("```mermaid\nflowchrt TD\n```")
        for name in ("all", "mermaid-check"):
            with self.subTest(switch=name):
                self.assertEqual(self.hook(path, env={"LLMCTL_HOOKS_OFF": name}).stdout, "")
