"""Load and run the hook scripts that ship in packages/*/.apm/hooks/scripts/.

They are standalone files rather than modules of `llmctl`, because APM copies
each referenced script on its own into the harness's hook directory.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

from tests.support import ROOT


def script_path(package: str, name: str) -> Path:
    if package == "root":
        return ROOT / ".apm" / "hooks" / "scripts" / name
    return ROOT / "packages" / package / ".apm" / "hooks" / "scripts" / name


def load(package: str, name: str) -> ModuleType:
    path = script_path(package, name)
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(
    package: str,
    name: str,
    payload: dict | str,
    env: dict[str, str] | None = None,
    args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Run a hook script as a harness would: payload on stdin, answer on stdout/stderr."""
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(script_path(package, name)), *args],
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        timeout=30,
        check=False,
    )


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        capture_output=True,
        check=True,
    )
