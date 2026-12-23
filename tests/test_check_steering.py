"""Steering files are behind when a guidance commit they have not seen touches what governs them.

The review is measured against real git history, so the fixture repository is built
commit by commit and each file's gap is the guidance commits that followed its last one.
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from llmctl import check_steering

from .support import commit, commit_all, head, write

GUIDANCE = "packages/baseline/.apm/skills/meta-steering/SKILL.md"
ALPHA = "packages/p/.apm/skills/alpha/SKILL.md"
BETA = "packages/p/.apm/skills/beta/SKILL.md"
GAMMA = "packages/p/.apm/skills/gamma/SKILL.md"


class SteeringRepoTest(unittest.TestCase):
    """A repository whose history is `guidance` moving twice past three skills."""

    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.day = 0
        self.initialized = False
        self.first = self.record(
            "feat(baseline): guidance", {GUIDANCE: "g1", ALPHA: "a", BETA: "b", GAMMA: "c"}
        )
        self.second = self.record("docs: reword guidance", {GUIDANCE: "g2", ALPHA: "a2"})
        self.third = self.record("docs: tighten guidance", {GUIDANCE: "g3", GAMMA: "c2"})

    def record(self, subject: str, files: dict[str, str]) -> str:
        for rel, text in files.items():
            write(self.repo, rel, text)
        self.day += 1
        when = f"2026-02-{self.day:02d}T00:00:00Z"
        if not self.initialized:
            self.initialized = True
            commit_all(self.repo, when)
            return head(self.repo)
        return commit(self.repo, subject, when=when)

    def rows(self) -> dict[str, check_steering.Row]:
        return {row.path: row for row in check_steering.review(self.repo)}


class ReviewTest(SteeringRepoTest):
    def test_the_most_behind_file_comes_first_and_a_current_one_last(self) -> None:
        self.assertEqual(
            [(row.path, len(row.gap)) for row in check_steering.review(self.repo)],
            [(BETA, 2), (ALPHA, 1), (GAMMA, 0)],
        )

    def test_a_file_behind_the_guidance_lists_the_guidance_commits_it_missed(self) -> None:
        beta = self.rows()[BETA]
        self.assertEqual(beta.status, "behind")
        self.assertTrue(beta.gap[0].endswith("docs: tighten guidance"))
        self.assertTrue(beta.gap[1].endswith("docs: reword guidance"))

    def test_a_file_touched_after_the_last_guidance_commit_is_current(self) -> None:
        self.assertEqual(self.rows()[GAMMA].status, "current")

    def test_the_guidance_is_not_measured_against_itself(self) -> None:
        self.assertNotIn(GUIDANCE, self.rows())

    def test_an_uncommitted_steering_file_is_reported_as_uncommitted(self) -> None:
        write(self.repo, "packages/p/.apm/skills/delta/SKILL.md", "d")
        self.assertEqual(self.rows()["packages/p/.apm/skills/delta/SKILL.md"].status, "uncommitted")

    def test_an_include_pattern_keeps_only_the_files_it_names(self) -> None:
        paths = [row.path for row in check_steering.review(self.repo, include="skills/beta")]
        self.assertEqual(paths, [BETA])


class NewestTest(SteeringRepoTest):
    def test_the_newest_commit_touching_a_path_is_its_stamp(self) -> None:
        stamp = check_steering.newest(self.repo, [ALPHA])
        self.assertEqual(stamp.sha, self.second)
        self.assertTrue(stamp.date.startswith("2026-02-02"))

    def test_a_path_never_committed_has_an_empty_stamp(self) -> None:
        self.assertEqual(
            check_steering.newest(self.repo, ["nowhere.md"]), check_steering.Stamp("", "")
        )


class UnseenTest(SteeringRepoTest):
    def test_nothing_is_unseen_when_no_commit_is_recorded_as_seen(self) -> None:
        self.assertEqual(check_steering.unseen(self.repo, [GUIDANCE], ""), ())

    def test_guidance_commits_after_the_seen_one_are_listed_newest_first(self) -> None:
        gap = check_steering.unseen(self.repo, [GUIDANCE], self.first)
        self.assertEqual(len(gap), 2)
        self.assertTrue(gap[0].endswith("docs: tighten guidance"))

    def test_nothing_is_unseen_once_head_has_seen_all_of_it(self) -> None:
        self.assertEqual(check_steering.unseen(self.repo, [GUIDANCE], self.third), ())


class RowStatusTest(unittest.TestCase):
    def row(self, stamp: check_steering.Stamp, gap: tuple[str, ...]) -> check_steering.Row:
        return check_steering.Row("x.md", "skill", stamp, check_steering.Stamp("g", "d"), gap)

    def test_status_follows_the_stamp_and_the_gap(self) -> None:
        committed = check_steering.Stamp("a" * 40, "2026-02-01T00:00:00+00:00")
        cases = (
            (self.row(check_steering.Stamp("", ""), ("g1",)), "uncommitted"),
            (self.row(committed, ("g1",)), "behind"),
            (self.row(committed, ()), "current"),
        )
        for row, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(row.status, expected)


class GovernedFilesTest(unittest.TestCase):
    def test_each_kind_of_authored_steering_file_is_found_and_the_rest_is_not(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for rel in (
            "packages/p/.apm/skills/s/SKILL.md",
            "packages/p/.apm/agents/a.agent.md",
            "packages/p/.apm/instructions/i.instructions.md",
            "packages/p/.apm/prompts/q.prompt.md",
            "packages/p/.apm/hooks/h.hook.json",
            "packages/p/apm_modules/o/.apm/skills/s/SKILL.md",
            "packages/p/.claude/skills/c/SKILL.md",
            "docs/SKILL.md",
            "packages/p/apm.yml",
        ):
            write(root, rel, "x")

        found = {
            (path.relative_to(root).as_posix(), kind)
            for path, kind, _guidance in check_steering.governed_files(root)
        }
        self.assertEqual(
            found,
            {
                ("packages/p/.apm/skills/s/SKILL.md", "skill"),
                ("packages/p/.apm/agents/a.agent.md", "agent"),
                ("packages/p/.apm/instructions/i.instructions.md", "instructions"),
                ("packages/p/.apm/prompts/q.prompt.md", "prompt"),
                ("packages/p/.apm/hooks/h.hook.json", "hook"),
            },
        )


class ReportTest(unittest.TestCase):
    def test_a_behind_file_is_listed_with_its_gap_and_the_current_ones_are_counted(self) -> None:
        stamp = check_steering.Stamp("a" * 40, "2026-02-01T00:00:00+00:00")
        rows = [
            check_steering.Row("behind.md", "skill", stamp, stamp, ("abc1234 docs: tighten",)),
            check_steering.Row("fine.md", "skill", stamp, stamp, ()),
        ]
        out = io.StringIO()
        check_steering.report(rows, out=out)
        text = out.getvalue()

        self.assertIn("[behind] behind.md", text)
        self.assertIn("guidance: abc1234 docs: tighten", text)
        self.assertNotIn("fine.md", text)
        self.assertIn("2 file(s): 1 behind, 1 current, 0 uncommitted", text)
        self.assertIn("A commit says the guidance moved", text)
