"""SessionStart hook: add always-on instructions to the session context.

Usage: always-on-instructions.py <instruction file>...

An instruction file without `applyTo` has its body added as session context.
One with `applyTo` is path-scoped, which no plugin host can carry, so under a
plugin its `description` is added instead, as one line of an index; under
`apm install` the harness loads it natively and the index is left out. The
files are named in the hook command rather than discovered, because that is
what makes `apm install` copy them next to this script and rewrite their paths.
A new instruction therefore needs adding to the command in
`always-on-instructions.hook.json`.

Where it runs:

- Claude Code via `apm install`: silent, because APM already deploys the files
  as rules.
- Codex via `apm install`: injects once the hook is trusted in `/hooks`. APM
  writes no AGENTS.md there without `apm compile`.
- Copilot CLI via `apm install`: injects, since Copilot does not auto-apply an
  instruction without `applyTo`.
- Claude Code via a plugin: injects (checked on 2.1.346 with the 2026.12.1
  bundle). A bundle keeps the files under `instructions/`, so a path that does
  not resolve is looked up there under the plugin root.
- Copilot CLI via a plugin: the bundle declares the hook in its own format
  under `com.github.copilot/hooks/`; not yet checked in a live session.
- Codex via a plugin: injects once trusted in `/hooks` (checked on 0.177.4
  with the layout-2 bundle; a layout-1 bundle exposed no hook). The bundle's
  root manifest declares it under `extensions.com.openai.hooks`, the only
  place Codex reads it from there. Any change to the plugin's files marks it
  modified and stops it until trusted again.
- Pi via the marketplace package: the package's extension puts the always-on
  bodies in the system prompt itself and runs this hook with
  `LLMCTL_HARNESS=pi`, so here only the path-scoped index is added; this
  script is the index's one source on every harness.
- claude.ai, ChatGPT and cloud agents run no hooks; the marketplace's
  ALWAYS_ON_INSTRUCTIONS.md covers them.

Claude Code and Codex read `hookSpecificOutput.additionalContext`; Copilot CLI
reads a top-level `additionalContext`. The stdin payload tells them apart:
only the first two send `hook_event_name`.
"""

from __future__ import annotations

import json
import os
import sys
from itertools import pairwise
from pathlib import Path


INDEX_HEADING = "Path-scoped instructions, each in force only for the work it names:"


def split(text: str) -> tuple[list[str], str] | None:
    """The frontmatter lines and body of an instruction file, or None if unreadable."""
    if not text.startswith("---\n"):
        return [], text
    front, sep, body = text[4:].partition("\n---\n")
    return (front.splitlines(), body) if sep else None


def body_if_always_on(text: str) -> str | None:
    """The body of an instruction file without `applyTo`, else None."""
    parts = split(text)
    if parts is None or any(line.startswith("applyTo:") for line in parts[0]):
        return None
    return parts[1].strip() or None


def index_line(text: str) -> str | None:
    """The `description` of an instruction file with `applyTo`, as an index line, else None."""
    parts = split(text)
    if parts is None or not any(line.startswith("applyTo:") for line in parts[0]):
        return None
    for line in parts[0]:
        if line.startswith("description:"):
            value = line.removeprefix("description:").strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return f"- {value}" if value else None
    return None


def under_plugin() -> bool:
    """True when a plugin host runs the hook; each exports its plugin root."""
    return bool(os.environ.get("PLUGIN_ROOT") or os.environ.get("CLAUDE_PLUGIN_ROOT"))


def resolve(path: str) -> Path | None:
    """The file itself, or its copy under a plugin bundle's instructions/."""
    candidate = Path(path)
    if candidate.is_file():
        return candidate
    root = os.environ.get("PLUGIN_ROOT") or os.environ.get("CLAUDE_PLUGIN_ROOT")
    if root and (bundled := Path(root) / "instructions" / candidate.name).is_file():
        return bundled
    return None


def deployed_as_claude_settings_hook() -> bool:
    """True for the copy `apm install` puts under .claude/hooks/."""
    parts = Path(__file__).resolve().parts
    return any(a == ".claude" and b == "hooks" for a, b in pairwise(parts))


def read_payload() -> dict[str, object]:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def main(paths: list[str]) -> int:
    if deployed_as_claude_settings_hook():
        return 0
    texts = [f.read_text(encoding="utf-8") for p in paths if (f := resolve(p))]
    # Pi's extension injects the bodies already; the index comes only from here.
    bodies_elsewhere = os.environ.get("LLMCTL_HARNESS") == "pi"
    parts = [] if bodies_elsewhere else [b for t in texts if (b := body_if_always_on(t))]
    if under_plugin() and (index := [line for t in texts if (line := index_line(t))]):
        parts.append("\n".join([INDEX_HEADING, *index]))
    if not parts:
        return 0
    context = "\n\n".join(parts)
    if "hook_event_name" in read_payload():
        output: dict[str, object] = {
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}
        }
    else:
        output = {"additionalContext": context}
    json.dump(output, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
