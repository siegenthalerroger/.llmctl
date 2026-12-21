"""The one place the tooling starts another program.

Every command runs to completion with its output captured, and the exit code is
the caller's to read: what a failed `git`, `apm` or `uv` means differs per
caller, so each raises its own error (`workspace.git`, `pack_run.run`) or
reports the output as it is.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypeAlias

__all__ = ["BytesResult", "TextResult", "apm", "run_bytes", "run_text"]

TextResult: TypeAlias = "subprocess.CompletedProcess[str]"
BytesResult: TypeAlias = "subprocess.CompletedProcess[bytes]"


def run_text(
    args: Sequence[str],
    cwd: Path | str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> TextResult:
    """Run `args` and capture its output as text, read as UTF-8 whatever the locale.

    errors="replace": these tools emit box-drawing and arrows, which the
    Windows console codepage cannot decode. A caller must not die on output it
    only prints.
    """
    return subprocess.run(
        list(args),
        cwd=None if cwd is None else str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def run_bytes(args: Sequence[str], cwd: Path | str, *, capture: bool = True) -> BytesResult:
    """Run `args` and capture its output undecoded, for a caller that needs the exact bytes.

    `capture=False` leaves the command's streams attached to the terminal.
    """
    return subprocess.run(list(args), cwd=str(cwd), capture_output=capture, check=False)


def apm(args: Sequence[str], cwd: Path | str) -> TextResult:
    """`apm <args>` in `cwd`."""
    return run_text(["apm", *args], cwd)
