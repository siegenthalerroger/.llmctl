"""PreToolUse hook: refuse a short list of shell commands that destroy work.

Reads the hook payload on stdin and denies the call when any command in it
matches one of four rules. Everything else passes silently.

- **rm-protected** — `rm` with recursive and force flags whose operand is
  `/`, the home directory, the git repository root, or a directory containing
  one of them; `/*`, `~/*` and a bare `*` there count as the directory.
  Deliberate route: the user runs it.
- **push-force-default** — `git push` with `--force`, `-f`,
  `--force-with-lease` or a `+refspec` whose destination is the remote's
  default branch, `main` or `master` (`--all`, `--mirror` and `--branches`
  included). Deliberate route: push a new branch, or the user runs it.
- **reset-hard** — `git reset --hard`. Deliberate route:
  `git reset --keep <commit>`, which refuses to discard uncommitted changes.
- **clean-force** — `git clean` with `-f` and without `-n`. Deliberate route:
  `git clean -n` to list, then remove the named paths.

The rules read the command text, never the repository's state: a compound
command such as `git stash && git reset --hard` runs its first half before the
second, so a dirty-tree check made when the hook fires would be wrong about
it. `git reset --hard` is refused outright because `--keep` does the same job
whenever nothing would be lost.

This is a seatbelt against a mistaken command, not a sandbox. It splits the
command on `;`, `&&`, `||`, `|`, `&`, parentheses and newlines, skips heredoc
bodies, follows `cd <dir>` between parts and looks inside `sh -c`/`bash -c`,
but it does not evaluate variables other than `$HOME`, `eval`, functions,
aliases or scripts.

Answers in the dialect it was asked in: Claude Code and Codex send
`hook_event_name` and read `hookSpecificOutput.permissionDecision`; Copilot
CLI sends `toolArgs` and reads a top-level `permissionDecision`. A denial also
exits 2 with the reason on stderr, which every one of them treats as a block.

Switch it off for a session with LLMCTL_HOOKS_OFF=destructive-command-guard
(comma-separated; `all` switches off every llmctl hook) in the harness's
environment.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

NAME = "destructive-command-guard"
SHELL_TOOLS = {"bash", "shell", "exec_command", "local_shell", "run_in_terminal", "terminal"}
OPERATORS = (";;", "&&", "||", ";", "&", "|", "(", ")", "\n")
PREFIXES = {"sudo", "command", "builtin", "exec", "nice", "nohup", "time", "env", "doas"}
GIT_OPTS_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}
PUSH_OPTS_WITH_ARG = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
DEFAULT_BRANCHES = {"main", "master"}
FORCE_PUSH = {"--force", "--force-with-lease"}
MAX_NESTING = 2  # sh -c inside sh -c


# --- the hook contract --------------------------------------------------------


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


# --- reading the command --------------------------------------------------------


class Word(str):
    """A shell word after quote removal; `glob` is True when it held an unquoted `*`."""

    glob: bool = False


def tokens(text: str, home: str) -> Iterator[str]:
    """Shell words (as Word) and control operators (as str), heredoc bodies skipped.

    Quote removal, backslash escapes, an unquoted leading `~` and `$HOME` or
    `${HOME}` outside single quotes are applied; nothing else is expanded.
    """
    i, n = 0, len(text)
    heredocs: list[tuple[str, bool]] = []
    while i < n:
        c = text[i]
        if c in " \t\r":
            i += 1
            continue
        if c == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "\n" and heredocs:
            i = skip_heredocs(text, i + 1, heredocs)
            heredocs.clear()
            yield "\n"
            continue
        if text.startswith("<<", i) and not text.startswith("<<<", i):
            i += 2
            strip_tabs = i < n and text[i] == "-"
            i += 1 if strip_tabs else 0
            while i < n and text[i] in " \t":
                i += 1
            start = i
            while i < n and text[i] not in " \t\n;&|()<>":
                i += 1
            heredocs.append((text[start:i].strip("'\""), strip_tabs))
            continue
        op = next((o for o in OPERATORS if text.startswith(o, i)), None)
        if op:
            i += len(op)
            yield op
            continue
        if c in "<>":
            i += 1
            continue
        word, glob, i = read_word(text, i, home)
        yield word_of(word, glob)


def skip_heredocs(text: str, i: int, heredocs: list[tuple[str, bool]]) -> int:
    """The index after the bodies of `heredocs`, which start at `i`."""
    n = len(text)
    for delimiter, strip_tabs in heredocs:
        while i < n:
            end = text.find("\n", i)
            end = n if end == -1 else end
            line = text[i:end]
            i = end + 1
            if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                break
    return i


def read_word(text: str, i: int, home: str) -> tuple[str, bool, int]:
    n, out, glob, start = len(text), [], False, i
    while i < n and text[i] not in " \t\r\n;&|()<>":
        c = text[i]
        if c == "\\" and i + 1 < n:
            out.append(text[i + 1])
            i += 2
        elif c == "'":
            end = text.find("'", i + 1)
            end = n if end == -1 else end
            out.append(text[i + 1 : end])
            i = end + 1
        elif c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n and text[i + 1] in '"\\$`':
                    out.append(text[i + 1])
                    i += 2
                    continue
                if (var := home_var(text, i)) is not None:
                    out.append(home)
                    i += var
                    continue
                out.append(text[i])
                i += 1
            i += 1
        elif c == "~" and i == start and (i + 1 >= n or text[i + 1] in "/ \t\n;&|)"):
            out.append(home)
            i += 1
        elif (var := home_var(text, i)) is not None:
            out.append(home)
            i += var
        else:
            glob = glob or c == "*"
            out.append(c)
            i += 1
    return "".join(out), glob, i


def home_var(text: str, i: int) -> int | None:
    """The length of a `$HOME` or `${HOME}` reference at `i`, else None."""
    if text.startswith("${HOME}", i):
        return 7
    if text.startswith("$HOME", i) and not (
        i + 5 < len(text) and (text[i + 5].isalnum() or text[i + 5] == "_")
    ):
        return 5
    return None


def word_of(value: str, glob: bool) -> Word:
    word = Word(value)
    word.glob = glob
    return word


def segments(text: str, home: str) -> Iterator[list[Word]]:
    """Each simple command in `text`, as its words, in order."""
    current: list[Word] = []
    for token in tokens(text, home):
        if isinstance(token, Word):
            current.append(token)
        elif current:
            yield current
            current = []
    if current:
        yield current


def strip_prefixes(words: list[Word]) -> list[Word]:
    """Drop `VAR=value` assignments and wrappers such as `sudo` before the command."""
    i = 0
    while i < len(words):
        word = words[i]
        if "=" in word and not word.startswith("-") and word.split("=", 1)[0].isidentifier():
            i += 1
        elif PurePosixPath(word).name in PREFIXES:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 1
        else:
            break
    return words[i:]


# --- the rules -------------------------------------------------------------------


class Context:
    """Where the command runs, and the paths it must not delete."""

    def __init__(self, cwd: str, home: str) -> None:
        self.cwd = cwd
        self.home = home

    def repo_root(self, cwd: str) -> str | None:
        return git_output(cwd, "rev-parse", "--show-toplevel")


def git_output(cwd: str, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=3, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and out else None


def short_flags(word: str) -> str:
    return word[1:] if word.startswith("-") and not word.startswith("--") else ""


def check_rm(args: list[Word], cwd: str, ctx: Context) -> str | None:
    recursive = force = False
    operands: list[Word] = []
    options_done = False
    for word in args:
        if options_done or not word.startswith("-") or word == "-":
            operands.append(word)
        elif word == "--":
            options_done = True
        else:
            recursive = (
                recursive or word == "--recursive" or bool(set(short_flags(word)) & set("rR"))
            )
            force = force or word == "--force" or "f" in short_flags(word)
    if not (recursive and force):
        return None
    protected = {"/": "/", os.path.normpath(ctx.home): "the home directory"}
    root = ctx.repo_root(cwd)
    if root:
        protected.setdefault(os.path.normpath(root), "the repository root")
    for operand in operands:
        target = operand
        if operand.glob and PurePosixPath(operand).name == "*":
            target = Word(str(PurePosixPath(operand).parent))
        path = os.path.normpath(Path(cwd) / target)
        for guarded, label in protected.items():
            if path == guarded or guarded.startswith(path.rstrip("/") + "/"):
                what = label if path == guarded else f"a directory containing {label}"
                return (
                    f"`rm` would recursively delete {what} ({path}). "
                    "Delete the specific paths meant instead; if the user really wants this, "
                    "they have to run it themselves."
                )
    return None


def git_subcommand(args: list[Word], cwd: str) -> tuple[str, list[Word], str]:
    """(subcommand, its arguments, the directory git runs in)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        option = args[i].split("=", 1)[0]
        if option == "-C" and i + 1 < len(args):
            cwd = os.path.normpath(Path(cwd) / args[i + 1])
        if option in GIT_OPTS_WITH_ARG and "=" not in args[i]:
            i += 1
        i += 1
    if i >= len(args):
        return "", [], cwd
    return args[i], args[i + 1 :], cwd


def default_branches(cwd: str, remote: str) -> set[str]:
    branches = set(DEFAULT_BRANCHES)
    head = git_output(cwd, "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD")
    if head and "/" in head:
        branches.add(head.split("/", 1)[1])
    return branches


def check_push(args: list[Word], cwd: str) -> str | None:
    force, everything, positional = False, False, []
    i = 0
    while i < len(args):
        word = args[i]
        option = word.split("=", 1)[0]
        if option in FORCE_PUSH or "f" in short_flags(word):
            force = True
        elif option in {"--all", "--mirror", "--branches"}:
            everything = True
        elif option in PUSH_OPTS_WITH_ARG and "=" not in word:
            i += 1
        elif not word.startswith("-"):
            positional.append(word)
        i += 1
    remote = positional[0] if positional else "origin"
    refspecs = positional[1:]
    force = force or any(spec.startswith("+") for spec in refspecs)
    if not force:
        return None
    defaults = default_branches(cwd, remote)
    if everything:
        pushed = set(defaults)
    elif refspecs:
        pushed = {destination(spec, cwd) for spec in refspecs}
    else:
        pushed = {git_output(cwd, "rev-parse", "--abbrev-ref", "HEAD") or ""}
    hit = sorted(pushed & defaults)
    if not hit:
        return None
    return (
        f"force-pushing rewrites `{hit[0]}`, the default branch, for everyone who has it. "
        "Push to a new branch and open a pull request instead; "
        "if the user really wants this, they have to run it themselves."
    )


def destination(refspec: str, cwd: str) -> str:
    spec = refspec.lstrip("+")
    dst = spec.split(":", 1)[1] if ":" in spec else spec
    if dst in {"HEAD", "@"}:
        dst = git_output(cwd, "rev-parse", "--abbrev-ref", "HEAD") or dst
    return dst.removeprefix("refs/heads/")


def check_git(args: list[Word], cwd: str) -> str | None:
    sub, rest, cwd = git_subcommand(args, cwd)
    if sub == "push":
        return check_push(rest, cwd)
    if sub == "reset" and "--hard" in rest:
        return (
            "`git reset --hard` discards uncommitted changes, which git cannot restore. "
            "Use `git reset --keep <commit>`: it moves the branch the same way and refuses "
            "to overwrite local changes. Commit or `git stash` them first if they must go."
        )
    if sub == "clean":
        flags = "".join(short_flags(w) for w in rest)
        forced = "f" in flags or "--force" in rest
        dry_run = "n" in flags or "--dry-run" in rest
        if forced and not dry_run:
            return (
                "`git clean -f` deletes untracked files, which git has no copy of. "
                "Run `git clean -n` with the same options to list them, "
                "then remove the specific paths that should go."
            )
    return None


def check_command(text: str, ctx: Context, depth: int = 0) -> str | None:
    cwd = ctx.cwd
    for segment in segments(text, ctx.home):
        words = strip_prefixes(segment)
        if not words:
            continue
        program, args = PurePosixPath(words[0]).name, words[1:]
        if program == "cd":
            target = next((w for w in args if not w.startswith("-")), ctx.home)
            cwd = os.path.normpath(Path(cwd) / target)
            continue
        if program in {"sh", "bash", "zsh", "dash"} and depth < MAX_NESTING:
            script = next(
                (args[i + 1] for i, w in enumerate(args[:-1]) if w.startswith("-") and "c" in w),
                None,
            )
            if script and (found := check_command(script, Context(cwd, ctx.home), depth + 1)):
                return found
            continue
        if program == "rm":
            found = check_rm(args, cwd, ctx)
        elif program == "git":
            found = check_git(args, cwd)
        else:
            found = None
        if found:
            return found
    return None


def command_text(args: dict) -> str:
    command = args.get("command")
    if isinstance(command, list):
        parts = [str(part) for part in command]
        if len(parts) > 2 and parts[1] in {"-c", "-lc"}:  # noqa: PLR2004 (argv shape)
            return parts[2]
        return " ".join(parts)
    return command if isinstance(command, str) else ""


def main() -> int:
    if switched_off(NAME):
        return 0
    payload = read_payload()
    name, args, native_cli = tool_call(payload)
    if name and name.lower() not in SHELL_TOOLS:
        return 0
    text = command_text(args)
    if not text:
        return 0
    cwd = str(payload.get("cwd") or Path.cwd())
    home = str(Path.home())
    found = check_command(text, Context(cwd, home))
    if not found:
        return 0
    reason = f"[llmctl {NAME}] Blocked: {found} (Switch-off: LLMCTL_HOOKS_OFF={NAME}.)"
    return deny(reason, native_cli)


if __name__ == "__main__":
    sys.exit(main())
