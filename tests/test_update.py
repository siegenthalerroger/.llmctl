"""Moving a package's pins: which upstream gets a HEAD bump, what is reported rather than raised.

The remote lookups (`git ls-remote`) and `apm` itself are faked; the repository the
pins are read from is a real temporary git repository.
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from llmctl import update
from llmctl.core import workspace
from llmctl.core.errors import WorkspaceError

from .support import commit_all, write

OLD = "1" * 40
NEW = "2" * 40
MANIFEST = f"name: p\ndependencies:\n  apm:\n    # the upstream\n    - owner/repo#{OLD}\n"


def lock_of(sha: str) -> str:
    return f"dependencies:\n- repo_url: owner/repo\n  resolved_commit: {sha}\n"


def done(stdout: str = "", returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["x"], returncode, stdout, stderr)


def fake_apm(
    *, update: subprocess.CompletedProcess | None = None, install_sha: str = ""
) -> Callable[[list[str], Path], subprocess.CompletedProcess]:
    """`apm update` answers `update`; `apm install` writes a lockfile resolving `install_sha`."""

    def run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
        if args[0] == "update":
            return update or done()
        if args[0] == "install" and install_sha:
            write(Path(cwd), "apm.lock.yaml", lock_of(install_sha))
        return done()

    return run


def quiet(_line: str) -> None:
    return None


class UpdatePackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.ws, "packages/p/apm.yml", MANIFEST)
        write(self.ws, "packages/p/apm.lock.yaml", lock_of(OLD))
        commit_all(self.ws, "2026-01-01T00:00:00Z")
        self.package = workspace.Package("p", self.ws / "packages" / "p", "p", {})
        self.manifest = self.package.worktree_path / "apm.yml"

    def test_a_pin_with_no_annotated_tag_upstream_moves_to_the_remote_head(self) -> None:
        apm = mock.patch.object(update.proc, "apm", side_effect=fake_apm(install_sha=NEW))
        tagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=False)
        head = mock.patch.object(update, "remote_head", return_value=NEW)
        with apm, tagged, head:
            moved, installed, problem = update.update_package(self.ws, self.package, False, quiet)

        self.assertEqual((problem, installed), ("", True))
        (move,) = moved
        self.assertEqual((move.before, move.after, move.via), (OLD, NEW, "HEAD, untagged upstream"))
        manifest = self.manifest.read_text(encoding="utf-8")
        self.assertIn(f"owner/repo#{NEW}", manifest)
        self.assertIn("# the upstream", manifest)

    def test_a_failed_tag_listing_keeps_the_pin_and_reports_the_lookup(self) -> None:
        listing = mock.patch.object(
            update.proc, "run_text", return_value=done(returncode=128, stderr="temporary failure")
        )
        apm = mock.patch.object(update.proc, "apm", side_effect=fake_apm())
        with listing as run, apm:
            moved, _, problem = update.update_package(self.ws, self.package, False, quiet)

        self.assertEqual(moved, [])
        self.assertIn(f"owner/repo#{OLD}", self.manifest.read_text(encoding="utf-8"))
        run.assert_called_once()
        self.assertIn("--tags", run.call_args.args[0])
        self.assertIn("owner/repo: git ls-remote --tags failed: temporary failure", problem)

    def test_review_only_moves_nothing_and_asks_nobody(self) -> None:
        apm = mock.patch.object(update.proc, "apm")
        head = mock.patch.object(update, "remote_head")
        with apm as run, head as remote:
            result = update.update_package(self.ws, self.package, True, quiet)

        self.assertEqual(result, ([], False, ""))
        run.assert_not_called()
        remote.assert_not_called()

    def test_a_pin_moved_by_hand_on_a_tagged_upstream_is_credited_to_apm_update(self) -> None:
        write(self.package.worktree_path, "apm.yml", MANIFEST.replace(OLD, NEW))
        write(self.package.worktree_path, "apm.lock.yaml", lock_of(NEW))
        tagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=True)
        with tagged:
            moved, installed, _ = update.update_package(self.ws, self.package, True, quiet)

        self.assertFalse(installed)
        self.assertEqual([(m.before, m.after, m.via) for m in moved], [(OLD, NEW, "apm update")])

    def test_a_pin_moved_by_hand_on_an_untagged_upstream_is_credited_to_head(self) -> None:
        write(self.package.worktree_path, "apm.yml", MANIFEST.replace(OLD, NEW))
        write(self.package.worktree_path, "apm.lock.yaml", lock_of(NEW))
        untagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=False)
        with untagged:
            moved, _, problem = update.update_package(self.ws, self.package, True, quiet)

        self.assertEqual([m.via for m in moved], ["HEAD, untagged upstream"])
        self.assertEqual(problem, "")

    def test_a_pin_moved_by_hand_is_credited_to_nobody_when_the_tags_cannot_be_listed(self) -> None:
        write(self.package.worktree_path, "apm.yml", MANIFEST.replace(OLD, NEW))
        write(self.package.worktree_path, "apm.lock.yaml", lock_of(NEW))
        offline = mock.patch.object(update.proc, "run_text", return_value=done(returncode=128))
        with offline:
            moved, _, problem = update.update_package(self.ws, self.package, True, quiet)

        self.assertEqual([m.via for m in moved], ["source unknown, tag listing failed"])
        self.assertIn("git ls-remote --tags failed", problem)

    def test_an_apm_update_failure_is_reported_as_a_problem_not_raised(self) -> None:
        failed = done(returncode=1, stderr="Expected exactly one apm.yml entry\n")
        apm = mock.patch.object(update.proc, "apm", side_effect=fake_apm(update=failed))
        tagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=True)
        with apm as run, tagged:
            moved, installed, problem = update.update_package(self.ws, self.package, False, quiet)

        self.assertEqual((moved, installed), ([], True))
        self.assertTrue(problem.startswith("apm update:"))
        self.assertIn("Expected exactly one apm.yml entry", problem)
        self.assertEqual([call.args[0][0] for call in run.call_args_list], ["update"])

    def test_a_lockfile_that_did_not_follow_the_manifest_is_refused(self) -> None:
        write(self.package.worktree_path, "apm.yml", MANIFEST.replace(OLD, NEW))
        with self.assertRaisesRegex(WorkspaceError, "lockfile does not match the manifest"):
            update.update_package(self.ws, self.package, True, quiet)


class CleanInstallOutputTest(unittest.TestCase):
    def test_what_install_deployed_beside_the_package_is_removed_and_the_lockfile_kept(
        self,
    ) -> None:
        package = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(package, ".claude/skills/s/SKILL.md", "x")
        write(package, ".mcp.json", "{}")
        write(package, "apm.lock.yaml", "lock")
        write(package, "apm.yml", "manifest")

        update.clean_install_output(package)

        self.assertFalse((package / ".claude").exists())
        self.assertFalse((package / ".mcp.json").exists())
        self.assertEqual(sorted(p.name for p in package.iterdir()), ["apm.lock.yaml", "apm.yml"])


class TailTest(unittest.TestCase):
    def test_the_last_non_blank_lines_are_kept(self) -> None:
        result = done(stdout="a\n\nb\nc\n")
        self.assertEqual(update.tail(result, lines=2), "b\nc")

    def test_stderr_follows_stdout(self) -> None:
        self.assertEqual(update.tail(done(stdout="out\n", stderr="err\n\n")), "out\nerr")


class LastSummaryTest(unittest.TestCase):
    def test_apms_closing_line_is_returned_without_its_bullet(self) -> None:
        cases = (
            ("resolving\n[*] Updated 2 dependencies\n", "Updated 2 dependencies"),
            ("[i] No changes\n", "No changes"),
            ("resolving\nfinished\n", ""),
        )
        for stdout, expected in cases:
            with self.subTest(stdout=stdout):
                self.assertEqual(update.last_summary(done(stdout=stdout)), expected)


class SemverTagTest(unittest.TestCase):
    def tagged(self, stdout: str, returncode: int = 0) -> bool:
        with mock.patch.object(update.proc, "run_text", return_value=done(stdout, returncode)):
            return update.has_annotated_semver_tag(("owner/repo", ""))

    def test_only_an_annotated_semver_tag_counts(self) -> None:
        cases = (
            (f"{OLD}\trefs/tags/v1.2.3^{{}}\n", True),
            (f"{OLD}\trefs/tags/1.2.3^{{}}\n", True),
            (f"{OLD}\trefs/tags/1.2.3\n", False),
            (f"{OLD}\trefs/tags/v1.2.3-rc1^{{}}\n", False),
            ("", False),
        )
        for stdout, expected in cases:
            with self.subTest(stdout=stdout):
                self.assertIs(self.tagged(stdout), expected)

    def test_a_failed_ls_remote_is_refused_rather_than_counted_as_untagged(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "git ls-remote --tags failed"):
            self.tagged(f"{OLD}\trefs/tags/v1.2.3^{{}}\n", returncode=128)


class RemoteHeadTest(unittest.TestCase):
    def head(self, stdout: str, returncode: int = 0) -> str:
        with mock.patch.object(update.proc, "run_text", return_value=done(stdout, returncode)):
            return update.remote_head(("owner/repo", ""))

    def test_the_default_branch_head_is_returned(self) -> None:
        self.assertEqual(self.head(f"{NEW}\tHEAD\n"), NEW)

    def test_a_failed_ls_remote_is_refused(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "git ls-remote"):
            self.head("", returncode=128)

    def test_an_unreadable_head_is_refused(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "unreadable HEAD"):
            self.head("not-a-sha\tHEAD\n")


class PreviewTest(unittest.TestCase):
    def test_outdated_and_the_dry_run_are_shown_per_package(self) -> None:
        package = workspace.Package("p", Path("/nowhere/p"), "p", {})
        lines: list[str] = []
        with mock.patch.object(update.proc, "apm", return_value=done("v1 -> v2\n")) as run:
            update.preview([package], log=lines.append)

        self.assertEqual(
            [call.args[0] for call in run.call_args_list], [["outdated"], ["update", "--dry-run"]]
        )
        self.assertIn("\n[p]", lines)
        self.assertIn("    v1 -> v2", lines)


class ReportProblemsTest(unittest.TestCase):
    def test_no_problems_exit_zero_and_print_nothing(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(update.report_problems([]), 0)
        self.assertEqual(out.getvalue(), "")

    def test_a_problem_exits_one_and_is_printed(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(update.report_problems(["p: apm update: boom"]), 1)
        self.assertIn("1 package(s) could not be updated", out.getvalue())
        self.assertIn("p: apm update: boom", out.getvalue())


class BumpUntaggedTest(unittest.TestCase):
    KEY = ("owner/repo", "")

    def setUp(self) -> None:
        self.ws = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = write(self.ws, "apm.yml", MANIFEST)

    def test_a_pin_apm_update_already_moved_is_left_alone(self) -> None:
        tagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=False)
        head = mock.patch.object(update, "remote_head", return_value=NEW)
        with tagged, head as remote:
            result = update.bump_untagged(self.manifest, {self.KEY: NEW}, quiet)

        self.assertEqual(result, (set(), []))
        remote.assert_not_called()
        self.assertEqual(self.manifest.read_text(encoding="utf-8"), MANIFEST)

    def test_a_pin_already_at_the_upstream_head_is_unchanged(self) -> None:
        tagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=False)
        head = mock.patch.object(update, "remote_head", return_value=OLD)
        with tagged, head:
            result = update.bump_untagged(self.manifest, {self.KEY: OLD}, quiet)

        self.assertEqual(result, (set(), []))
        self.assertEqual(self.manifest.read_text(encoding="utf-8"), MANIFEST)


class UpdatePackagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.ws, "packages/p/apm.yml", MANIFEST)
        write(self.ws, "packages/p/apm.lock.yaml", lock_of(OLD))
        commit_all(self.ws, "2026-01-01T00:00:00Z")
        self.package = workspace.Package("p", self.ws / "packages" / "p", "p", {})

    def test_a_package_that_could_not_be_updated_is_returned_with_its_directory(self) -> None:
        failed = done(returncode=1, stderr="Expected exactly one apm.yml entry\n")
        apm = mock.patch.object(update.proc, "apm", side_effect=fake_apm(update=failed))
        tagged = mock.patch.object(update, "has_annotated_semver_tag", return_value=True)
        with apm, tagged, contextlib.redirect_stdout(io.StringIO()):
            moved, problems = update.update_packages(self.ws, [self.package], False)

        self.assertEqual(moved, [])
        (problem,) = problems
        self.assertTrue(problem.startswith("p: apm update:"), problem)


class ReportOutcomeTest(unittest.TestCase):
    def test_a_problem_makes_the_run_exit_non_zero(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            code = update.report_outcome(None, [], ["p: apm update: boom"], 5)
        self.assertEqual(code, 1)

    def test_nothing_moved_and_no_problem_exits_zero(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = update.report_outcome(None, [], [], 5)
        self.assertEqual(code, 0)
        self.assertIn("Nothing moved", out.getvalue())
