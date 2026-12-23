"""Releases: which packages one includes, why, and the snapshot it reads them from."""

from __future__ import annotations

import subprocess
import tempfile
import tomllib
import unittest
from collections.abc import Sequence
from pathlib import Path

from llmctl import pack_marketplace
from llmctl.agents import render as agent_render
from llmctl.agents import source as agent_source
from llmctl.core import workspace, yaml_io
from llmctl.core.errors import WorkspaceError
from llmctl.harness import layout as harness_layout
from llmctl.harness.inputs import ServerPlugin
from llmctl.pack import export as pack_export
from llmctl.pack import marketplace as pack_marketplace_tree
from llmctl.pack import run as pack_run
from llmctl.releases import notes as release_notes
from llmctl.releases import plan as release_plan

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


def release_tag(root: Path, name: str, version: str, *, layout: int | None = None) -> None:
    """Tag `name@version` as a release does, recording `layout` (default: the current one)."""
    message = release_plan.tag_message(name, version)
    if layout is not None:
        message = message.replace(
            f"{release_plan.LAYOUT_TRAILER}: {harness_layout.LAYOUT}",
            f"{release_plan.LAYOUT_TRAILER}: {layout}",
        )
    git(root, "tag", "-a", f"{name}@{version}", "-m", message)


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
            release_tag(self.root, name, "2026.1.1")

    def change_b(self, text: str) -> dict[str, release_plan.Plan]:
        write(self.root, "packages/b/apm.yml", text)
        git(self.root, "commit", "-qam", "feat(b): change b")
        return self.plans()

    def plans(
        self, *, ref: str | None = "HEAD", only: Sequence[str] = (), force: bool = False
    ) -> dict[str, release_plan.Plan]:
        plans, _ = release_plan.plan(self.root, ref=ref, only=only, force=force, fetch=False)
        return {p.name: p for p in plans}


def changes(
    added: frozenset[ServerPlugin] = frozenset(),
    removed: frozenset[ServerPlugin] = frozenset(),
) -> release_plan.McpServerChanges:
    return release_plan.McpServerChanges(added=added, removed=removed)


SEARCH = ServerPlugin("search", "b@stable")
DOCS = ServerPlugin("docs", "b@stable")


class McpServerChangePlanTest(_TaggedPackages):
    """Each test commits a change to the servers or to the catalogue, and nothing else."""

    def test_a_server_added_elsewhere_releases_the_restricted_agent(self) -> None:
        plans = self.change_b(manifest("b", "docs", "search"))
        self.assertEqual(sorted(plans), ["a", "b"])
        self.assertEqual(plans["a"].commits, ())
        self.assertEqual(plans["a"].reason, changes(added=frozenset({SEARCH})))
        self.assertIsInstance(plans["b"].reason, release_plan.Commits)
        self.assertIn("MCP servers changed", release_plan.line(plans["a"]))

    def test_a_server_removed_elsewhere_releases_it_too(self) -> None:
        plans = self.change_b(manifest("b"))
        self.assertEqual(plans["a"].reason, changes(removed=frozenset({DOCS})))

    def test_a_marketplace_rename_releases_the_restricted_agent(self) -> None:
        # Only the plugin ID changes: a Codex role files `docs`'s policy under it.
        write(self.root, "apm.marketplace.yml", "name: renamed\nmarketplace: {}\n")
        git(self.root, "commit", "-qam", "chore: rename the marketplace")
        plans = self.plans()
        self.assertEqual(sorted(plans), ["a"])
        self.assertEqual(
            plans["a"].reason,
            changes(
                added=frozenset({ServerPlugin("docs", "b@renamed")}), removed=frozenset({DOCS})
            ),
        )

    def test_json_carries_the_changes_as_data(self) -> None:
        releases = release_plan.as_json(list(self.change_b(manifest("b", "search")).values()), [])
        by_name = {release["name"]: release for release in releases["releases"]}
        self.assertEqual(
            by_name["a"]["mcp_server_changes"],
            {
                "added": [{"server": "search", "plugin_id": "b@stable"}],
                "removed": [{"server": "docs", "plugin_id": "b@stable"}],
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
        self.assertNotIn("Commits in", notes)
        self.assertTrue(notes.startswith("No commits in `packages/a` since a@2026.1.1."))

    def test_force_with_a_server_change_gives_the_server_change_as_the_reason(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        git(self.root, "commit", "-qam", "feat(b): add search")
        plans = self.plans(only=["a"], force=True)
        # --force did not decide it: the package would be released without it.
        self.assertEqual(plans["a"].reason, changes(added=frozenset({SEARCH})))

    def test_force_alone_is_the_reason_when_nothing_else_is(self) -> None:
        plans = self.plans(only=["c"], force=True)
        self.assertIsInstance(plans["c"].reason, release_plan.Forced)
        self.assertIn("(forced since c@2026.1.1)", release_plan.line(plans["c"]))

    def test_a_package_never_released_is_planned_from_its_first_commit(self) -> None:
        write(self.root, "packages/d/apm.yml", manifest("d"))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "feat(d): add d")
        plan = self.plans()["d"]
        self.assertIsNone(plan.previous)
        self.assertEqual(len(plan.commits), 1)
        self.assertIn("unreleased ->", release_plan.line(plan))
        self.assertIn("since the start of the package", release_notes.build(plan))

    def test_a_catalogue_without_a_name_is_refused(self) -> None:
        write(self.root, "apm.marketplace.yml", "marketplace: {}\n")
        git(self.root, "commit", "-qam", "chore: drop the name")
        with self.assertRaisesRegex(WorkspaceError, "has no `name`"):
            self.plans()


class TagPlanTest(_TaggedPackages):
    """The notes of a release already tagged give the reason `plan` would have given."""

    def setUp(self) -> None:
        super().setUp()
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        git(self.root, "commit", "-qam", "feat(b): add search")
        for name in ("a", "b", "c"):
            release_tag(self.root, name, "2026.1.2")

    def tag_plan(self, name: str) -> release_plan.Plan:
        package = next(p for p in workspace.packages(self.root, ref="HEAD") if p.name == name)
        return release_notes.tag_plan(self.root, package, f"{name}@2026.1.2")

    def test_a_restricted_agent_was_released_for_the_server_change(self) -> None:
        plan = self.tag_plan("a")
        self.assertEqual(plan.reason, changes(added=frozenset({SEARCH})))

    def test_an_unrestricted_package_was_forced_not_released_for_servers(self) -> None:
        plan = self.tag_plan("c")
        self.assertIsInstance(plan.reason, release_plan.Forced)
        self.assertNotIn("MCP servers", release_notes.build(plan, "o", "r"))

    def test_the_agents_are_read_at_the_tag(self) -> None:
        write(self.root, "packages/c/.apm/agents/helper.agent.md", RESTRICTED_AGENT)
        git(self.root, "commit", "-qam", "feat(c): restrict helper")
        self.assertIsInstance(self.tag_plan("c").reason, release_plan.Forced)

    def test_a_package_with_commits_has_no_server_reason(self) -> None:
        plan = self.tag_plan("b")
        self.assertEqual(len(plan.commits), 1)
        self.assertIsInstance(plan.reason, release_plan.Commits)


class DirtyCheckoutTest(_TaggedPackages):
    """A release reads HEAD and a local pack the worktree, for the plan and the pack alike."""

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

    def test_a_local_pack_plans_from_the_worktree_it_packs(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        plans = self.plans(ref=None)
        # `b` has no commit, but `a`'s copies name the server the worktree adds.
        self.assertEqual(sorted(plans), ["a"])
        self.assertEqual(plans["a"].reason, changes(added=frozenset({SEARCH})))

    def test_an_uncommitted_marketplace_rename_releases_nothing(self) -> None:
        write(self.root, "apm.marketplace.yml", "name: renamed\nmarketplace: {}\n")
        self.assertEqual(self.plans(), {})

    def pack_inputs(self, source: pack_export.PackSource) -> pack_marketplace.PackInputs:
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with pack_export.pack_root(self.root, source, scratch) as root:
            inputs = pack_marketplace.read_pack_inputs(root)
        self.assertFalse((scratch / pack_export.SNAPSHOT_DIR).exists())
        return inputs

    def test_the_release_packs_the_committed_server_owners(self) -> None:
        write(self.root, "packages/b/apm.yml", manifest("b", "docs", "search"))
        self.assertEqual(self.pack_inputs("HEAD").owners.plugin_id_by_server, {"docs": "b@stable"})
        self.assertEqual(
            self.pack_inputs("worktree").owners.plugin_id_by_server,
            {"docs": "b@stable", "search": "b@stable"},
        )

    def test_a_dirty_catalogue_name_does_not_reach_a_released_policy_key(self) -> None:
        write(self.root, "apm.marketplace.yml", "name: local\nmarketplace: {}\n")
        denies_docs = agent_source.Agent.from_meta(
            {"name": "R", "description": "d", "disallowedTools": "mcp__docs"},
            stem="r",
            body="Body.\n",
        )
        for source, plugin in (("HEAD", "b@stable"), ("worktree", "b@local")):
            with self.subTest(source=source):
                owners = self.pack_inputs(source).owners
                role = agent_render.render_codex(
                    denies_docs, plugin_id_by_server=owners.plugin_id_by_server
                )
                self.assertEqual(list(tomllib.loads(role.text)["plugins"]), [plugin])

    def test_a_dirty_catalogue_name_does_not_reach_the_released_catalogue(self) -> None:
        write(self.root, "apm.marketplace.yml", "name: local\nmarketplace: {}\n")
        for source, name in (("HEAD", "stable"), ("worktree", "local")):
            with self.subTest(source=source):
                inputs = self.pack_inputs(source)
                marketplace = Path(self.enterContext(tempfile.TemporaryDirectory()))
                pack_marketplace_tree.emit_catalogue(inputs.catalogue, marketplace, [], {})
                emitted = yaml_io.read_yaml(marketplace / "apm.yml")
                self.assertEqual(emitted["name"], name)

    def test_an_uncommitted_package_is_not_versioned_by_a_release(self) -> None:
        write(self.root, "packages/d/apm.yml", manifest("d"))
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with pack_export.pack_root(self.root, "HEAD", scratch) as root:
            self.assertEqual(
                pack_marketplace.version_map(self.root, root, []),
                {"a": "2026.1.1", "b": "2026.1.1", "c": "2026.1.1"},
            )
        with (
            pack_export.pack_root(self.root, "worktree", scratch) as root,
            self.assertRaisesRegex(pack_run.PackError, "d has never been released"),
        ):
            pack_marketplace.version_map(self.root, root, [])


class LayoutChangePlanTest(_TaggedPackages):
    """A package whose last tag records an older packer layout is released again."""

    def retag(self, name: str, *, layout: int | None) -> None:
        git(self.root, "tag", "-d", f"{name}@2026.1.1")
        if layout is None:
            git(self.root, "tag", f"{name}@2026.1.1")  # lightweight: no annotation at all
        else:
            release_tag(self.root, name, "2026.1.1", layout=layout)

    def test_a_tag_with_the_current_layout_releases_nothing(self) -> None:
        self.assertEqual(self.plans(), {})

    def test_an_older_layout_releases_the_package_with_no_commits(self) -> None:
        self.retag("c", layout=harness_layout.LAYOUT - 1)
        plans = self.plans()
        self.assertEqual(set(plans), {"c"})
        self.assertEqual(
            plans["c"].reason,
            release_plan.LayoutChange(
                previous=harness_layout.LAYOUT - 1, current=harness_layout.LAYOUT
            ),
        )

    def test_a_tag_without_a_layout_counts_as_layout_zero(self) -> None:
        self.retag("c", layout=None)
        self.assertEqual(release_plan.layout_of(self.root, "c@2026.1.1"), 0)
        self.assertIsInstance(self.plans()["c"].reason, release_plan.LayoutChange)

    def test_commits_outrank_a_layout_change(self) -> None:
        self.retag("b", layout=0)
        plans = self.change_b(manifest("b", "docs", "other"))
        self.assertIsInstance(plans["b"].reason, release_plan.Commits)

    def test_a_partial_release_plans_every_package_an_old_layout_moves(self) -> None:
        self.retag("a", layout=harness_layout.LAYOUT - 1)
        self.retag("c", layout=harness_layout.LAYOUT - 1)
        plans = self.plans(only=["a"])
        self.assertEqual(set(plans), {"a", "c"})
        self.assertEqual(plans["c"].previous, "c@2026.1.1")
        self.assertNotEqual(plans["c"].next, "2026.1.1")
        self.assertEqual(plans["c"].layout, plans["a"].layout)

    def test_a_partial_release_leaves_out_a_package_the_layout_does_not_move(self) -> None:
        self.retag("a", layout=harness_layout.LAYOUT - 1)
        self.assertEqual(set(self.plans(only=["a"])), {"a"})

    def test_a_partial_release_still_releases_an_unselected_package_with_commits(self) -> None:
        self.retag("a", layout=harness_layout.LAYOUT - 1)
        self.retag("c", layout=harness_layout.LAYOUT - 1)
        write(self.root, "packages/c/apm.yml", manifest("c", "search"))
        git(self.root, "commit", "-qam", "feat(c): add a server")
        plans = self.plans(only=["a"])
        self.assertIsInstance(plans["c"].reason, release_plan.Commits)
        self.assertEqual(
            plans["c"].layout,
            release_plan.LayoutChange(
                previous=harness_layout.LAYOUT - 1, current=harness_layout.LAYOUT
            ),
        )

    def test_a_release_with_commits_still_carries_the_layout_change(self) -> None:
        self.retag("b", layout=harness_layout.LAYOUT - 1)
        plans = self.change_b(manifest("b", "docs", "other"))
        self.assertIsInstance(plans["b"].reason, release_plan.Commits)
        self.assertEqual(plans["b"].layout.previous, harness_layout.LAYOUT - 1)

    def test_a_release_tag_records_the_current_layout(self) -> None:
        self.assertEqual(release_plan.layout_of(self.root, "a@2026.1.1"), harness_layout.LAYOUT)

    def test_the_notes_say_nothing_but_the_layout_changed(self) -> None:
        self.retag("c", layout=0)
        text = release_notes.reason_paragraph(self.plans()["c"])
        self.assertIn(f"packer layout {harness_layout.LAYOUT} (it was 0)", text)
        self.assertIn("did not change", text)

    def test_a_tag_cut_for_a_layout_change_reads_back_as_one(self) -> None:
        self.retag("c", layout=0)
        release_tag(self.root, "c", "2026.1.2")
        package = next(p for p in workspace.packages(self.root, ref="HEAD") if p.name == "c")
        plan = release_notes.tag_plan(self.root, package, "c@2026.1.2")
        self.assertEqual(
            plan.reason, release_plan.LayoutChange(previous=0, current=harness_layout.LAYOUT)
        )


class CheckForcedTest(_TaggedPackages):
    """A forced version is a fresh CalVer that sorts above the tag the next run measures from."""

    def test_a_version_that_is_not_calver_is_refused(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "is not YYYY.M.N"):
            release_plan.check_forced(self.root, "a", "a@2026.1.1", "2026.1")

    def test_a_version_already_tagged_is_refused(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "a@2026.1.1 already exists"):
            release_plan.check_forced(self.root, "a", "a@2026.1.1", "2026.1.1")

    def test_a_version_that_does_not_sort_above_the_baseline_is_refused(self) -> None:
        for previous, version in (("a@2026.1.1", "2026.1.0"), ("a@2026.1.10", "2026.1.9")):
            with (
                self.subTest(previous=previous, version=version),
                self.assertRaisesRegex(WorkspaceError, "does not sort above"),
            ):
                release_plan.check_forced(self.root, "a", previous, version)

    def test_a_version_above_the_baseline_is_accepted(self) -> None:
        release_plan.check_forced(self.root, "a", "a@2026.1.1", "2026.1.2")

    def test_with_no_earlier_release_any_fresh_version_is_accepted(self) -> None:
        release_plan.check_forced(self.root, "a", None, "2026.2.1")
