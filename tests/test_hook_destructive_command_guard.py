"""The destructive-command guard: every rule blocks what it names and nothing near it."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.hook_support import git, load, run

guard = load("baseline", "destructive-command-guard.py")
SCRIPT = "destructive-command-guard.py"


class Repo:
    """A git repository on `main` with an `origin` whose default branch is `trunk`."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.root = self.home / "work" / "repo"
        (self.root / "src").mkdir(parents=True)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.root, "switch", "-q", "-c", "feature")
        git(self.root, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")

    def check(self, command: str, cwd: Path | None = None) -> str | None:
        ctx = guard.Context(str(cwd or self.root), str(self.home))
        return guard.check_command(command, ctx)


class RmTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.tmp.cleanup)

    def test_blocks_root_home_and_repo_root(self) -> None:
        for command in (
            "rm -rf /",
            "rm -rf /*",
            "rm -fr ~",
            "rm -r -f ~/",
            "rm -Rf $HOME",
            'rm --recursive --force "${HOME}"/*',
            "rm -rf .",
            "rm -rf *",
            "rm -rf ../repo",
            "sudo rm -rf --no-preserve-root /",
            "cd src && rm -rf ..",
            "echo hi; rm -rf ~/work",
            "bash -c 'rm -rf ~'",
        ):
            with self.subTest(command=command):
                self.assertIsNotNone(self.repo.check(command))

    def test_passes_ordinary_deletes(self) -> None:
        for command in (
            "rm -rf build",
            "rm -rf src/*",
            "rm -rf ~/work/repo/node_modules",
            "rm -r ~",  # not forced: rm prompts or fails rather than guessing
            "rm -f ~/.cache/x",
            "rm -rf '~'",  # a directory literally named ~ in the repository
            "rm -rf -- -rf",
            "echo 'rm -rf /'",
            "git commit -m 'never rm -rf ~'",
            "cat <<EOF\nrm -rf /\nEOF\nls",
            "rm -rf $HOMEDIR",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.repo.check(command))

    def test_outside_a_repository_only_root_and_home_are_guarded(self) -> None:
        outside = self.repo.home / "scratch"
        outside.mkdir()
        self.assertIsNone(self.repo.check("rm -rf .", cwd=outside))
        self.assertIsNotNone(self.repo.check("rm -rf ..", cwd=outside))


class GitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.tmp.cleanup)

    def test_blocks_force_push_to_a_default_branch(self) -> None:
        for command in (
            "git push --force origin main",
            "git push -f origin trunk",  # the remote's HEAD
            "git push origin +master",
            "git push --force-with-lease origin feature:main",
            "git push -uf origin HEAD:refs/heads/main",
            "git push --force --all",
            "git -C . push --mirror --force origin",
        ):
            with self.subTest(command=command):
                self.assertIsNotNone(self.repo.check(command))

    def test_blocks_force_push_of_the_checked_out_default_branch(self) -> None:
        git(self.repo.root, "switch", "-q", "main")
        self.assertIsNotNone(self.repo.check("git push --force"))
        self.assertIsNotNone(self.repo.check("git push -f origin HEAD"))

    def test_passes_other_pushes(self) -> None:
        for command in (
            "git push origin main",
            "git push --force origin feature",
            "git push --force",  # the checked-out branch is `feature`
            "git push -o ci.skip --force-with-lease origin feature",
            "git push origin +feature:feature",
            "git push --all",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.repo.check(command))

    def test_reset_hard_is_refused_and_keep_is_not(self) -> None:
        self.assertIsNotNone(self.repo.check("git reset --hard origin/main"))
        self.assertIsNotNone(self.repo.check("git stash && git reset --hard"))
        self.assertIsNone(self.repo.check("git reset --keep origin/main"))
        self.assertIsNone(self.repo.check("git reset --soft HEAD~1"))

    def test_clean_force_is_refused_and_dry_run_is_not(self) -> None:
        for command in ("git clean -fdx", "git clean -f", "git clean --force -d"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.repo.check(command))
        for command in ("git clean -n -fdx", "git clean -ndx", "git clean --dry-run -f"):
            with self.subTest(command=command):
                self.assertIsNone(self.repo.check(command))


class RemediationTest(unittest.TestCase):
    """Each denial names a way forward, and that way forward passes the guard."""

    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.tmp.cleanup)

    def test_each_denial_and_its_remediation(self) -> None:
        pairs = [
            ("rm -rf ~", "specific paths", "rm -rf ~/work/repo/build"),
            ("git push --force origin main", "new branch", "git push --force origin feature"),
            ("git reset --hard origin/main", "git reset --keep", "git reset --keep origin/main"),
            ("git clean -fdx", "git clean -n", "git clean -n -dx"),
        ]
        for blocked, named, remedy in pairs:
            with self.subTest(blocked=blocked):
                reason = self.repo.check(blocked)
                self.assertIsNotNone(reason)
                self.assertIn(named, reason or "")
                self.assertIsNone(self.repo.check(remedy))


class ContractTest(unittest.TestCase):
    def test_claude_payload_is_denied_with_exit_2(self) -> None:
        done = run(
            "baseline",
            SCRIPT,
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "git reset --hard"},
            },
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("git reset --keep", done.stderr)
        decision = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")

    def test_copilot_payload_is_denied_in_its_dialect(self) -> None:
        done = run(
            "baseline",
            SCRIPT,
            {"toolName": "bash", "toolArgs": json.dumps({"command": "git clean -fdx"})},
        )
        self.assertEqual(done.returncode, 2)
        self.assertEqual(json.loads(done.stdout)["permissionDecision"], "deny")

    def test_codex_argv_command_is_read(self) -> None:
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": ["bash", "-lc", "git reset --hard"]},
        }
        self.assertEqual(run("baseline", SCRIPT, payload).returncode, 2)

    def test_passes_silently(self) -> None:
        for payload in (
            {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}},
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Read",
                "tool_input": {"command": "git reset --hard"},
            },
            "not json",
            {},
        ):
            with self.subTest(payload=payload):
                done = run("baseline", SCRIPT, payload)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_switch_off(self) -> None:
        payload = {"tool_name": "Bash", "tool_input": {"command": "git reset --hard"}}
        for value in ("destructive-command-guard", "all", "x, destructive-command-guard"):
            with self.subTest(value=value):
                done = run("baseline", SCRIPT, payload, env={"LLMCTL_HOOKS_OFF": value})
                self.assertEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
