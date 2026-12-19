"""PostToolUse hook: format an edited Go file with goimports, or gofmt when goimports is absent.

Runs `goimports -w` (else `gofmt -w`) on every edited `.go` file inside the
project, and only on the files the edit named. The binary is looked up on PATH,
then in GOBIN and GOPATH/bin, since GUI-launched harnesses often miss ~/go/bin.
Nothing is installed or downloaded.

Silent when it formats, and a silent no-op when the edit touched no Go file or
neither formatter is found. When a formatter fails (a syntax error, usually) its
message goes back to the model as context; nothing is ever blocked.

Switch it off for a session with LLMCTL_HOOKS_OFF=go-format
(comma-separated; `all` switches off every llmctl hook) in the harness's
environment.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "go-format"
SUFFIXES = {".go"}
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.MULTILINE)
TIMEOUT = 15
REPORT_LIMIT = 3000


def switched_off(name: str) -> bool:
    off = {part.strip() for part in os.environ.get("LLMCTL_HOOKS_OFF", "").split(",")}
    return name in off or "all" in off


def read_payload() -> dict:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def edited_paths(payload: dict) -> tuple[list[Path], bool]:
    """The files a PostToolUse event edited, and whether it came from the Copilot CLI.

    Claude Code sends `tool_input.file_path`; the Copilot CLI `toolArgs`, a
    JSON string with `path`; Codex an `apply_patch` whose file names sit on
    its `*** Add File:` / `*** Update File:` / `*** Move to:` lines.
    """
    native_cli = "toolArgs" in payload
    args = payload.get("toolArgs") if native_cli else payload.get("tool_input")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    if not isinstance(args, dict):
        return [], native_cli
    path = args.get("file_path") or args.get("path") or args.get("filePath")
    if isinstance(path, str) and path:
        names = [path]
    else:
        patch = args.get("command") or args.get("input") or args.get("patch")
        if isinstance(patch, list):
            patch = "\n".join(str(part) for part in patch)
        names = PATCH_PATH.findall(patch) if isinstance(patch, str) else []
    cwd = Path(str(payload.get("cwd") or Path.cwd()))
    return [cwd / name for name in names], native_cli


def project_root(payload: dict) -> Path:
    """Bounds the files touched.

    Copilot and Codex may not set CLAUDE_PROJECT_DIR, so the payload cwd stands in.
    """
    base = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or Path.cwd()
    return Path(str(base)).resolve()


def go_files(paths: list[Path], root: Path) -> list[Path]:
    found: list[Path] = []
    for path in (p.resolve() for p in paths):
        inside = path == root or root in path.parents
        if path.suffix in SUFFIXES and path.is_file() and inside and path not in found:
            found.append(path)
    return found


def formatter() -> list[str] | None:
    """`goimports -w` when found, else `gofmt -w`.

    The lookups are literal calls so install-doctor can find the tools by reading this file.
    """
    gopath = os.environ.get("GOPATH") or str(Path.home() / "go")
    search = os.pathsep.join(
        part
        for part in (
            os.environ.get("PATH", ""),
            os.environ.get("GOBIN", ""),
            str(Path(gopath) / "bin"),
        )
        if part
    )
    if exe := shutil.which("goimports", path=search):
        return [exe, "-w"]
    if exe := shutil.which("gofmt", path=search):
        return [exe, "-w"]
    return None


def format_file(command: list[str], path: Path) -> str | None:
    """Format `path`; the failure to report, or None."""
    try:
        done = subprocess.run(
            [*command, str(path)],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"{path.name}: formatter timed out after {TIMEOUT}s"
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0:
        return None
    detail = (done.stderr or done.stdout).strip() or f"exited {done.returncode}"
    return f"{path.name}: {detail[:REPORT_LIMIT]}"


def main() -> int:
    if switched_off(NAME):
        return 0
    payload = read_payload()
    paths, native_cli = edited_paths(payload)
    targets = go_files(paths, project_root(payload))
    command = formatter() if targets else None
    if not targets or command is None:
        return 0
    failures = [failure for path in targets if (failure := format_file(command, path))]
    if not failures:
        return 0
    message = (
        f"[llmctl {NAME}] {Path(command[0]).name} could not format the file just edited "
        "(probable syntax error; the file was left as written):\n" + "\n".join(failures)
    )
    if native_cli:
        answer: dict = {"additionalContext": message}
    else:
        answer = {
            "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": message}
        }
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
