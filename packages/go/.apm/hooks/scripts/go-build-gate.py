"""Stop hook: block the end of a turn while a changed Go module does not build or vet.

Runs `go build ./...` and `go vet ./...` in each module with uncommitted Go
changes, and nothing when there are none. Set GO_GATE_TESTS=1 to add
`go test -short ./...`. Set GO_GATE_SECONDS to change the total budget (default 150).

A failure is reported as `{"decision": "block", "reason": ...}` on stdout with
exit 0, which Claude Code and the Copilot CLI's agentStop read as "keep working".
The hook never exits 2: its output is the contract, and exit codes differ by harness.

Fails open: no git repository, no `go`, no module, a stop forced by an earlier
block (stop_hook_active), or a run that exceeds the budget all exit 0 without
blocking, so a slow or broken environment never traps the session.

Switch it off for a session with LLMCTL_HOOKS_OFF=go-build-gate
(comma-separated; `all` switches off every llmctl hook) in the harness's
environment.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

NAME = "go-build-gate"
DEFAULT_BUDGET_SECONDS = 150
GIT_TIMEOUT_SECONDS = 20
REASON_LIMIT = 4000
GO_INPUTS = ("go.mod", "go.sum", "go.work")


def switched_off(name: str) -> bool:
    off = {part.strip() for part in os.environ.get("LLMCTL_HOOKS_OFF", "").split(",")}
    return name in off or "all" in off


def budget_seconds() -> float:
    try:
        return float(os.environ.get("GO_GATE_SECONDS", DEFAULT_BUDGET_SECONDS))
    except ValueError:
        return DEFAULT_BUDGET_SECONDS


def git(project: Path, *args: str) -> str | None:
    """Stdout of a git command run in the project, or None when git cannot say."""
    try:
        result = subprocess.run(
            ["git", "-C", str(project), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def within(path: Path, project: Path) -> bool:
    return path == project or project in path.parents


def changed_go_paths(project: Path) -> list[Path] | None:
    """Uncommitted Go sources and module files inside the project, or None when git cannot say."""
    toplevel = git(project, "rev-parse", "--show-toplevel")
    status = git(project, "status", "--porcelain", "--untracked-files=all")
    if toplevel is None or status is None:
        return None
    # Porcelain paths are relative to the repository root, not to the directory git ran in.
    root = Path(toplevel.strip()).resolve()
    paths: list[Path] = []
    for line in status.splitlines():
        name = line[3:].split(" -> ")[-1].strip().strip('"')
        path = root / name
        if not within(path, project):
            continue
        if path.suffix == ".go" or path.name in GO_INPUTS:
            paths.append(path)
    return paths


def module_roots(paths: list[Path], project: Path) -> list[Path]:
    """The nearest go.mod directory above each changed path, searched no higher than the project."""
    roots: list[Path] = []
    for path in paths:
        directory = path.parent
        while True:
            if (directory / "go.mod").is_file():
                if directory not in roots:
                    roots.append(directory)
                break
            if directory == project or project not in directory.parents:
                break
            directory = directory.parent
    return roots


def run_step(args: list[str], cwd: Path, remaining: float) -> str | None:
    """Failure text for a step that fails. None on success, and None on timeout (fail open)."""
    try:
        result = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, timeout=remaining, check=False
        )
    except subprocess.TimeoutExpired:
        return None
    if result.returncode == 0:
        return None
    return f"`{' '.join(args)}` failed in {cwd}:\n{(result.stdout + result.stderr).strip()}"


def gate(project: Path) -> str | None:
    """The first failure to report, or None when every changed module passes."""
    paths = changed_go_paths(project)
    if not paths:
        return None
    steps = [["go", "build", "./..."], ["go", "vet", "./..."]]
    if os.environ.get("GO_GATE_TESTS") == "1":
        steps.append(["go", "test", "-short", "./..."])
    deadline = time.monotonic() + budget_seconds()
    for root in module_roots(paths, project):
        for step in steps:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            failure = run_step(step, root, remaining)
            if failure:
                return failure
    return None


def main() -> int:
    if switched_off(NAME):
        return 0
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(payload, dict) or payload.get("stop_hook_active"):
        return 0
    if shutil.which("go") is None:
        return 0
    project = Path(
        os.environ.get("CLAUDE_PROJECT_DIR") or str(payload.get("cwd") or Path.cwd())
    ).resolve()
    failure = gate(project)
    if failure is None:
        return 0
    reason = failure[:REASON_LIMIT] + "\nFix this before finishing."
    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
