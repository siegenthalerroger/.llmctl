"""A commit's scope has to name something it touched; `tests/` is tooling's.

The parser and the scope mapping are pure; `lint` is run over a real repository so
that the paths a commit touched are the ones git reports.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl.core import commits as core_commits

from .support import commit, commit_all, head, write


class ScopesTest(unittest.TestCase):
    def test_tests_belong_to_tooling(self) -> None:
        self.assertEqual(core_commits.scopes_for(["tests/test_provenance.py"]), {"tooling"})

    def test_a_package_path_names_its_own_directory(self) -> None:
        self.assertEqual(core_commits.scopes_for(["packages/baseline/apm.yml"]), {"baseline"})

    def test_each_area_takes_the_paths_the_convention_names(self) -> None:
        documented = {
            "ci": [".github/workflows/checks.yml"],
            "tooling": [
                "src/llmctl/core/commits.py",
                "tests/test_commits.py",
                "pyproject.toml",
                "uv.lock",
            ],
            "meta": [".apm/instructions/style.instructions.md"],
            "docs": ["CONTRIBUTING.md"],
            "repo": ["apm.yml", "apm.lock.yaml", "LICENSE", "apm.marketplace.yml"],
        }
        for area, paths in documented.items():
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(core_commits.scopes_for([path]), {area})

    def test_a_root_markdown_file_is_docs(self) -> None:
        self.assertEqual(core_commits.scopes_for(["CONTRIBUTING.md"]), {"docs"})

    def test_root_configuration_and_licences_are_repo(self) -> None:
        for path in ("apm.yml", "dependency-licenses.yml", "LICENSE", "apm.marketplace.yml"):
            with self.subTest(path=path):
                self.assertEqual(core_commits.scopes_for([path]), {"repo"})

    def test_a_nested_path_outside_every_area_names_no_scope(self) -> None:
        self.assertEqual(core_commits.scopes_for(["docs/guide.md"]), set())

    def test_scopes_of_several_paths_are_joined(self) -> None:
        self.assertEqual(
            core_commits.scopes_for(["packages/ops/apm.yml", "src/llmctl/x.py"]), {"ops", "tooling"}
        )


class ParseTest(unittest.TestCase):
    def test_a_plain_subject_has_no_scope(self) -> None:
        self.assertEqual(
            core_commits.parse("feat: add x"), core_commits.Subject("feat", None, False, "add x")
        )

    def test_a_scoped_subject_carries_its_scope(self) -> None:
        self.assertEqual(
            core_commits.parse("fix(baseline): mend y"),
            core_commits.Subject("fix", "baseline", False, "mend y"),
        )

    def test_a_bang_marks_a_breaking_subject(self) -> None:
        self.assertEqual(
            core_commits.parse("feat(ops)!: drop z"),
            core_commits.Subject("feat", "ops", True, "drop z"),
        )

    def test_a_subject_that_is_not_conventional_does_not_parse(self) -> None:
        for subject in ("Add a thing", "feat:no space", "feat(a b): x"):
            with self.subTest(subject=subject):
                self.assertIsNone(core_commits.parse(subject))


class BreakingTest(unittest.TestCase):
    def test_a_bang_is_breaking(self) -> None:
        self.assertTrue(core_commits.breaking(core_commits.Commit("s", "feat!: x", "", ())))

    def test_a_breaking_change_footer_is_breaking(self) -> None:
        body = "details\n\nBREAKING CHANGE: the flag is gone"
        self.assertTrue(core_commits.breaking(core_commits.Commit("s", "feat: x", body, ())))

    def test_an_ordinary_commit_is_not_breaking(self) -> None:
        self.assertFalse(core_commits.breaking(core_commits.Commit("s", "feat: x", "", ())))


class CheckSubjectTest(unittest.TestCase):
    def test_a_subject_outside_the_convention_is_refused(self) -> None:
        self.assertIn(
            "not `<type>(<scope>): <description>`", core_commits.check_subject("Add a thing")
        )

    def test_an_unknown_type_is_refused_and_the_allowed_types_are_named(self) -> None:
        reason = core_commits.check_subject("wip: x")
        self.assertIn("unknown type `wip`", reason)
        self.assertIn("feat", reason)

    def test_a_known_type_passes(self) -> None:
        self.assertIsNone(core_commits.check_subject("refactor(ops): x"))


class LintTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.repo, "README.md", "start")
        commit_all(self.repo, "2026-01-01T00:00:00Z")
        self.since = head(self.repo)
        self.day = 1

    def commit_touching(self, subject: str, *paths: str) -> None:
        for path in paths:
            write(self.repo, path, f"{subject} {path}")
        self.day += 1
        commit(self.repo, subject, when=f"2026-02-{self.day:02d}T00:00:00Z")

    def findings(self, subject: str | None = None) -> list[core_commits.Finding]:
        return core_commits.lint(self.repo, self.since, subject)[1]

    def test_a_scope_naming_a_package_the_commit_touched_passes(self) -> None:
        self.commit_touching("feat(baseline): add skill", "packages/baseline/apm.yml")
        self.assertEqual(self.findings(), [])

    def test_a_scope_naming_nothing_the_commit_touched_is_a_finding_listing_the_allowed_scopes(
        self,
    ) -> None:
        self.commit_touching("fix(workflow): mend", "packages/baseline/apm.yml")
        (finding,) = self.findings()
        self.assertIn("scope `workflow` names nothing this commit touched", finding.reason)
        self.assertIn("(baseline)", finding.reason)

    def test_an_unknown_type_is_a_finding(self) -> None:
        self.commit_touching("wip(baseline): x", "packages/baseline/apm.yml")
        (finding,) = self.findings()
        self.assertIn("unknown type `wip`", finding.reason)

    def test_a_scopeless_subject_is_not_checked_against_its_paths(self) -> None:
        self.commit_touching("feat: add x", "packages/baseline/apm.yml")
        self.assertEqual(self.findings(), [])

    def test_no_since_ref_checks_no_commits(self) -> None:
        self.commit_touching("wip: nonsense", "docs/elsewhere.md")
        self.assertEqual(core_commits.lint(self.repo, None), (0, []))

    def test_the_count_is_of_the_commits_in_the_range(self) -> None:
        self.commit_touching("feat(baseline): one", "packages/baseline/apm.yml")
        self.commit_touching("feat(baseline): two", "packages/baseline/x.md")
        checked, _ = core_commits.lint(self.repo, self.since)
        self.assertEqual(checked, 2)

    def test_an_extra_subject_is_checked_as_the_subject_finding(self) -> None:
        self.assertEqual(
            self.findings(subject="Bad title"),
            [core_commits.Finding("subject", "Bad title", "not `<type>(<scope>): <description>`")],
        )

    def test_a_valid_extra_subject_is_not_a_finding(self) -> None:
        self.assertEqual(self.findings(subject="fix(ci): repair"), [])


class LogTest(unittest.TestCase):
    def test_log_reads_subjects_and_the_paths_a_commit_touched(self) -> None:
        repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(repo, "a.txt", "1")
        commit_all(repo, "2026-01-01T00:00:00Z")
        write(repo, "b.txt", "2")
        commit(repo, "feat: second", when="2026-01-02T00:00:00Z")
        (latest,) = core_commits.log(repo, "HEAD~1..HEAD", paths=True)
        self.assertEqual((latest.subject, latest.paths), ("feat: second", ("b.txt",)))
