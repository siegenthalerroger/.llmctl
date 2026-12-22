"""The failure every step of a pack raises, and the commands that can cause it."""

from __future__ import annotations

import json
from pathlib import Path

from . import proc
from .errors import LlmctlError

__all__ = [
    "PackError",
    "pack_json",
    "run",
]


class PackError(LlmctlError):
    """A pack that cannot go on, or a marketplace it must not write."""


def run(args: list[str], cwd: Path | str) -> proc.TextResult:
    """Run a command a pack cannot go on without; PackError, with its output, when it fails."""
    result = proc.run_text(args, cwd)
    if result.returncode != 0:
        command = " ".join(args)
        raise PackError(
            f"{command} failed in {cwd} (exit {result.returncode})\n{result.stdout}{result.stderr}"
        )
    return result


def pack_json(args: list[str], cwd: Path | str) -> dict:
    """`apm pack --json ...`, parsed. Logs go to stderr, so stdout is the payload."""
    result = proc.apm(["pack", "--json", *args], cwd)
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        command = " ".join(args)
        output = (result.stdout + result.stderr)[-600:]
        raise PackError(
            f"apm pack --json {command} produced no JSON in {cwd} "
            f"(exit {result.returncode})\n{output}"
        ) from exc
