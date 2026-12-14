"""PostToolUse hook: run the Mermaid static checks on an edited Markdown file.

Usage: mermaid-check.py <path to check-mermaid.mjs>

Runs `node check-mermaid.mjs --static <file>` on every edited `.md`,
`.markdown`, `.mmd` or `.mermaid` file that holds a Mermaid block, and reports
its errors to the model. Warnings, clean runs and files without a block stay
silent. The check is static because a render with `mmdc` starts a browser per
block (about a second each); the authoring-mermaid-diagrams skill keeps the
render as its own step.

Silent no-op when `node` is not on PATH or the checker cannot be found. Never
blocks anything: the edit has already happened, and the report arrives as
feedback (`decision: "block"` with a reason for Claude Code and Codex, which
both treat it as feedback after the tool ran; a top-level `additionalContext`
for the Copilot CLI, which ignores `decision` here).

Switch it off for a session with LLMCTL_HOOKS_OFF=mermaid-check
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

NAME = "mermaid-check"
SUFFIXES = {".md", ".markdown", ".mmd", ".mermaid"}
BLOCK = re.compile(r"^\s*(?:```+|~~~+)\s*mermaid\b", re.IGNORECASE | re.MULTILINE)
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.MULTILINE)
BUNDLED = Path("skills") / "authoring-mermaid-diagrams" / "scripts" / "check-mermaid.mjs"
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


def feedback(message: str, native_cli: bool) -> dict:
    if native_cli:
        return {"additionalContext": message}
    return {"decision": "block", "reason": message}


def checker(argument: str | None) -> Path | None:
    """The checker named on the command line, or its copy inside a plugin bundle."""
    if argument and Path(argument).is_file():
        return Path(argument)
    root = os.environ.get("PLUGIN_ROOT") or os.environ.get("CLAUDE_PLUGIN_ROOT")
    if root and (bundled := Path(root) / BUNDLED).is_file():
        return bundled
    return None


def has_diagram(path: Path) -> bool:
    if path.suffix.lower() not in SUFFIXES:
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return path.suffix.lower() in {".mmd", ".mermaid"} or bool(BLOCK.search(text))


def main(argv: list[str]) -> int:
    if switched_off(NAME):
        return 0
    paths, native_cli = edited_paths(read_payload())
    files = [p for p in paths if has_diagram(p)]
    node = shutil.which("node")
    script = checker(argv[0] if argv else None)
    if not files or not node or not script:
        return 0
    try:
        done = subprocess.run(
            [node, str(script), "--static", *map(str, files)],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 0
    errors = [line for line in done.stdout.splitlines() if line.startswith("ERROR")]
    errors += [line for line in done.stderr.splitlines() if line.startswith("ERROR")]
    if done.returncode != 1 or not errors:
        return 0
    message = "\n".join(
        [
            f"[llmctl {NAME}] Mermaid errors in the file just edited "
            "(see the authoring-mermaid-diagrams skill):",
            *(f"  - {line.removeprefix('ERROR').strip()}" for line in errors),
        ]
    )
    print(json.dumps(feedback(message, native_cli)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
