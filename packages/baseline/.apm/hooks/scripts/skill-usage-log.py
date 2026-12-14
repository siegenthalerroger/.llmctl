"""PostToolUse (Skill) and UserPromptExpansion hook: log one line per skill use, opt-in.

Off unless the log file already exists. To turn it on:

    mkdir -p ~/.local/state/llmctl && touch ~/.local/state/llmctl/skill-usage.jsonl

and delete the file to turn it off. `LLMCTL_SKILL_LOG` names another file; that
file has to exist too. `XDG_STATE_HOME` moves the default the usual way.

Each line is {"ts", "skill", "plugin", "session", "via"}: the UTC time, the
skill or command name, the plugin that ships it (null for a personal or
project skill), the harness's session id, and "model" when the agent called
the Skill tool or "user" when someone typed the slash command. Nothing from
the prompt, the arguments or any file is recorded, and the file stays on this
machine; the baseline install-doctor skill reads it back
(`doctor.py --usage`).

Where it runs: Claude Code, from the plugin or `apm install`. Codex loads the
bundle's hooks once trusted, but no Codex tool is named `Skill` and Codex has no
UserPromptExpansion event, so it never fires there. Copilot CLI names its tool
`skill`, which the matcher does not match, and has no UserPromptExpansion event.
Neither gets a log, rather than a guessed one.

Always exits 0 and prints nothing: logging must never change what the session does.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path


def log_path() -> Path:
    override = os.environ.get("LLMCTL_SKILL_LOG")
    if override:
        return Path(override).expanduser()
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "llmctl" / "skill-usage.jsonl"


def record(payload: dict) -> dict | None:
    """The log line for one hook payload, or None when it is not a skill or command use."""
    event = payload.get("hook_event_name")
    if event == "PostToolUse" and payload.get("tool_name") == "Skill":
        name, via = (payload.get("tool_input") or {}).get("skill"), "model"
    elif event == "UserPromptExpansion" and payload.get("expansion_type") == "slash_command":
        name, via = payload.get("command_name"), "user"
    else:
        return None
    if not isinstance(name, str) or not name:
        return None
    plugin, _, skill = name.rpartition(":")
    return {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "skill": skill,
        "plugin": plugin or None,
        "session": payload.get("session_id"),
        "via": via,
    }


def main() -> int:
    path = log_path()
    if not path.is_file():
        return 0
    try:
        line = record(json.load(sys.stdin))
        if line:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, separators=(",", ":")) + "\n")
    except (OSError, ValueError, AttributeError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
