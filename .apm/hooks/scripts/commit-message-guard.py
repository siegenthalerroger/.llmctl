"""PreToolUse hook (this repository only): refuse a commit subject the gate would refuse.

Reads the shell command from the hook payload. When it runs `git commit` with
a message (`-m`, `--message`, or Claude Code's `-m "$(cat <<'EOF' … EOF)"`
form), the first line is checked with `check_subject` from
`src/llmctl/core/commits.py`: the same function the `commits` gate runs, through
this repository's locked environment (`uv run --frozen`). A subject outside
the convention is denied with the gate's reason.

Only the subject's shape and type are checked here. Whether the scope names a
path the commit touched depends on what is staged when the commit runs, which
a command such as `git add x && git commit -m …` changes after this hook has
fired; the `commits` gate checks it on the pushed range instead.

Everything else passes silently: other commands, a commit with no message on
the command line (`-F`, an editor, `--no-edit`), a message built from
variables, a checkout that is not this repository, and a missing `uv`. The
hook sets no `onFailure`, so a failure lets the commit through; the gate is
the enforcement, this is the early warning.

Switch it off with LLMCTL_HOOKS_OFF=commit-message-guard in the harness's
environment.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "commit-message-guard"
HEREDOC = re.compile(r"^\$\(cat <<-?\s*['\"]?(\w+)['\"]?\n(.*)", re.DOTALL)
GIT_OPTS_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
CHECK = (
    "import sys; from llmctl.core.commits import check_subject; "
    "print(check_subject(sys.argv[1]) or '', end='')"
)
TIMEOUT = 20


def switched_off(name: str) -> bool:
    off = {part.strip() for part in os.environ.get("LLMCTL_HOOKS_OFF", "").split(",")}
    return name in off or "all" in off


def read_payload() -> dict:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def command_of(payload: dict) -> tuple[str, bool]:
    """(shell command, Copilot CLI dialect) from any payload shape."""
    native_cli = "toolArgs" in payload
    args = payload.get("toolArgs") if native_cli else payload.get("tool_input")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    command = args.get("command") if isinstance(args, dict) else None
    if isinstance(command, list):
        parts = [str(p) for p in command]
        command = parts[2] if len(parts) > 2 and parts[1] in {"-c", "-lc"} else shlex.join(parts)  # noqa: PLR2004
    return (command if isinstance(command, str) else ""), native_cli


def segments(command: str) -> list[list[str]]:
    """Each simple command as its words. Quoted newlines survive; bare ones split."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    out: list[list[str]] = [[]]
    try:
        for token in lexer:
            if token and set(token) <= set(";&|()\n"):
                out.append([])
            else:
                out[-1].append(token)
    except ValueError:  # unbalanced quotes: the shell will refuse it too
        return []
    return [words for words in out if words]


def commit_message(words: list[str]) -> str | None:
    """The `-m` message of a `git … commit` command, else None."""
    if not words or Path(words[0]).name != "git":
        return None
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in GIT_OPTS_WITH_ARG else 1
    if i >= len(words) or words[i] != "commit":
        return None
    args = words[i + 1 :]
    for j, word in enumerate(args):
        if word in {"-m", "--message"} and j + 1 < len(args):
            return args[j + 1]
        if word.startswith("--message="):
            return word.split("=", 1)[1]
        if word.startswith("-") and not word.startswith("--") and "m" in word:
            rest = word[word.index("m") + 1 :]
            if rest:
                return rest
            return args[j + 1] if j + 1 < len(args) else None
    return None


def subject_of(message: str) -> str | None:
    """The first line, or None when the message is built at run time."""
    if match := HEREDOC.match(message.strip()):
        message = match.group(2)
    elif "$(" in message or "`" in message or "$" in message:
        return None
    lines = [line for line in message.splitlines() if line.strip()]
    return lines[0].strip() if lines else None


def repo_root(cwd: str) -> Path | None:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    root = Path(done.stdout.strip()) if done.returncode == 0 else None
    return root if root and (root / "src" / "llmctl" / "core" / "commits.py").is_file() else None


def check_subject(root: Path, subject: str) -> str | None:
    uv = shutil.which("uv")
    if not uv:
        return None
    try:
        done = subprocess.run(
            [
                uv,
                "run",
                "--project",
                str(root),
                "--frozen",
                "--quiet",
                "python",
                "-c",
                CHECK,
                subject,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def main() -> int:
    if switched_off(NAME):
        return 0
    payload = read_payload()
    command, native_cli = command_of(payload)
    if "commit" not in command:
        return 0
    subjects = [
        s
        for words in segments(command)
        if (m := commit_message(words)) is not None and (s := subject_of(m))
    ]
    root = repo_root(str(payload.get("cwd") or Path.cwd())) if subjects else None
    if not root:
        return 0
    for subject in subjects:
        if reason := check_subject(root, subject):
            message = (
                f"[llmctl {NAME}] Blocked: commit subject {subject!r} breaks the convention: "
                f"{reason}. Write `<type>(<scope>): <description>` with a type from "
                "feat fix docs refactor chore test build ci (CONTRIBUTING.md#commit-convention)."
            )
            if native_cli:
                answer: dict = {"permissionDecision": "deny", "permissionDecisionReason": message}
            else:
                answer = {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": message,
                    }
                }
            print(json.dumps(answer))
            print(message, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
