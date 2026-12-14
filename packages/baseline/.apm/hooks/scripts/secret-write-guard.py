"""PreToolUse hook: refuse a file write that would put a credential on disk.

Two rules, both fixed patterns with no entropy scoring:

- **env-file** — the target is `.env` or `.env.<anything>`, except the
  template names `.env.example`, `.env.sample`, `.env.template`, `.env.dist`
  and `.env.defaults`.
- **credential** — the text being written contains a private-key block (a
  `-----BEGIN … PRIVATE KEY-----` header followed by key material) or a token
  in one of the published formats in `TOKENS`. A match that contains
  `EXAMPLE`, `example` or a run of eight identical characters is a
  placeholder and passes, so AWS's documented `AKIAIOSFODNN7EXAMPLE` and
  `ghp_xxxx…` do not block.

Only text the call adds is read: `old_string` is skipped and a Codex
`apply_patch` contributes its added lines only, so removing a secret is never
refused. Writes made through the shell (`echo … > .env`) are not seen.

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


def added_lines(patch: str) -> str:
    return "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))


def written(args: object, key: str = "") -> tuple[list[str], list[str]]:
    """(target paths, text being added) from the tool arguments, recursively."""
    if isinstance(args, dict):
        paths: list[str] = []
        texts: list[str] = []
        for k, v in args.items():
            p, t = written(v, k)
            paths += p
            texts += t
        return paths, texts
    if isinstance(args, list):  # including Codex's argv form ["apply_patch", "<patch>"]
        paths, texts = [], []
        for item in args:
            p, t = written(item, key)
            paths += p
            texts += t
        return paths, texts
    if not isinstance(args, str) or key in REMOVED_KEYS:
        return [], []
    if key in PATH_KEYS:
        return [args], []
    if is_patch(args):
        return PATCH_PATH.findall(args), [added_lines(args)]
    return [], [args]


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
    paths, texts = written(args)
    for path in paths:
        if env_file(path):
            return (
                f"`{PurePath(path).name}` holds secrets and is not written by an agent. "
                "Write the variable names to `.env.example` with placeholder values, "
                "and let the user fill in the real file."
            )
    for text in texts:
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
