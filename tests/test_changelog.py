"""The marketplace changelog: rebuilt from release tags, newest first, bounded."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from llmctl import changelog, harness_layout, workspace
from llmctl import versions as versionlib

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
            workspace.tag(self.root, "a@2026.2.1", versionlib.tag_message("a", "2026.2.1", NOTES))
        self.packages = workspace.packages(self.root, ref="HEAD")

    def test_notes_recorded_in_the_tag_keep_their_headings(self) -> None:
        self.assertEqual(versionlib.notes_of(self.root, "a@2026.2.1"), NOTES)

    def test_the_layout_trailer_still_reads_after_the_notes(self) -> None:
        self.assertEqual(versionlib.layout_of(self.root, "a@2026.2.1"), harness_layout.LAYOUT)

    def test_a_tag_without_notes_has_none(self) -> None:
        self.assertEqual(versionlib.notes_of(self.root, "a@2026.1.1"), "")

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


if __name__ == "__main__":
    unittest.main()
