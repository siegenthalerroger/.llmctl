"""PostToolUse hook: format an edited Python file with the project's ruff.

Runs `ruff format` on every edited `.py` or `.pyi` file whose project uses
ruff, from that project's root so its configuration applies, exclusions
included (ruff ignores them for a path it is given by name). A project uses
ruff when a `ruff.toml`, `.ruff.toml` or a `pyproject.toml` with a
`[tool.ruff` table sits in the file's directory or above it, up to the
repository root. The binary is the project's `.venv` copy, else `ruff` on
PATH; nothing is installed or downloaded.

Silent when it formats, and a silent no-op when the project does not use
ruff or no ruff binary is found. When ruff fails (a syntax error, usually) its
message goes back to the model as context; nothing is ever blocked.

Switch it off for a session with LLMCTL_HOOKS_OFF=ruff-format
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

NAME = "ruff-format"
SUFFIXES = {".py", ".pyi"}
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.MULTILINE)
TIMEOUT = 15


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


def uses_ruff(directory: Path) -> bool:
    if (directory / "ruff.toml").is_file() or (directory / ".ruff.toml").is_file():
        return True
    pyproject = directory / "pyproject.toml"
    try:
        return pyproject.is_file() and "[tool.ruff" in pyproject.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def project_root(path: Path) -> Path | None:
    """The nearest directory above `path` configuring ruff, stopping at a repository root."""
    for directory in path.parents:
        if uses_ruff(directory):
            return directory
        if (directory / ".git").exists():
            return None
    return None


def ruff_binary(root: Path) -> str | None:
    for candidate in (root / ".venv" / "bin" / "ruff", root / ".venv" / "Scripts" / "ruff.exe"):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("ruff")


def format_file(path: Path) -> str | None:
    """Format `path`; the failure to report, or None."""
    root = project_root(path)
    ruff = ruff_binary(root) if root else None
    if not root or not ruff:
        return None
    try:
        done = subprocess.run(
            [ruff, "format", "--force-exclude", str(path)],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0:
        return None
    return (done.stderr or done.stdout).strip() or f"ruff exited {done.returncode}"


def main() -> int:
    if switched_off(NAME):
        return 0
    paths, native_cli = edited_paths(read_payload())
    failures = [
        f"{path.name}: {failure}"
        for path in paths
        if path.suffix in SUFFIXES and path.is_file() and (failure := format_file(path))
    ]
    if not failures:
        return 0
    message = f"[llmctl {NAME}] ruff could not format the file just edited:\n" + "\n".join(failures)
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
