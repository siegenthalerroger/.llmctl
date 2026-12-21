"""Every program the tooling starts goes through `llmctl.proc`.

One home means one answer to how output is decoded and what a failed command
returns; a second `subprocess.run` elsewhere is where the two drift apart.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from llmctl import proc

SOURCES = Path(proc.__file__).parent


def imports_subprocess(source: str) -> bool:
    return any(
        (isinstance(node, ast.Import) and any(alias.name == "subprocess" for alias in node.names))
        or (isinstance(node, ast.ImportFrom) and node.module == "subprocess")
        for node in ast.walk(ast.parse(source))
    )


class OneHomeForSubprocess(unittest.TestCase):
    def test_only_proc_imports_subprocess(self) -> None:
        offenders = sorted(
            path.name
            for path in SOURCES.glob("*.py")
            if path.name != "proc.py" and imports_subprocess(path.read_text(encoding="utf-8"))
        )
        self.assertEqual(offenders, [], "start the program through llmctl.proc instead")


class RunText(unittest.TestCase):
    def test_a_failing_command_returns_its_exit_code_and_output(self) -> None:
        result = proc.run_text(["git", "no-such-subcommand"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no-such-subcommand", result.stderr)
