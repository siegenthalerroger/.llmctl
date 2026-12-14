"""Reading files as committed at a git ref, the way the release planner does."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from llmctl import workspace

from .support import commit_all, write


class FilesAtTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def commit(self, files: dict[str, str | bytes]) -> None:
        for rel, content in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                write(self.root, rel, content)
        commit_all(self.root, "2026-01-01T00:00:00Z")

    def test_a_wildcard_matches_one_segment(self) -> None:
        self.commit({"packages/a/apm.yml": "", "packages/a/nested/apm.yml": ""})
        self.assertEqual(
            list(workspace.files_at(self.root, "HEAD", "packages/*/apm.yml")),
            ["packages/a/apm.yml"],
        )

    def test_a_path_git_would_quote_is_read(self) -> None:
        self.commit({"packages/a/.apm/agents/ré view.agent.md": "café\n"})
        found = workspace.files_at(self.root, "HEAD", "packages/a/.apm/agents/*.md")
        self.assertEqual(found, {"packages/a/.apm/agents/ré view.agent.md": "café\n"})

    def test_the_text_comes_back_exactly_crlf_included(self) -> None:
        self.commit({"a.md": b"a\r\nb: caf\xc3\xa9\r\n"})
        self.assertEqual(
            workspace.files_at(self.root, "HEAD", "a.md"), {"a.md": "a\r\nb: café\r\n"}
        )

    def test_the_text_is_read_as_utf8_whatever_the_locale(self) -> None:
        self.commit({"a.md": "café\n"})
        script = (
            "import sys; from llmctl import workspace; "
            "sys.stdout.buffer.write(workspace.files_at(sys.argv[1], 'HEAD', 'a.md')['a.md']"
            ".encode('utf-8'))"
        )
        env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0"}
        result = subprocess.run(
            [sys.executable, "-c", script, str(self.root)], env=env, capture_output=True, check=True
        )
        self.assertEqual(result.stdout.decode("utf-8"), "café\n")

    def test_the_order_is_the_worktree_walk_order(self) -> None:
        # `a-b/` sorts before `a/` as a string ('-' < '/'), but after it by segment.
        self.commit({"packages/a/apm.yml": "name: a\n", "packages/a-b/apm.yml": "name: a-b\n"})
        committed = [p.directory for p in workspace.packages(self.root, ref="HEAD")]
        self.assertEqual(committed, ["a", "a-b"])
        self.assertEqual(committed, [p.directory for p in workspace.packages(self.root)])


if __name__ == "__main__":
    unittest.main()
