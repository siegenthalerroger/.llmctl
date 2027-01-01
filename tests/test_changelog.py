"""The marketplace changelog: rebuilt from release tags, newest first, bounded."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from llmctl.core import git as core_git
from llmctl.core import workspace
from llmctl.harness import layout as harness_layout
from llmctl.releases import changelog
from llmctl.releases import notes as release_notes
from llmctl.releases import plan as release_plan

from .support import commit_all, write

NOTES = "Commits in `packages/a` since a@2026.1.1.\n\n### Features\n\n- feat(a): add x (`abc1234`)"


def git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_COMMITTER_DATE": "2026-02-03T00:00:00Z"}
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    return subprocess.run(
        ["git", *identity, "-c", "commit.gpgsign=false", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout


class ChangelogTest(unittest.TestCase):
    """Package `a` has a tag cut before notes were recorded and one cut after."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "packages/a/apm.yml", "name: a\nversion: 0.0.0\n")
        write(self.root, "packages/b/apm.yml", "name: b\nversion: 0.0.0\n")
        commit_all(self.root, "2026-01-01T00:00:00Z")
        # The old annotation shape: title and layout trailer, no notes.
        git(self.root, "tag", "-a", "a@2026.1.1", "-m", "a 2026.1.1\n\nPacker-Layout: 0")
        write(self.root, "packages/a/x.md", "x")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "feat(a): add x")
        tagger = {
            "GIT_COMMITTER_DATE": "2026-02-03T00:00:00Z",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        with mock.patch.dict(os.environ, tagger):
            core_git.tag(self.root, "a@2026.2.1", release_plan.tag_message("a", "2026.2.1", NOTES))
        self.packages = workspace.packages(self.root, ref="HEAD")

    def test_notes_recorded_in_the_tag_keep_their_headings(self) -> None:
        self.assertEqual(release_plan.notes_of(self.root, "a@2026.2.1"), NOTES)

    def test_the_layout_trailer_still_reads_after_the_notes(self) -> None:
        self.assertEqual(release_plan.layout_of(self.root, "a@2026.2.1"), harness_layout.LAYOUT)

    def test_a_tag_without_notes_has_none(self) -> None:
        self.assertEqual(release_plan.notes_of(self.root, "a@2026.1.1"), "")

    def test_history_is_newest_first_and_rebuilds_missing_notes(self) -> None:
        entries = changelog.history(self.root, self.packages)
        self.assertEqual(
            [(e.name, e.version) for e in entries], [("a", "2026.2.1"), ("a", "2026.1.1")]
        )
        self.assertEqual(entries[0].notes, NOTES)
        self.assertEqual(entries[0].date, "2026-02-03")
        self.assertIn("since the start of the package", entries[1].notes)

    def test_a_pending_release_leads_and_the_limit_holds(self) -> None:
        pending = {"a": changelog.Entry("a", "2026.3.1", "2026-03-01", "new")}
        entries = changelog.history(self.root, self.packages, pending=pending, limit=2)
        self.assertEqual([e.version for e in entries], ["2026.3.1", "2026.2.1"])

    def test_render_groups_by_plugin_and_demotes_note_headings(self) -> None:
        text = changelog.render(changelog.history(self.root, self.packages))
        self.assertIn("## a\n\n### 2026.2.1 (2026-02-03)\n", text)
        self.assertIn("\n##### Features\n", text)
        self.assertNotIn("## b", text)

    def test_headings_inside_a_fence_are_left_alone(self) -> None:
        notes = "```sh\n# a comment\n```\n## Release notes"
        text = changelog.render([changelog.Entry("a", "1", "", notes)])
        self.assertIn("\n# a comment\n", text)
        self.assertIn("\n#### Release notes", text)

    def test_long_notes_are_cut_and_an_open_fence_closed(self) -> None:
        notes = "\n".join(["```", *[f"line {n}" for n in range(100)], "```"])
        text = changelog.render([changelog.Entry("a", "1", "", notes)])
        self.assertIn("more line(s) left out", text)
        self.assertEqual(text.count("```") % 2, 0)

    def test_no_release_says_so(self) -> None:
        self.assertIn("No release has been recorded yet.", changelog.render([]))


def tag_on(root: Path, name: str, version: str, notes: str, day: str) -> None:
    """Tag `name@version` at HEAD, dated `day` (YYYY-MM-DD), with `notes` recorded."""
    dated = {
        "GIT_COMMITTER_DATE": f"{day}T00:00:00Z",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    with mock.patch.dict(os.environ, dated):
        core_git.tag(root, f"{name}@{version}", release_plan.tag_message(name, version, notes))


class PiChangelogTest(unittest.TestCase):
    """Releases of `a` and `b`: the Pi package was at 2026.1.1, then 2026.2.1 on Feb 3.

    b's 2026.1.2 on Feb 4 is made while the package is at 2026.2.1, so it belongs to
    that section rather than moving the package anywhere.
    """

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "packages/a/apm.yml", "name: a\nversion: 0.0.0\n")
        write(self.root, "packages/b/apm.yml", "name: b\nversion: 0.0.0\n")
        commit_all(self.root, "2026-01-01T00:00:00Z")
        tag_on(self.root, "a", "2026.1.1", "A 2026.1.1", "2026-01-01")
        tag_on(self.root, "b", "2026.1.1", "B 2026.1.1", "2026-01-05")
        tag_on(self.root, "a", "2026.2.1", "## Release notes\n\nA 2026.2.1", "2026-02-03")
        tag_on(self.root, "b", "2026.1.2", "B 2026.1.2", "2026-02-04")
        self.packages = workspace.packages(self.root, ref="HEAD")

    def sections(self, **kwargs: object) -> list[changelog.PiSection]:
        return changelog.pi_sections(self.root, self.packages, **kwargs)  # type: ignore[arg-type]

    def test_one_section_per_version_the_package_reached_newest_first(self) -> None:
        shape = [(s.version, [(r.name, r.version) for r in s.releases]) for s in self.sections()]
        self.assertEqual(
            shape,
            [
                ("2026.2.1", [("b", "2026.1.2"), ("a", "2026.2.1")]),
                ("2026.1.1", [("b", "2026.1.1"), ("a", "2026.1.1")]),
            ],
        )

    def test_a_section_is_dated_by_the_release_that_reached_its_version(self) -> None:
        self.assertEqual([s.date for s in self.sections()], ["2026-02-03", "2026-01-01"])

    def test_a_pending_release_that_raises_the_version_starts_a_section(self) -> None:
        pending = {"a": changelog.Entry("a", "2026.3.1", "2026-03-01", "A 2026.3.1")}
        sections = self.sections(pending=pending)
        self.assertEqual(sections[0].version, "2026.3.1")
        self.assertEqual([r.version for r in sections[0].releases], ["2026.3.1"])

    def test_releases_made_in_one_run_share_the_section_of_their_highest_version(self) -> None:
        pending = {
            "a": changelog.Entry("a", "2026.3.1", "2026-03-01", ""),
            "b": changelog.Entry("b", "2026.1.3", "2026-03-01", ""),
        }
        shape = [(s.version, [r.name for r in s.releases]) for s in self.sections(pending=pending)]
        self.assertEqual(shape[0], ("2026.3.1", ["a", "b"]))

    def test_a_pending_release_below_the_version_joins_the_current_section(self) -> None:
        pending = {"b": changelog.Entry("b", "2026.1.3", "2026-03-01", "B 2026.1.3")}
        sections = self.sections(pending=pending)
        self.assertEqual(sections[0].version, "2026.2.1")
        self.assertEqual(sections[0].releases[0].version, "2026.1.3")

    def test_the_newest_section_is_the_version_the_package_would_carry(self) -> None:
        pending = {"a": changelog.Entry("a", "2026.3.1", "2026-03-01", "A 2026.3.1")}
        latest = {"a": "2026.3.1", "b": "2026.1.2"}
        newest = max(latest.values(), key=release_plan.version_key)
        self.assertEqual(self.sections(pending=pending)[0].version, newest)

    def test_the_limit_keeps_the_newest_sections(self) -> None:
        self.assertEqual([s.version for s in self.sections(limit=1)], ["2026.2.1"])

    def test_notes_come_from_the_tag_and_are_demoted_under_the_plugin(self) -> None:
        text = changelog.render_pi(self.sections())
        self.assertIn("## 2026.2.1 (2026-02-03)\n", text)
        self.assertIn("### a 2026.2.1 (2026-02-03)\n\n#### Release notes\n\nA 2026.2.1\n", text)

    def test_only_the_version_headings_start_with_two_hashes(self) -> None:
        # Pi splits its changelog on every line starting "## ", so no note may add one.
        text = changelog.render_pi(self.sections())
        self.assertEqual(
            [line for line in text.splitlines() if line.startswith("## ")],
            ["## 2026.2.1 (2026-02-03)", "## 2026.1.1 (2026-01-01)"],
        )

    def test_no_release_says_so_in_the_pi_file(self) -> None:
        self.assertIn("No release has been recorded yet.", changelog.render_pi([]))

    def test_write_pi_creates_the_file_inside_the_pi_directory(self) -> None:
        marketplace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        changelog.write_pi(marketplace, self.sections())
        written = marketplace / changelog.PI_CHANGELOG
        self.assertEqual(written.read_text(encoding="utf-8"), changelog.render_pi(self.sections()))
        self.assertEqual(changelog.PI_CHANGELOG, "pi/CHANGELOG.md")


class LayoutMigrationNotesTest(unittest.TestCase):
    """Package `a` was last tagged at layout 3; its release moves it through 4 and on."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "packages/a/apm.yml", "name: a\nversion: 0.0.0\n")
        write(self.root, "apm.marketplace.yml", "name: stable\nmarketplace: {}\n")
        commit_all(self.root, "2026-01-01T00:00:00Z")
        message = release_plan.tag_message("a", "2026.1.1").replace(
            f"{release_plan.LAYOUT_TRAILER}: {harness_layout.LAYOUT}",
            f"{release_plan.LAYOUT_TRAILER}: 3",
        )
        git(self.root, "tag", "-a", "a@2026.1.1", "-m", message)

    def release_entries(self) -> list[changelog.Entry]:
        (plan,) = release_plan.plan(self.root, ref="HEAD", fetch=False)[0]
        notes = release_notes.build(plan)
        return [changelog.Entry("a", plan.next, "2026-12-20", notes)]

    def pi_text(self, entries: list[changelog.Entry]) -> str:
        section = changelog.PiSection("2026.12.1", "2026-12-20", tuple(entries))
        return changelog.render_pi([section])

    def test_a_layout_only_release_says_how_to_migrate(self) -> None:
        text = changelog.render(self.release_entries())
        self.assertIn("no content change", text)
        self.assertIn("**Migration.**", text)
        self.assertIn("`!plugins/<name>-<version>/…` to `!plugins/<name>/…`", text)
        self.assertIn("reload or restart Pi once", text)
        self.assertIn("`[marketplaces.llmctl-marketplace].sparse_paths`", text)
        self.assertIn("`apm update` rewrites it only when", text)
        self.assertIn("edit the dependency's `path` to `plugins/llmctl-<name>`", text)

    def test_the_pi_changelog_section_carries_the_exclusion_steps(self) -> None:
        entries = self.release_entries()
        text = self.pi_text(entries)
        section = text.split("## 2026.12.1", 1)[1]
        self.assertIn(f"### a {entries[0].version}", section)
        self.assertIn("An exclusion that still names the versioned folder", section)
        self.assertIn("`plugins/<name>-*/**` pattern to `plugins/<name>/**`", section)
        self.assertEqual(text.count("\n## "), 1)

    def test_a_release_with_commits_still_says_how_to_migrate(self) -> None:
        write(self.root, "packages/a/x.md", "x")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "feat(a): add x")
        text = changelog.render(self.release_entries())
        self.assertIn("**Migration.**", text)
        self.assertIn("- feat(a): add x", text)

    def test_a_release_after_layout_4_says_the_root_manifest_is_gone(self) -> None:
        git(self.root, "tag", "-d", "a@2026.1.1")
        message = release_plan.tag_message("a", "2026.1.1").replace(
            f"{release_plan.LAYOUT_TRAILER}: {harness_layout.LAYOUT}",
            f"{release_plan.LAYOUT_TRAILER}: 4",
        )
        git(self.root, "tag", "-a", "a@2026.1.1", "-m", message)
        text = changelog.render(self.release_entries())
        self.assertIn("no longer carry the root Agent Plugins `plugin.json`", text)
        self.assertNotIn("`plugins/<name>-*/**` pattern", text)

    def test_a_layout_already_current_adds_no_migration(self) -> None:
        git(self.root, "tag", "-d", "a@2026.1.1")
        git(
            self.root,
            "tag",
            "-a",
            "a@2026.1.1",
            "-m",
            release_plan.tag_message("a", "2026.1.1"),
        )
        self.assertEqual(release_plan.plan(self.root, ref="HEAD", fetch=False)[0], [])
