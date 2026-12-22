"""The git pins a package manifest declares and the commits its lockfile resolved them to. Both are
keyed the way APM keys a dependency, so they compare directly."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from .errors import WorkspaceError

__all__ = [
    "OWNER_REPO",
    "SHA_RE",
    "diff_pins",
    "label",
    "locked_of",
    "parse_pin",
    "pin_of",
    "pins_of",
    "read_lock",
]

SHA_RE = re.compile(r"^[0-9a-f]{40}$")

# How many path segments an `owner/repo` prefix takes, before any subpath.
OWNER_REPO = 2


def parse_pin(spec: str) -> tuple[tuple[str, str], str]:
    """`[host/]owner/repo[/subpath]#ref` -> ((owner/repo lowercased, subpath), ref).

    The key mirrors how APM identifies a dependency in the lockfile (`repo_url`
    plus `virtual_path`), so the two compare directly. Case is folded because
    APM lowercases `repo_url`.
    """
    location, _, ref = spec.partition("#")
    segments = [s for s in location.strip().split("/") if s]
    if segments and "." in segments[0]:
        segments = segments[1:]  # a leading host such as github.com
    if len(segments) < OWNER_REPO:
        raise WorkspaceError(f"not an owner/repo dependency: {spec!r}")
    repo = "/".join(segments[:2]).lower()
    subpath = "/".join(segments[2:])
    return (repo, subpath), ref.strip()


def label(key: tuple[str, str]) -> str:
    """`owner/repo` or `owner/repo/subpath`, for a message about one pin."""
    return "{}{}".format(key[0], "/" + key[1] if key[1] else "")


def pin_of(dep: object) -> tuple[tuple[str, str], str]:
    """One `dependencies.apm` entry -> its lockfile key and ref.

    The string form is `[host/]owner/repo[/subpath]#ref`. The object form spells
    the same pin out as `git:` (`[host/]owner/repo`), an optional `path:` and
    `ref:`, and is the one a dependency needs once it carries more than a
    location -- a `skills:` selection, say. Only shorthand `git:` values are
    read: a URL would key differently from the lockfile, so it is refused.
    """
    if isinstance(dep, str):
        return parse_pin(dep)
    if isinstance(dep, Mapping):
        location = dep.get("git")
        if isinstance(location, str) and "://" not in location and not location.startswith("git@"):
            path = str(dep.get("path") or "").strip("/")
            spec = "/".join(part for part in (location.strip("/"), path) if part)
            return parse_pin("{}#{}".format(spec, dep.get("ref") or ""))
    raise WorkspaceError(f"unsupported dependency form: {dep!r}")


def pins_of(manifest: dict) -> dict[tuple[str, str], str]:
    """The git dependencies a package manifest declares, keyed like the lockfile."""
    deps = (manifest.get("dependencies") or {}).get("apm") or []
    return dict(pin_of(dep) for dep in deps)


def locked_of(lock: dict) -> dict[tuple[str, str], str]:
    """Every git dependency a lockfile resolved, keyed like `pins_of`."""
    locked = {}
    for dep in (lock or {}).get("dependencies") or []:
        if dep.get("source") == "local" or dep.get("local_path"):
            continue
        if not dep.get("repo_url"):
            continue
        key = (str(dep["repo_url"]).lower(), str(dep.get("virtual_path") or ""))
        locked[key] = str(dep.get("resolved_commit") or "")
    return locked


def read_lock(path: Path) -> Any | None:
    """A lockfile as plain data, or None when absent."""
    if not Path(path).is_file():
        return None
    with Path(path).open(encoding="utf-8") as handle:
        return YAML(typ="safe").load(handle)


def diff_pins(
    before: dict[tuple[str, str], str],
    after: dict[tuple[str, str], str],
    gone: str = "%s is gone",
    new: str = "%s appeared",
    moved: str = "%s %s -> %s",
) -> list[str]:
    """How two `{key: sha}` maps differ, one message per difference.

    Both callers compare the same two things by the same key -- a manifest's
    pins against a lockfile's resolved commits, or a lockfile against itself
    across an install -- and only the wording differs.
    """
    problems = []
    for key in sorted(set(before) | set(after)):
        if key not in after:
            problems.append(gone % label(key))
        elif key not in before:
            problems.append(new % label(key))
        elif before[key].lower() != after[key].lower():
            problems.append(moved % (label(key), before[key][:12], after[key][:12]))
    return problems
