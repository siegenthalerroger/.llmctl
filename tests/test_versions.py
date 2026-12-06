"""Releases: which packages one includes, why, and the snapshot it reads them from."""

from __future__ import annotations

import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from llmctl import agent_render, pack_marketplace, release, release_notes, workspace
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


class _TaggedPackages(unittest.TestCase):
    """Package `a` has a restricted agent, `c` an unrestricted one, `b` declares servers.

    All three are tagged at one commit; the tests change `b` from there.
    """

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "packages/a/apm.yml", manifest("a"))
        write(self.root, "packages/a/.apm/agents/reviewer.agent.md", RESTRICTED_AGENT)
        write(self.root, "packages/b/apm.yml", manifest("b", "docs"))
        write(self.root, "packages/c/apm.yml", manifest("c"))
        write(self.root, "packages/c/.apm/agents/helper.agent.md", UNRESTRICTED_AGENT)
        write(self.root, "apm.marketplace.yml", "name: stable\nmarketplace: {}\n")
        commit_all(self.root, "2026-01-01T00:00:00Z")
        for name in ("a", "b", "c"):
            git(self.root, "tag", f"{name}@2026.1.1")

    def change_b(self, text: str) -> dict[str, versionlib.Plan]:
        write(self.root, "packages/b/apm.yml", text)
        git(self.root, "commit", "-qam", "feat(b): change b")
        return self.plans()

    def plans(self) -> dict[str, versionlib.Plan]:
        plans, _ = versionlib.plan(self.root, fetch=False)
        return {p.name: p for p in plans}


def changes(
    added: frozenset[tuple[str, str]] = frozenset(),
    removed: frozenset[tuple[str, str]] = frozenset(),
) -> versionlib.McpServerChanges:
    return versionlib.McpServerChanges(added=added, removed=removed)


class McpServerChangePlanTest(_TaggedPackages):
    """Each test commits a change to `b` alone."""

    def test_a_server_added_elsewhere_releases_the_restricted_agent(self) -> None:
        plans = self.change_b(manifest("b", "docs", "search"))
        self.assertEqual(sorted(plans), ["a", "b"])
        self.assertEqual(plans["a"].commits, [])
        self.assertFalse(plans["a"].forced)
        self.assertEqual(
            plans["a"].mcp_server_changes, changes(added=frozenset({("search", "b@stable")}))
        )
        self.assertIsNone(plans["b"].mcp_server_changes)
        self.assertIn("MCP servers changed", versionlib.line(plans["a"]))

    def test_a_server_removed_elsewhere_releases_it_too(self) -> None:
        plans = self.change_b(manifest("b"))
        self.assertEqual(
            plans["a"].mcp_server_changes, changes(removed=frozenset({("docs", "b@stable")}))
        )

    def test_a_marketplace_rename_releases_the_restricted_agent(self) -> None:
        # Only the plugin ID changes: a Codex role files `docs`'s policy under it.
        write(self.root, "apm.marketplace.yml", "name: renamed\nmarketplace: {}\n")
        git(self.root, "commit", "-qam", "chore: rename the marketplace")
        plans = self.plans()
        self.assertEqual(sorted(plans), ["a"])
        self.assertFalse(plans["a"].forced)
        self.assertEqual(
            plans["a"].mcp_server_changes,
            changes(
                added=frozenset({("docs", "b@renamed")}),
                removed=frozenset({("docs", "b@stable")}),
            ),
        )

    def test_json_carries_the_changes_as_data(self) -> None:
        releases = versionlib.as_json(list(self.change_b(manifest("b", "search")).values()), [])
        by_name = {release["name"]: release for release in releases["releases"]}
        self.assertEqual(
            by_name["a"]["mcp_server_changes"],
            {
                "added": [{"server": "search", "plugin": "b@stable"}],
                "removed": [{"server": "docs", "plugin": "b@stable"}],
            },
        )
        self.assertIsNone(by_name["b"]["mcp_server_changes"])

    def test_an_unchanged_server_list_releases_only_the_changed_package(self) -> None:
        plans = self.change_b(manifest("b", "docs") + "# a comment\n")
        self.assertEqual(sorted(plans), ["b"])

    def test_the_release_notes_say_why_a_package_without_commits_is_released(self) -> None:
        notes = release_notes.build(self.change_b(manifest("b", "docs", "search"))["a"])
        self.assertIn("Re-packed because the marketplace's MCP servers", notes)
        self.assertIn("`+search (b@stable)`", notes)


class TagPlanTest(_TaggedPackages):
    """The notes of a release already tagged give the reason `plan` would have given."""

    def setUp(self) -> None:
        super().setUp()
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        git(self.root, "commit", "-qam", "feat(b): add search")
        for name in ("a", "b", "c"):
            git(self.root, "tag", f"{name}@2026.1.2")

    def tag_plan(self, name: str) -> versionlib.Plan:
        package = next(p for p in workspace.packages(self.root, ref="HEAD") if p.name == name)
        return release.tag_plan(self.root, package, f"{name}@2026.1.2")

    def test_a_restricted_agent_was_released_for_the_server_change(self) -> None:
        plan = self.tag_plan("a")
        self.assertEqual(
            plan.mcp_server_changes, changes(added=frozenset({("search", "b@stable")}))
        )
        self.assertFalse(plan.forced)

    def test_an_unrestricted_package_was_forced_not_released_for_servers(self) -> None:
        plan = self.tag_plan("c")
        self.assertIsNone(plan.mcp_server_changes)
        self.assertTrue(plan.forced)
        self.assertNotIn("MCP servers", release_notes.build(plan, "o", "r"))

    def test_the_agents_are_read_at_the_tag(self) -> None:
        write(self.root, "packages/c/.apm/agents/helper.agent.md", RESTRICTED_AGENT)
        git(self.root, "commit", "-qam", "feat(c): restrict helper")
        self.assertIsNone(self.tag_plan("c").mcp_server_changes)

    def test_a_package_with_commits_has_no_server_reason(self) -> None:
        plan = self.tag_plan("b")
        self.assertEqual(len(plan.commits), 1)
        self.assertIsNone(plan.mcp_server_changes)
        self.assertFalse(plan.forced)


class DirtyCheckoutTest(_TaggedPackages):
    """A release exports HEAD, so uncommitted edits must not change what it plans or packs."""

    def test_an_uncommitted_unrestricted_agent_keeps_the_committed_one_released(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        git(self.root, "commit", "-qam", "feat(b): add search")
        write(self.root, "packages/a/.apm/agents/reviewer.agent.md", UNRESTRICTED_AGENT)
        self.assertEqual(sorted(self.plans()), ["a", "b"])

    def test_an_uncommitted_restricted_agent_adds_no_release(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        git(self.root, "commit", "-qam", "feat(b): add search")
        write(self.root, "packages/c/.apm/agents/helper.agent.md", RESTRICTED_AGENT)
        self.assertEqual(sorted(self.plans()), ["a", "b"])

    def test_an_uncommitted_server_releases_nothing(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        self.assertEqual(self.plans(), {})

    def test_an_uncommitted_marketplace_rename_releases_nothing(self) -> None:
        write(self.root, "apm.marketplace.yml", "name: renamed\nmarketplace: {}\n")
        self.assertEqual(self.plans(), {})

    def pack_inputs(self, source: pack_marketplace.PackSource) -> pack_marketplace.PackInputs:
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with pack_marketplace.pack_root(self.root, source, scratch) as root:
            inputs = pack_marketplace.read_pack_inputs(root, Path("marketplace"))
        self.assertFalse((scratch / pack_marketplace.SNAPSHOT_DIR).exists())
        return inputs

    def test_the_release_packs_the_committed_server_owners(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        self.assertEqual(self.pack_inputs("HEAD").plugin_id_by_server, {"docs": "b@stable"})
        self.assertEqual(
            self.pack_inputs("worktree").plugin_id_by_server,
            {"docs": "b@stable", "search": "b@stable"},
        )

    def test_a_dirty_catalogue_name_does_not_reach_a_released_policy_key(self) -> None:
        write(self.root, "apm.marketplace.yml", "name: local\nmarketplace: {}\n")
        denies_docs = agent_render.Agent.from_meta(
            {"name": "R", "description": "d", "disallowedTools": "mcp__docs"},
            stem="r",
            body="Body.\n",
        )
        for source, plugin in (("HEAD", "b@stable"), ("worktree", "b@local")):
            with self.subTest(source=source):
                inputs = self.pack_inputs(source)
                role = agent_render.render_codex(
                    denies_docs, plugin_id_by_server=inputs.plugin_id_by_server
                )
                self.assertEqual(list(tomllib.loads(role.text)["plugins"]), [plugin])
                marketplace = Path(self.enterContext(tempfile.TemporaryDirectory()))
                pack_marketplace.emit_catalogue(inputs.catalogue, marketplace, [], {})
                emitted = workspace.read_yaml(marketplace / "apm.yml")
                self.assertEqual(emitted["name"], plugin.partition("@")[2])

    def test_an_uncommitted_package_is_not_versioned_by_a_release(self) -> None:
        write(self.root, "packages/d/apm.yml", manifest("d"))
        self.assertEqual(
            pack_marketplace.version_map(self.root, [], source="HEAD"),
            {"a": "2026.1.1", "b": "2026.1.1", "c": "2026.1.1"},
        )
        with self.assertRaisesRegex(pack_marketplace.PackError, "d has never been released"):
            pack_marketplace.version_map(self.root, [], source="worktree")

    def test_files_at_matches_one_segment_per_wildcard(self) -> None:
        write(self.root, "packages/a/nested/apm.yml", manifest("nested"))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "chore: nest")
        self.assertEqual(
            list(workspace.files_at(self.root, "HEAD", "packages/*/apm.yml")),
            ["packages/a/apm.yml", "packages/b/apm.yml", "packages/c/apm.yml"],
        )

    def test_files_at_reads_a_path_git_would_quote(self) -> None:
        write(self.root, "packages/a/.apm/agents/ré view.agent.md", "café\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "chore: add an agent")
        found = workspace.files_at(self.root, "HEAD", "packages/a/.apm/agents/*.md")
        self.assertEqual(found["packages/a/.apm/agents/ré view.agent.md"], "café\n")


if __name__ == "__main__":
    unittest.main()
