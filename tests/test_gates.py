"""Which gate runs, skips or fails, and the exit code that follows.

The runner is exercised with stand-in gates, so a test says exactly which need is
missing; check.py's own gates are only asked what they declare, never run.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rich.console import Console

from llmctl import check
from llmctl.gates import runner as gates_runner
from llmctl.gates.runner import Context, Gate, Need, Outcome, Runner

from .support import commit_all, write


def quiet(repo: Path, **kwargs: object) -> Context:
    return Context(repo=repo, console=Console(file=io.StringIO()), **kwargs)  # type: ignore[arg-type]


def raises(_ctx: Context) -> Outcome:
    raise RuntimeError("boom")


class RunnerCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        write(self.repo, "f", "x")
        commit_all(self.repo, "2026-01-01T00:00:00Z")
        self.ran: list[str] = []

    def gate(self, key: str, *needs: Need, run: Callable[[Context], Outcome] | None = None) -> Gate:
        def record(_ctx: Context) -> Outcome:
            self.ran.append(key)
            return gates_runner.ok()

        return Gate(key, key, run or record, needs=needs)

    def statuses(self, runner: Runner, **context: object) -> tuple[int, dict[str, str]]:
        code = runner.run(quiet(self.repo, **context))
        return code, {row["key"]: row["status"] for row in runner.rows}


class RunnerTest(RunnerCase):
    def test_a_gate_whose_needs_are_met_runs(self) -> None:
        runner = Runner([self.gate("g", Need("network", "skip"))])
        self.assertEqual(self.statuses(runner), (0, {"g": "pass"}))
        self.assertEqual(self.ran, ["g"])

    def test_a_missing_need_skips_or_fails_as_declared_without_running(self) -> None:
        runner = Runner(
            [self.gate("soft", Need("network", "skip")), self.gate("hard", Need("network"))]
        )
        code, seen = self.statuses(runner, offline=True)
        self.assertEqual((code, seen), (1, {"soft": "skip", "hard": "fail"}))
        self.assertEqual(self.ran, [])
        self.assertEqual(runner.rows[0]["detail"], "needs network: --offline")

    def test_a_skip_alone_does_not_fail_the_run(self) -> None:
        runner = Runner([self.gate("soft", Need("network", "skip")), self.gate("g")])
        self.assertEqual(self.statuses(runner, offline=True), (0, {"soft": "skip", "g": "pass"}))

    def test_a_raising_gate_fails_and_the_gates_after_it_still_run(self) -> None:
        runner = Runner([self.gate("bad", run=raises), self.gate("after")])
        code, seen = self.statuses(runner)
        self.assertEqual((code, seen), (1, {"bad": "fail", "after": "pass"}))
        self.assertEqual(runner.rows[0]["detail"], "RuntimeError: boom")

    def test_only_and_skip_choose_the_gates(self) -> None:
        runner = Runner(
            [self.gate("a"), self.gate("b"), self.gate("c")], only=["a", "b"], skip_keys=["b"]
        )
        self.assertEqual(self.statuses(runner), (0, {"a": "pass", "b": "skip"}))
        self.assertEqual(self.ran, ["a"])

    def test_an_unknown_gate_key_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown gate 'nope'"):
            Runner([self.gate("a")], only=["nope"])


class ProbeTest(RunnerCase):
    def available(self, **context: object) -> dict[str, bool]:
        return {k: v[0] for k, v in gates_runner.probe(quiet(self.repo, **context)).items()}

    def test_git_range_needs_a_since_ref_that_resolves(self) -> None:
        self.assertFalse(self.available()["git-range"])
        self.assertFalse(self.available(since="no-such-ref")["git-range"])
        self.assertTrue(self.available(since="HEAD")["git-range"])

    def test_network_follows_offline(self) -> None:
        self.assertTrue(self.available()["network"])
        self.assertFalse(self.available(offline=True)["network"])

    def test_apm_follows_path(self) -> None:
        with mock.patch.object(gates_runner.shutil, "which", return_value=None):
            self.assertFalse(self.available()["apm"])
        with mock.patch.object(gates_runner.shutil, "which", return_value="/bin/apm"):
            self.assertTrue(self.available()["apm"])


class CheckGatesTest(RunnerCase):
    """What check.py's gates declare, decided before any of them would run."""

    def outcome(self, key: str, *, apm: bool = True, **context: object) -> tuple[str, str]:
        runner = Runner(check.GATES, only=[key])
        with mock.patch.object(
            gates_runner.shutil, "which", return_value="/bin/apm" if apm else None
        ):
            runner.run(quiet(self.repo, **context))
        row = runner.rows[0]
        return row["status"], row["detail"]

    def test_commits_skip_without_since(self) -> None:
        self.assertEqual(self.outcome("commits"), ("skip", "needs git-range: no --since ref given"))

    def test_pack_fails_without_apm_even_offline(self) -> None:
        self.assertEqual(
            self.outcome("pack", apm=False, offline=True), ("fail", "needs apm: apm is not on PATH")
        )

    def test_pack_skips_offline(self) -> None:
        self.assertEqual(self.outcome("pack", offline=True), ("skip", "needs network: --offline"))


OLD = "1" * 40
NEW_PIN = "2" * 40


def manifest(ref: str) -> str:
    return f"name: p\ndependencies:\n  apm:\n    - owner/repo#{ref}\n"


def lock_of(commit: str) -> str:
    return f"dependencies:\n- repo_url: owner/repo\n  resolved_commit: {commit}\n"


class LockfilesGateTest(RunnerCase):
    """The lockfile gate compares each manifest's pins with its lockfile, nothing else."""

    def package(self, manifest_text: str, lock_text: str | None) -> None:
        write(self.repo, "packages/p/apm.yml", manifest_text)
        if lock_text is not None:
            write(self.repo, "packages/p/apm.lock.yaml", lock_text)

    def outcome(self, key: str) -> tuple[str, str]:
        runner = Runner(check.GATES, only=[key])
        runner.run(quiet(self.repo))
        row = runner.rows[0]
        return row["status"], row["detail"]

    def test_a_lockfile_resolving_exactly_the_pins_passes(self) -> None:
        self.package(manifest(OLD), lock_of(OLD))
        self.assertEqual(
            self.outcome("lockfiles"), ("pass", "1 package lockfile(s) match their pins")
        )

    def test_a_pin_moved_without_its_lockfile_fails_naming_the_dependency(self) -> None:
        self.package(manifest(NEW_PIN), lock_of(OLD))
        status, detail = self.outcome("lockfiles")
        self.assertEqual(status, "fail")
        self.assertIn(f"owner/repo pinned at {NEW_PIN[:12]} but locked at {OLD[:12]}", detail)

    def test_a_pin_missing_from_its_lockfile_fails(self) -> None:
        self.package(manifest(OLD), "dependencies: []\n")
        status, detail = self.outcome("lockfiles")
        self.assertEqual(status, "fail")
        self.assertIn("owner/repo is pinned but not in the lockfile", detail)

    def test_a_package_with_pins_and_no_lockfile_fails(self) -> None:
        self.package(manifest(OLD), None)
        status, detail = self.outcome("lockfiles")
        self.assertEqual(status, "fail")
        self.assertIn("no apm.lock.yaml", detail)

    def test_a_floating_pin_is_named_and_the_same_run_reports_the_lockfile_mismatch(self) -> None:
        self.package(manifest("main"), lock_of(OLD))
        status, detail = self.outcome("lockfiles")
        self.assertEqual(status, "fail")
        self.assertIn("must be 40-hex commit SHAs, not main", detail)
        self.assertIn(f"owner/repo pinned at main but locked at {OLD[:12]}", detail)


class ProvenanceGateTest(RunnerCase):
    def outcome(self, url: str) -> tuple[str, str]:
        declaration = f'---\nmetadata:\n  provenance:\n    adaptedFrom:\n      - "{url}"\n'
        write(
            self.repo, "packages/p/.apm/skills/s/SKILL.md", declaration + f'      - "{url}"\n---\n'
        )
        runner = Runner(check.GATES, only=["provenance"])
        runner.run(quiet(self.repo))
        row = runner.rows[0]
        return row["status"], row["detail"]

    def test_an_error_from_the_provenance_check_fails_the_gate(self) -> None:
        status, detail = self.outcome("https://example.com/page")
        self.assertEqual(status, "fail")
        self.assertIn("declared 2 times", detail)


PACK_CHECKS = (
    "_check_versions",
    "_check_bundles",
    "_check_pi_delivery",
    "_check_sizes",
    "_check_notices",
)


class PackGateTest(RunnerCase):
    """gate_pack's own control flow: packing is patched out, the checks it runs are real."""

    def run_pack_gate(
        self, checks: Callable[..., Iterator[check._Checked]] | None = None
    ) -> gates_runner.Outcome:
        with contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(
                    check.workspace, "packages", return_value=[SimpleNamespace(name="p")]
                )
            )
            stack.enter_context(mock.patch.object(check.pack_marketplace, "pack_all"))
            stack.enter_context(mock.patch.object(check.changelog, "history", return_value={}))
            if checks is not None:
                stack.enter_context(mock.patch.object(check, "_pack_checks", new=checks))
            return check.gate_pack(quiet(self.repo))

    def test_the_first_failing_check_ends_the_gate(self) -> None:
        def checks(*_args: object) -> Iterator[check._Checked]:
            yield check._Checked(failure=gates_runner.fail("bad"))
            raise AssertionError("a later check ran")

        outcome = self.run_pack_gate(checks)
        self.assertEqual((outcome.status, outcome.detail), ("fail", "bad"))

    def test_notes_and_warnings_of_every_passing_check_reach_the_outcome(self) -> None:
        def checks(*_args: object) -> Iterator[check._Checked]:
            yield check._Checked(note="n1", warnings=("w",))
            yield check._Checked(note="n2")

        outcome = self.run_pack_gate(checks)
        self.assertEqual(outcome.status, "pass")
        self.assertIn("n1; n2", outcome.detail)
        self.assertEqual(outcome.data["warnings"], ["w"])

    def test_every_pack_check_runs_when_each_passes(self) -> None:
        with contextlib.ExitStack() as stack:
            fakes = {
                name: stack.enter_context(
                    mock.patch.object(check, name, return_value=check._Checked())
                )
                for name in PACK_CHECKS
            }
            outcome = self.run_pack_gate()
        self.assertEqual(outcome.status, "pass")
        for name, fake in fakes.items():
            self.assertEqual(fake.call_count, 1, name)


class CheckVersionsTest(unittest.TestCase):
    def check_versions(self, payload: dict) -> check._Checked:
        with mock.patch.object(check.pack_run, "pack_json", return_value=payload):
            return check._check_versions(Path("/marketplace"))

    def test_a_payload_without_an_ok_flag_fails_and_names_the_unversioned_package(self) -> None:
        checked = self.check_versions(
            {"version_alignment": {"packages": [{"path": "plugins/a", "reason": "no version"}]}}
        )
        self.assertIsNotNone(checked.failure)
        self.assertEqual(checked.failure.status, "fail")
        self.assertIn("plugins/a: no version", checked.failure.detail)
