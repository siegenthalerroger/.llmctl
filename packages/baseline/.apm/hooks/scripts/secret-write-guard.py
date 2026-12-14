"""PreToolUse hook: refuse a file write that would put a credential on disk.

Two rules, both fixed patterns with no entropy scoring:

- **env-file** — the call adds a line to `.env` or `.env.<anything>`, except
  the template names `.env.example`, `.env.sample`, `.env.template`,
  `.env.dist` and `.env.defaults`. An edit that only removes lines, an empty
  write and a patch that only deletes lines or the file all pass: taking a
  secret out is the remediation this guard asks for.
- **credential** — the text being written contains a private-key block (a
  `-----BEGIN … PRIVATE KEY-----` header followed by key material) or a token
  in one of the published formats in `TOKENS`. A match that contains
  `EXAMPLE`, `example` or a run of eight identical characters is a
  placeholder and passes, so AWS's documented `AKIAIOSFODNN7EXAMPLE` and
  `ghp_xxxx…` do not block.

Only text the call adds is read: a line of `new_string` that also appears in
`old_string` is not new, and a Codex `apply_patch` contributes its added lines
only, so removing a secret is never refused, from any file. Writes made
through the shell (`echo … > .env`) are not seen.

Answers like the destructive-command guard: a deny in the caller's dialect on
stdout and exit 2 with the reason on stderr. The matched value is never
echoed back.

Switch it off for a session with LLMCTL_HOOKS_OFF=secret-write-guard
(comma-separated; `all` switches off every llmctl hook) in the harness's
environment.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import PurePath

NAME = "secret-write-guard"
WRITE_TOOLS = {
    "write", "edit", "multiedit", "notebookedit", "apply_patch",
    "create", "str_replace_editor", "insert", "create_file", "replace_string_in_file",
}  # fmt: skip
ENV_TEMPLATES = {"example", "sample", "template", "dist", "defaults"}
PATH_KEYS = {"file_path", "path", "filePath", "notebook_path"}
REMOVED_KEYS = {"old_string", "old_str", "oldString"}
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.MULTILINE)

PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----[ \t]*\r?\n"
    r"(?:[\w-]+: [^\n]*\r?\n)*\s*"  # PEM headers such as Proc-Type, then a blank line
    r"[A-Za-z0-9+/=]{40,}"
)
# Published token formats, each with a fixed prefix and length.
TOKENS = {
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36}\b",
    "GitHub fine-grained token": r"\bgithub_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}\b",
    "GitLab token": r"\bglpat-[A-Za-z0-9_-]{20}\b",
    "AWS access key ID": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "Slack token": r"\bxox[abposr]-[0-9]{6,}-[0-9A-Za-z-]{10,}",
    "Anthropic API key": r"\bsk-ant-[a-z]+[0-9]{2}-[A-Za-z0-9_-]{80,}",
    "OpenAI API key": r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}"
    r"|\bsk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}\b",
    "Stripe live key": r"\b[rs]k_live_[0-9A-Za-z]{24,}\b",
    "npm token": r"\bnpm_[A-Za-z0-9]{36}\b",
    "PyPI token": r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}",
}
PATTERNS = [("private key", PRIVATE_KEY)] + [(k, re.compile(v)) for k, v in TOKENS.items()]
PLACEHOLDER = re.compile(r"EXAMPLE|example|(.)\1{7}")


def switched_off(name: str) -> bool:
    off = {part.strip() for part in os.environ.get("LLMCTL_HOOKS_OFF", "").split(",")}
    return name in off or "all" in off


def read_payload() -> dict:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def tool_call(payload: dict) -> tuple[str, dict, bool]:
    """(tool name, tool arguments, Copilot CLI dialect) from any payload shape."""
    native_cli = "toolArgs" in payload
    name = str(payload.get("tool_name") or payload.get("toolName") or "")
    args = payload.get("toolArgs") if native_cli else payload.get("tool_input")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    return name, args if isinstance(args, dict) else {}, native_cli


def deny(reason: str, native_cli: bool) -> int:
    if native_cli:
        answer: dict = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    else:
        answer = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    print(json.dumps(answer))
    print(reason, file=sys.stderr)
    return 2


def is_patch(text: str) -> bool:
    return text.lstrip().startswith("*** Begin Patch")


def patch_additions(patch: str) -> dict[str, list[str]]:
    """The lines a Codex patch adds, per file it names."""
    added: dict[str, list[str]] = {}
    current = None
    for line in patch.splitlines():
        if header := PATCH_PATH.match(line):
            current = header.group(1)
            added.setdefault(current, [])
        elif line.startswith("*** "):
            current = None if line.startswith("*** Delete File:") else current
        elif current is not None and line.startswith("+"):
            added[current].append(line[1:])
    return added


class Call:
    """What one tool call writes: target paths, and added and removed text."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        self.new: list[str] = []
        self.old: list[str] = []
        self.patches: dict[str, list[str]] = {}

    def walk(self, args: object, key: str = "") -> Call:
        if isinstance(args, dict):
            for k, v in args.items():
                self.walk(v, k)
        elif isinstance(args, list):  # including Codex's argv form ["apply_patch", "<patch>"]
            for item in args:
                self.walk(item, key)
        elif isinstance(args, str):
            if key in PATH_KEYS:
                self.paths.append(args)
            elif key in REMOVED_KEYS:
                self.old.append(args)
            elif is_patch(args):
                for path, lines in patch_additions(args).items():
                    self.patches.setdefault(path, []).extend(lines)
            else:
                self.new.append(args)
        return self

    def added_lines(self) -> list[str]:
        """Non-blank lines of the new text that the removed text does not already hold."""
        remaining = Counter(line.strip() for text in self.old for line in text.splitlines())
        added = []
        for text in self.new:
            for line in text.splitlines():
                if not line.strip():
                    continue
                if remaining[line.strip()]:
                    remaining[line.strip()] -= 1
                else:
                    added.append(line)
        return added

    def texts(self) -> list[str]:
        """The added text to scan for credentials, a block per source."""
        return ["\n".join(self.added_lines())] + [
            "\n".join(lines) for lines in self.patches.values()
        ]

    def env_files_written(self) -> list[str]:
        hits = [p for p in self.paths if env_file(p)] if self.added_lines() else []
        hits += [
            p for p, lines in self.patches.items() if env_file(p) and any(map(str.strip, lines))
        ]
        return hits


def env_file(path: str) -> bool:
    name = PurePath(path.replace("\\", "/")).name
    if name == ".env":
        return True
    return name.startswith(".env.") and name[5:].lower() not in ENV_TEMPLATES


def credential(text: str) -> str | None:
    for label, pattern in PATTERNS:
        for match in pattern.finditer(text):
            if not PLACEHOLDER.search(match.group(0)):
                return label
    return None


def check(args: dict) -> str | None:
    call = Call().walk(args)
    for path in call.env_files_written():
        return (
            f"`{PurePath(path).name}` holds secrets and is not written by an agent. "
            "Write the variable names to `.env.example` with placeholder values, "
            "and let the user fill in the real file. Removing lines from it is allowed."
        )
    for text in call.texts():
        if label := credential(text):
            return (
                f"the content contains what looks like a real {label}. "
                "Reference it through an environment variable or a secret store instead "
                "of writing the value into a file."
            )
    return None


def main() -> int:
    if switched_off(NAME):
        return 0
    name, args, native_cli = tool_call(read_payload())
    if name and name.lower() not in WRITE_TOOLS:
        return 0
    found = check(args)
    if not found:
        return 0
    reason = f"[llmctl {NAME}] Blocked: {found} (Switch-off: LLMCTL_HOOKS_OFF={NAME}.)"
    return deny(reason, native_cli)


if __name__ == "__main__":
    sys.exit(main())
