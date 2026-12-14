"""The repository's commit-message guard: the gate's subject rule, before the commit."""

from __future__ import annotations

import json
import shutil
import unittest

from tests.hook_support import load, run
from tests.support import ROOT

guard = load("root", "commit-message-guard.py")
SCRIPT = "commit-message-guard.py"


def bash(command: str) -> dict:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "cwd": str(ROOT),
        "tool_input": {"command": command},
    }


HEREDOC_GOOD = "git commit -m \"$(cat <<'EOF'\nfeat(baseline): add a hook\n\nBody.\nEOF\n)\""
HEREDOC_BAD = "git commit -m \"$(cat <<'EOF'\nAdd a hook\n\nBody.\nEOF\n)\""


class SubjectTest(unittest.TestCase):
    def subjects(self, command: str) -> list[str | None]:
        found = []
        for words in guard.segments(command):
            message = guard.commit_message(words)
            if message is not None:
                found.append(guard.subject_of(message))
        return found

    def test_reads_every_message_form(self) -> None:
        cases = {
            "git commit -m 'fix: x'": "fix: x",
            "git commit -am 'fix: x'": "fix: x",
            "git commit --message='fix: x'": "fix: x",
            "git commit -m'fix: x'": "fix: x",
            "git -C sub commit --amend -m 'fix: x'": "fix: x",
            "git add a && git commit -m 'fix: x' && git push": "fix: x",
            HEREDOC_GOOD: "feat(baseline): add a hook",
        }
        for command, subject in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.subjects(command), [subject])

    def test_ignores_what_it_cannot_read(self) -> None:
        for command in (
            "git commit",
            "git commit -F msg.txt",
            "git commit --amend --no-edit",
            'git commit -m "$MSG"',
            "echo git commit -m 'bad'",
            "git log --grep commit",
        ):
            with self.subTest(command=command):
                self.assertIn(self.subjects(command), ([], [None]))


@unittest.skipUnless(shutil.which("uv"), "uv is not on PATH")
class ContractTest(unittest.TestCase):
    def test_denies_a_bad_subject_with_the_gate_reason(self) -> None:
        for command in ("git commit -m 'Add a hook'", "git commit -m 'feature: x'", HEREDOC_BAD):
            with self.subTest(command=command):
                done = run("root", SCRIPT, bash(command))
                self.assertEqual(done.returncode, 2)
                self.assertIn("breaks the convention", done.stderr)
                answer = json.loads(done.stdout)["hookSpecificOutput"]
                self.assertEqual(answer["permissionDecision"], "deny")

    def test_passes_good_subjects_and_other_commands(self) -> None:
        for command in ("git commit -m 'fix(tooling): x'", HEREDOC_GOOD, "ls", "git status"):
            with self.subTest(command=command):
                done = run("root", SCRIPT, bash(command))
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_passes_outside_this_repository(self) -> None:
        payload = {**bash("git commit -m 'Add a hook'"), "cwd": "/"}
        self.assertEqual(run("root", SCRIPT, payload).returncode, 0)

    def test_copilot_dialect_and_switch_off(self) -> None:
        payload = {"toolName": "bash", "toolArgs": json.dumps({"command": "git commit -m 'bad'"})}
        payload["cwd"] = str(ROOT)
        done = run("root", SCRIPT, payload)
        self.assertEqual(json.loads(done.stdout)["permissionDecision"], "deny")
        off = run("root", SCRIPT, bash("git commit -m 'bad'"), env={"LLMCTL_HOOKS_OFF": "all"})
        self.assertEqual(off.returncode, 0)


if __name__ == "__main__":
    unittest.main()
