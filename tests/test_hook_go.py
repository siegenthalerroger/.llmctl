"""The Go hooks: go-format (PostToolUse) and go-build-gate (Stop).

Fake `goimports`, `gofmt` and `go` binaries stand in for the toolchain on a
PATH that holds nothing else, so no Go installation is needed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.hook_support import run

MODULE = "module example.com/svc\n\ngo 1.22\n"
SOURCE = "package svc\n"


def fake(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


class GoHookCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = (self.dir / "project").resolve()
        self.root.mkdir()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.empty = self.dir / "empty"
        self.empty.mkdir()
        self.log = self.dir / "calls.log"

    def environment(self, path: Path | None = None, **extra: str) -> dict[str, str]:
        """The hooks' whole environment: nothing from the developer's shell leaks in."""
        return {
            "PATH": str(path or self.bin),
            "CLAUDE_PROJECT_DIR": str(self.root),
            "LLMCTL_HOOKS_OFF": "",
            "GOPATH": str(self.dir / "gopath"),
            "GOBIN": "",
            "FAKE_LOG": str(self.log),
            **extra,
        }

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


class GoFormatTest(GoHookCase):
    def setUp(self) -> None:
        super().setUp()
        self.source = (self.root / "pkg" / "mod.go").resolve()
        self.source.parent.mkdir()
        self.source.write_text(SOURCE, encoding="utf-8")
        fake(self.bin, "goimports", 'echo "goimports $*" >> "$FAKE_LOG"')
        fake(self.bin, "gofmt", 'echo "gofmt $*" >> "$FAKE_LOG"')

    def hook(self, payload: dict | str, env: dict[str, str] | None = None):
        return run("go", "go-format.py", payload, env or self.environment())

    def claude_edit(self, path: Path) -> dict:
        return {
            "hook_event_name": "PostToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(path)},
            "cwd": str(self.root),
        }

    def test_formats_a_go_file_named_by_a_claude_edit(self) -> None:
        done = self.hook(self.claude_edit(self.source))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [f"goimports -w {self.source}"])

    def test_non_go_edit_is_a_no_op(self) -> None:
        notes = self.root / "notes.md"
        notes.write_text("# notes\n", encoding="utf-8")
        done = self.hook(self.claude_edit(notes))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [])

    def test_copilot_tool_args_json_string_finds_the_file(self) -> None:
        payload = {"toolName": "edit", "toolArgs": json.dumps({"path": str(self.source)})}
        done = self.hook(payload)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [f"goimports -w {self.source}"])

    def test_codex_apply_patch_finds_the_file(self) -> None:
        patch = "*** Begin Patch\n*** Update File: pkg/mod.go\n@@\n+x\n*** End Patch"
        payload = {
            "hook_event_name": "PostToolUse",
            "tool_name": "apply_patch",
            "cwd": str(self.root),
            "tool_input": {"command": patch},
        }
        self.hook(payload)
        self.assertEqual(self.calls(), [f"goimports -w {self.source}"])

    def test_files_outside_the_project_are_left_alone(self) -> None:
        outside = self.dir / "elsewhere.go"
        outside.write_text(SOURCE, encoding="utf-8")
        self.hook(self.claude_edit(outside))
        self.assertEqual(self.calls(), [])

    def test_gofmt_is_used_when_goimports_is_absent(self) -> None:
        (self.bin / "goimports").unlink()
        self.hook(self.claude_edit(self.source))
        self.assertEqual(self.calls(), [f"gofmt -w {self.source}"])

    def test_switch_off_by_name_and_by_all(self) -> None:
        for value in ("go-format", "ruff-format,go-format", "all"):
            with self.subTest(value=value):
                self.hook(self.claude_edit(self.source), self.environment(LLMCTL_HOOKS_OFF=value))
                self.assertEqual(self.calls(), [])

    def test_missing_formatter_is_a_silent_no_op(self) -> None:
        done = self.hook(self.claude_edit(self.source), self.environment(self.empty))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [])

    def test_formatter_failure_goes_back_as_context_not_a_block(self) -> None:
        fake(self.bin, "goimports", 'echo "expected declaration, found x" >&2\nexit 1')
        done = self.hook(self.claude_edit(self.source))
        self.assertEqual(done.returncode, 0)
        answer = json.loads(done.stdout)
        self.assertNotIn("decision", answer)
        context = answer["hookSpecificOutput"]["additionalContext"]
        self.assertIn("could not format", context)
        self.assertIn("expected declaration", context)

    def test_copilot_failure_is_reported_at_the_top_level(self) -> None:
        fake(self.bin, "goimports", "echo bad >&2\nexit 1")
        payload = {"toolName": "edit", "toolArgs": json.dumps({"path": str(self.source)})}
        answer = json.loads(self.hook(payload).stdout)
        self.assertIn("could not format", answer["additionalContext"])


class GoBuildGateTest(GoHookCase):
    def setUp(self) -> None:
        super().setUp()
        git = shutil.which("git")
        if git is None:
            self.skipTest("git is not on PATH")
        # The hook reads changes through git, so the restricted PATH still needs it.
        (self.bin / "git").symlink_to(git)
        self.git("init", "-q")
        module = self.root / "svc"
        module.mkdir()
        (module / "go.mod").write_text(MODULE, encoding="utf-8")
        (module / "main.go").write_text(SOURCE, encoding="utf-8")
        fake(self.bin, "go", 'echo "go $*" >> "$FAKE_LOG"\nexit "${FAKE_GO_STATUS:-0}"')

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, check=True)

    def hook(self, env: dict[str, str] | None = None, payload: dict | None = None):
        body = {"hook_event_name": "Stop", "cwd": str(self.root), **(payload or {})}
        return run("go", "go-build-gate.py", body, env or self.environment())

    def test_builds_and_vets_a_changed_module(self) -> None:
        done = self.hook()
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), ["go build ./...", "go vet ./..."])

    def test_no_changes_means_no_go_run(self) -> None:
        (self.root / "README.md").write_text("docs\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init")
        self.assertEqual(self.hook().stdout, "")
        self.assertEqual(self.calls(), [])

    def test_tests_run_only_with_go_gate_tests(self) -> None:
        self.hook(self.environment(GO_GATE_TESTS="1"))
        self.assertEqual(self.calls()[-1], "go test -short ./...")

    def test_failure_is_reported_as_a_block_with_exit_zero(self) -> None:
        fake(self.bin, "go", 'echo "svc/main.go:3: undefined: x" >&2\nexit 1')
        done = self.hook()
        self.assertEqual(done.returncode, 0)
        answer = json.loads(done.stdout)
        self.assertEqual(answer["decision"], "block")
        self.assertIn("undefined: x", answer["reason"])

    def test_fails_open_when_go_is_absent(self) -> None:
        done = self.hook(self.environment(self.empty))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [])

    def test_a_stop_forced_by_an_earlier_block_is_not_re_checked(self) -> None:
        done = self.hook(payload={"stop_hook_active": True})
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [])

    def test_a_directory_that_is_not_a_repository_fails_open(self) -> None:
        plain = self.dir / "plain"
        plain.mkdir()
        done = self.hook(self.environment(CLAUDE_PROJECT_DIR=str(plain)), {"cwd": str(plain)})
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [])

    def test_a_session_started_below_the_repository_root_still_gates_its_module(self) -> None:
        # Porcelain paths are relative to the repository root, so they must not be
        # joined onto a launch directory that sits below it.
        services = self.root / "services"
        module = services / "a"
        module.mkdir(parents=True)
        (module / "go.mod").write_text(MODULE, encoding="utf-8")
        (module / "a.go").write_text(SOURCE, encoding="utf-8")
        fake(self.bin, "go", 'echo "go $* in $PWD" >> "$FAKE_LOG"')
        done = self.hook(self.environment(CLAUDE_PROJECT_DIR=str(services)), {"cwd": str(services)})
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [f"go build ./... in {module}", f"go vet ./... in {module}"])

    def test_a_changed_module_outside_the_launch_directory_is_left_alone(self) -> None:
        services = self.root / "services"
        services.mkdir()
        done = self.hook(self.environment(CLAUDE_PROJECT_DIR=str(services)), {"cwd": str(services)})
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.calls(), [])

    def test_switch_off(self) -> None:
        for value in ("go-build-gate", "all"):
            with self.subTest(value=value):
                self.hook(self.environment(LLMCTL_HOOKS_OFF=value))
                self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
