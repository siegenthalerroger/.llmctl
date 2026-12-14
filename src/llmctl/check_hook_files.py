"""Check that the always-on hook names exactly the instruction files baseline carries.

The packer discovers a bundle's instructions as `instructions/*.instructions.md`
and treats each one without `applyTo` as always-on (`always_on_text` in
pack_marketplace.py). The SessionStart hook cannot discover: its files are named
in the command, so `apm install` copies them and rewrites their paths. An
instruction added without editing the command is never loaded where the hook
carries it, and nothing says so.

The hook also names the path-scoped files, on purpose: it adds their `description`
as the index line. So the set to match is every instruction file the packer
discovers in baseline, not only the ones without `applyTo`. Other packages' always-on
instructions are not the hook's; each bundle's own discovery and the Pi extension carry them.

check.py imports `check()` for its `hook-files` gate.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

HOOK = Path("packages/baseline/.apm/hooks/always-on-instructions.hook.json")
INSTRUCTIONS = Path("packages/baseline/.apm/instructions")
SUFFIX = ".instructions.md"


def hook_files(hook: Path) -> list[str]:
    """The instruction file names in the hook's command(s), in order."""
    data = json.loads(hook.read_text(encoding="utf-8"))
    names: list[str] = []
    for entries in (data.get("hooks") or {}).values():
        for entry in entries:
            for spec in entry.get("hooks", []):
                names += [
                    Path(arg).name
                    for arg in shlex.split(spec.get("command", ""))
                    if arg.endswith(SUFFIX)
                ]
    return names


def check(repo: Path) -> list[tuple[str, str]]:
    """`(file, message)` for each disagreement; empty when the sets agree."""
    hook = repo / HOOK
    if not hook.is_file():
        return []
    listed = hook_files(hook)
    discovered = {f.name for f in (repo / INSTRUCTIONS).glob(f"*{SUFFIX}")}
    errors: list[tuple[str, str]] = []
    for name in sorted(discovered - set(listed)):
        errors.append((str(HOOK), f"does not name {name}, which the packer discovers"))
    for name in sorted(set(listed) - discovered):
        errors.append((str(HOOK), f"names {name}, which {INSTRUCTIONS} does not contain"))
    for name in sorted({n for n in listed if listed.count(n) > 1}):
        errors.append((str(HOOK), f"names {name} more than once"))
    return errors
