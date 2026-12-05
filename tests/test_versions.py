"""Release planning: which packages a release includes, and why."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from llmctl import release_notes
from llmctl import versions as versionlib

from .support import commit_all, write

# A denylist-only agent: its Copilot copy lists every server any package declares.
RESTRICTED_AGENT = """\
---
name: Reviewer
description: "Reviews."
disallowedTools: Edit, Write
---

Body.
"""

UNRESTRICTED_AGENT = """\
---
name: Helper
description: "Helps."
---

Body.
"""


def manifest(name: str, *servers: str) -> str:
    mcp = "".join(f"\n    - name: {server}" for server in servers)
    return f"name: {name}\nversion: 0.0.0\ndependencies:\n  mcp:{mcp or ' []'}\n"


def git(root: Path, *args: str) -> None:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    subprocess.run(
        ["git", *identity, "-c", "commit.gpgsign=false", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


class ServerInventoryPlanTest(unittest.TestCase):
    """Package `a` has a restricted agent, `c` an unrestricted one, `b` declares servers.

    All three are tagged; each test then commits to `b` alone.
    """

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "packages/a/apm.yml", manifest("a"))
        write(self.root, "packages/a/.apm/agents/reviewer.agent.md", RESTRICTED_AGENT)
        write(self.root, "packages/b/apm.yml", manifest("b", "docs"))
        write(self.root, "packages/c/apm.yml", manifest("c"))
        write(self.root, "packages/c/.apm/agents/helper.agent.md", UNRESTRICTED_AGENT)
        commit_all(self.root, "2026-01-01T00:00:00Z")
        for name in ("a", "b", "c"):
            git(self.root, "tag", f"{name}@2026.1.1")

    def change_b(self, text: str) -> dict[str, versionlib.Plan]:
        write(self.root, "packages/b/apm.yml", text)
        git(self.root, "commit", "-qam", "feat(b): change b")
        plans, _ = versionlib.plan(self.root, fetch=False)
        return {p.name: p for p in plans}

    def test_a_server_added_elsewhere_releases_the_restricted_agent(self) -> None:
        plans = self.change_b(manifest("b", "docs", "search"))
        self.assertEqual(sorted(plans), ["a", "b"])
        self.assertEqual(plans["a"].commits, [])
        self.assertFalse(plans["a"].forced)
        self.assertEqual(plans["a"].servers_changed, ("+search (b)",))
        self.assertEqual(plans["b"].servers_changed, ())
        self.assertIn("MCP servers changed", versionlib.line(plans["a"]))

    def test_a_server_removed_elsewhere_releases_it_too(self) -> None:
        plans = self.change_b(manifest("b"))
        self.assertEqual(plans["a"].servers_changed, ("-docs (b)",))

    def test_an_unchanged_inventory_releases_only_the_changed_package(self) -> None:
        plans = self.change_b(manifest("b", "docs") + "# a comment\n")
        self.assertEqual(sorted(plans), ["b"])

    def test_the_release_notes_say_why_a_package_without_commits_is_released(self) -> None:
        notes = release_notes.build(self.change_b(manifest("b", "docs", "search"))["a"])
        self.assertIn("Re-packed because the marketplace's MCP servers changed", notes)
        self.assertIn("`+search (b)`", notes)


if __name__ == "__main__":
    unittest.main()
