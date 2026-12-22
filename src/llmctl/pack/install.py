"""Materialise a scratch export's dependencies, prove they are the committed
ones, and scan what arrived before it is packed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from llmctl.core import proc, yaml_io
from llmctl.core.cli_options import Log
from llmctl.core.errors import PackError, WorkspaceError
from llmctl.core.pins import SHA_RE, diff_pins, locked_of, pins_of, read_lock

from .run import run

__all__ = [
    "FALSE_SUBSET",
    "SUBSET_CHECK",
    "audit_export",
    "audit_failures",
    "install_reproducibly",
]


def install_reproducibly(export: Path, name: str) -> None:
    """Materialise a scratch export's dependencies and prove they are the
    committed ones.

    Explicitly `--no-frozen`: a plain `apm install` runs frozen by itself
    whenever `CI` is set and a lockfile exists. Frozen would not be wrong in
    principle -- it refuses a manifest commit that differs from the locked one
    -- but it also refuses any lockfile that differs from what the running APM
    would write, which a lockfile committed by an older APM does until
    `meta-update-repo` refreshes it.

    What makes the build reproducible is this: every pin is a full commit SHA,
    so a plain install cannot resolve anything new, and the lockfile's resolved
    commits are compared before and after. If installing moved any of them, the
    pack stops -- that is a lockfile someone has to refresh deliberately,
    through update.py, not something a release quietly absorbs.
    """
    try:
        pins = pins_of(yaml_io.read_yaml(export / "apm.yml"))
    except WorkspaceError as exc:
        raise PackError(f"{name}: {exc}") from exc
    floating = sorted(spec for spec in pins.values() if not SHA_RE.match(spec))
    if floating:
        raise PackError(
            "{}: every dependency must be pinned to a full commit SHA "
            "before it can be packed reproducibly; found {}".format(name, ", ".join(floating))
        )

    before = locked_of(read_lock(export / "apm.lock.yaml") or {})
    run(["apm", "install", "--no-frozen", "--target", "claude"], export)
    after = locked_of(read_lock(export / "apm.lock.yaml") or {})

    moved = diff_pins(before, after)
    if moved:
        raise PackError(
            "{}: installing moved what the committed lockfile records "
            "({}). Refresh packages/*/apm.lock.yaml deliberately -- a "
            "release never absorbs an unreviewed upstream".format(name, "; ".join(moved))
        )


# APM 0.39.2 through 1.0.0 audit a `skills: ["*"]` selection on a package whose SKILL.md sits
# at its repository root (blader/humanizer) as if the package held no skill, so
# `skill-subset-consistency` fails although install deployed that one skill:
# install treats such a package as a single skill and ignores the selection,
# while audit reads the same "nothing to select" answer as "nothing present".
# Issue #95 tracks it (re-checked on 1.0.0); delete this tolerance once APM fixes it.
SUBSET_CHECK = "skill-subset-consistency"

FALSE_SUBSET = re.compile(
    r"(?P<repo>\S+): recorded skill subset path\(s\) not found in package tree: \*"
)


def audit_failures(report: dict, export: Path) -> tuple[list[str], list[str]]:
    """Split a JSON audit report's failures into real ones and the known false positive.

    A `skill-subset-consistency` detail is tolerated only when it names a `*`
    selection, the export's lockfile records exactly that selection for the
    package, and the materialised package has its SKILL.md at the root. Every
    other failing check, and every other detail of that one, is real.
    """
    lock = read_lock(export / "apm.lock.yaml") or {}
    star = {
        str(dep["repo_url"]).lower()
        for dep in lock.get("dependencies") or []
        if dep.get("repo_url") and list(dep.get("skill_subset") or []) == ["*"]
    }
    failures: list[str] = []
    tolerated: list[str] = []
    for check in report.get("checks") or []:
        if check.get("passed"):
            continue
        name = str(check.get("name"))
        details = [str(d) for d in check.get("details") or []] or [str(check.get("message"))]
        for detail in details:
            match = FALSE_SUBSET.fullmatch(detail) if name == SUBSET_CHECK else None
            repo = match["repo"].lower() if match else ""
            if repo in star and (export / "apm_modules" / repo / "SKILL.md").is_file():
                tolerated.append(detail)
            else:
                failures.append(f"{name}: {detail}")
    return failures, tolerated


def audit_export(export: Path, name: str, log: Log) -> None:
    """Scan the materialised upstream content before it is packed.

    A pin fixes which content arrives, not what it does, and this content ships
    to plugin hosts. `apm audit --ci` reads the deployed files for critical
    hidden Unicode -- tag characters and bidi overrides, invisible to a reviewer
    and not to a tokenizer -- and for drift from the lockfile's hashes. It runs
    with `--no-fail-fast`, so a tolerated false positive (see `audit_failures`)
    never hides a check that would otherwise not have run.
    """
    result = proc.apm(
        ["audit", "--ci", "--no-policy", "--no-fail-fast", "--format", "json"], export
    )
    output = (result.stdout + result.stderr).strip()[-500:]
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise PackError(f"{name}: apm audit gave no JSON report:\n{output}") from exc
    if not isinstance(report, dict):
        raise PackError(f"{name}: apm audit gave no JSON report:\n{output}")
    failures, tolerated = audit_failures(report, export)
    if failures or (result.returncode != 0 and not tolerated):
        raise PackError(
            "{}: apm audit rejected the materialised content:\n{}".format(
                name, "\n".join(failures[:6]) or output
            )
        )
    for detail in tolerated:
        log(f"       audit: tolerated APM false positive (issue #95): {detail}")
    log("       audit: clean")
