"""Copilot's own files in a bundle: its rules, and its hooks from the Claude hooks file."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llmctl.bundle.manifest import write_json
from llmctl.core.errors import LayoutError
from llmctl.core.markdown_links import write_relinked_copy

from .names import COPILOT_NAMESPACE

__all__ = [
    "copilot_hooks",
    "copy_copilot_rules",
    "declared_hooks",
    "write_copilot_hooks",
]


def copy_copilot_rules(bundle_dir: Path) -> None:
    """Copy `instructions/` to `com.github.copilot/rules/`, where Copilot reads plugin rules.

    Copilot CLI 1.0.117 did not load rules from a plugin when probed, though
    its reference documents the location; they are shipped there regardless,
    so they work the day it does. Prompts reach Copilot as the user-invoked
    skills `write_prompt_skills` writes, not from here.
    """
    source_dir = bundle_dir / "instructions"
    target_dir = bundle_dir / COPILOT_NAMESPACE / "rules"
    if not source_dir.is_dir():
        return
    target_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(source_dir.glob("*.md")):
        write_relinked_copy(
            path.read_text(encoding="utf-8"),
            source_dir=source_dir,
            target=target_dir / path.name,
            rewrites_links=True,
        )


def copilot_hooks(claude_hooks: Mapping[str, Any]) -> dict[str, Any]:
    """APM's packed Claude-format hooks.json in Copilot CLI's own hook format.

    ```text
    Claude (APM hooks.json)           -> Copilot (com.github.copilot/hooks/hooks.json)
    hooks.<Event>[group].hooks[hook]  -> {"version": 1, "hooks": {<name>: [entry, ...]}}
    group without matcher             -> <name> = camelCase(<Event>)
    group with matcher                -> <name> = <Event>, entry.matcher
    hook.command                      -> entry.bash, with ${CLAUDE_PLUGIN_ROOT} replaced
                                         by ${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}
    hook.timeout                      -> entry.timeoutSec
    hook.onFailure                    -> dropped: Copilot has no failure policy
    hook.type other than "command"    -> LayoutError
    hook without a command            -> LayoutError
    ```

    Under the Agent Plugins schema Copilot reads plugin hooks only from this
    path; the root file is no longer read. A camelCase event name gets
    Copilot's own payload, which has no `hook_event_name`: that is how the hook
    scripts tell Copilot apart from Claude and Codex. Copilot applies Claude's
    matcher semantics to a PascalCase name, so an event with a matcher keeps
    it. `PLUGIN_ROOT` is the variable the Agent Plugins spec defines.

    `onFailure` has no Copilot field (hooks reference, github/docs main of
    2026-12-14): a `preToolUse` command hook that crashes or exits non-zero
    already denies, and a timeout is fail-open on every event, unconditionally.
    """
    events: dict[str, list[dict[str, Any]]] = {}
    for event, groups in (claude_hooks.get("hooks") or {}).items():
        for group in groups or []:
            matcher = group.get("matcher")
            copilot_event = event if matcher else event[:1].lower() + event[1:]
            for hook in group.get("hooks") or []:
                if hook.get("type") != "command":
                    raise LayoutError(
                        f"hook type {hook.get('type')!r} on {event} has no Copilot equivalent"
                    )
                if not hook.get("command"):
                    raise LayoutError(f"a command hook on {event} has no `command`")
                command = str(hook["command"]).replace(
                    "${CLAUDE_PLUGIN_ROOT}", "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}"
                )
                entry: dict[str, Any] = {"type": "command", "bash": command}
                if matcher:
                    entry["matcher"] = matcher
                if "timeout" in hook:
                    entry["timeoutSec"] = hook["timeout"]
                events.setdefault(copilot_event, []).append(entry)
    return {"version": 1, "hooks": events}


def declared_hooks(bundle_dir: Path, base: Mapping[str, Any]) -> Path | None:
    """The hooks file the Claude manifest `base` declares, or None when it declares none.

    APM declares packed hooks as one path inside the bundle. An inline object or
    a list of paths, which Claude Code also accepts, is refused rather than
    left out of the other harnesses' copies unnoticed.
    """
    declared = base.get("hooks")
    if declared is None:
        return None
    if not isinstance(declared, str):
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest declares hooks as "
            f"{type(declared).__name__}; only a path to a hooks file can be carried to "
            "the other harnesses"
        )
    source = (bundle_dir / declared).resolve()
    if not source.is_relative_to(bundle_dir.resolve()):
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest's hooks {declared} are outside the bundle"
        )
    if not source.is_file():
        raise LayoutError(
            f"{bundle_dir.name}: the Claude manifest declares missing hooks {declared}"
        )
    return source


def write_copilot_hooks(bundle_dir: Path, base: Mapping[str, Any]) -> None:
    """Write the hooks the Claude manifest `base` declares where Copilot reads them."""
    source = declared_hooks(bundle_dir, base)
    if source is None:
        return
    with source.open(encoding="utf-8") as handle:
        hooks = copilot_hooks(json.load(handle))
    write_json(bundle_dir / COPILOT_NAMESPACE / "hooks" / "hooks.json", hooks)
