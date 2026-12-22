"""The PostToolUse hooks: ruff-format (python) and mermaid-check (baseline)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.hook_support import ROOT, run

UNFORMATTED = "x = {  'a':1 }\n"
FORMATTED = 'x = {"a": 1}\n'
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


@unittest.skipUnless(shutil.which("ruff"), "ruff is not on PATH")
class RuffFormatTest(TempDir):
    def project(self, config: str) -> Path:
        (self.dir / "pyproject.toml").write_text(config, encoding="utf-8")
        source = self.dir / "pkg" / "mod.py"
        source.parent.mkdir()
        source.write_text(UNFORMATTED, encoding="utf-8")
        return source

    def hook(self, payload: dict, env: dict[str, str] | None = None):
        return run("python", "ruff-format.py", payload, env)

    def test_formats_in_a_ruff_project_and_stays_quiet(self) -> None:
        source = self.project("[tool.ruff]\nline-length = 100\n")
        done = self.hook(edit(source))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(source.read_text(encoding="utf-8"), FORMATTED)

    def test_reads_codex_and_copilot_shapes(self) -> None:
        source = self.project("[tool.ruff]\n")
        patch = "*** Begin Patch\n*** Update File: pkg/mod.py\n@@\n+x\n*** End Patch"
        self.hook(
            {"tool_name": "apply_patch", "cwd": str(self.dir), "tool_input": {"command": patch}}
        )
        self.assertEqual(source.read_text(encoding="utf-8"), FORMATTED)
        source.write_text(UNFORMATTED, encoding="utf-8")
        self.hook({"toolName": "edit", "toolArgs": json.dumps({"path": str(source)})})
        self.assertEqual(source.read_text(encoding="utf-8"), FORMATTED)

    def test_leaves_a_project_without_ruff_alone(self) -> None:
        source = self.project("[project]\nname = 'x'\n")
        self.assertEqual(self.hook(edit(source)).stdout, "")
        self.assertEqual(source.read_text(encoding="utf-8"), UNFORMATTED)

    def test_silent_no_op_without_a_ruff_binary(self) -> None:
        source = self.project("[tool.ruff]\n")
        empty = self.dir / "empty-path"
        empty.mkdir()
        done = self.hook(edit(source), env={"PATH": str(empty)})
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(source.read_text(encoding="utf-8"), UNFORMATTED)

    def test_reports_a_syntax_error_without_blocking(self) -> None:
        source = self.project("[tool.ruff]\n")
        source.write_text("def f(:\n", encoding="utf-8")
        done = self.hook(edit(source))
        self.assertEqual(done.returncode, 0)
        answer = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertIn("ruff could not format", answer["additionalContext"])
        self.assertIn("Failed to parse", answer["additionalContext"])

    def test_leaves_a_file_the_project_excludes_alone(self) -> None:
        source = self.project('[tool.ruff]\nextend-exclude = ["pkg"]\n')
        done = self.hook(edit(source))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(source.read_text(encoding="utf-8"), UNFORMATTED)

    def test_switch_off(self) -> None:
        source = self.project("[tool.ruff]\n")
        self.hook(edit(source), env={"LLMCTL_HOOKS_OFF": "ruff-format"})
        self.assertEqual(source.read_text(encoding="utf-8"), UNFORMATTED)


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

    def test_switch_off(self) -> None:
        path = self.doc("```mermaid\nflowchrt TD\n```")
        self.assertEqual(self.hook(path, env={"LLMCTL_HOOKS_OFF": "all"}).stdout, "")
