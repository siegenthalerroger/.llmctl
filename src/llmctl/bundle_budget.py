"""How much each packed bundle puts in every session's context, before any skill runs.

Two surfaces, measured in characters on the packed bundle, upstream skills included:

- discovery: each skill's listing entry -- `name`, `description` and, where set,
  `when_to_use` -- summed. meta-steering's house target for all active skills
  together is 8,000 characters.
- always-on: the instruction text every session carries, as `pi_delivery_expected`
  lists it: each always-on body, plus the path-scoped index lines baseline's
  SessionStart hook adds. No character target exists for it.

A report and a warning, never a failure (TODO 4w): whether it becomes a gate
waits for the real numbers.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import frontmatter

from . import pack_marketplace

__all__ = ["COMMON", "TARGET", "Size", "combinations", "measure", "report", "table", "warnings"]

TARGET = 8_000

# Installed together in the common case, beside one domain package.
COMMON = ("llmctl-baseline", "llmctl-workflow")


@dataclass(frozen=True, slots=True, kw_only=True)
class Size:
    name: str
    skills: int
    discovery: int
    always_on: int


def listing_entry(skill_md: Path) -> int:
    """Characters one skill adds to the discovery listing."""
    meta = frontmatter.loads(skill_md.read_text(encoding="utf-8")).metadata
    name = str(meta.get("name") or skill_md.parent.name)
    fields = [meta.get("description"), meta.get("when_to_use")]
    return len(name) + sum(len(str(f).strip()) for f in fields if f)


def measure(bundle_dir: Path) -> Size:
    """One packed bundle's sizes, named by its plugin.json `name`."""
    name = json.loads((bundle_dir / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))[
        "name"
    ]
    skills = sorted((bundle_dir / "skills").glob("*/SKILL.md"))
    return Size(
        name=name,
        skills=len(skills),
        discovery=sum(listing_entry(s) for s in skills),
        always_on=sum(len(t) for t in pack_marketplace.pi_delivery_expected(bundle_dir)),
    )


def combinations(sizes: Sequence[Size], common: Sequence[str] = COMMON) -> list[Size]:
    """`common` plus each other bundle, summed; none when a common bundle is missing."""
    by_name = {s.name: s for s in sizes}
    if not all(n in by_name for n in common):
        return []
    base = [by_name[n] for n in common]
    return [
        Size(
            name=" + ".join(_short(m.name) for m in [*base, other]),
            skills=sum(m.skills for m in [*base, other]),
            discovery=sum(m.discovery for m in [*base, other]),
            always_on=sum(m.always_on for m in [*base, other]),
        )
        for other in sizes
        if other.name not in common
    ]


def _short(name: str) -> str:
    return name.removeprefix("llmctl-")


def table(rows: Sequence[Size], target: int = TARGET) -> str:
    """A Markdown table, one row per bundle or combination, over-target rows marked."""
    lines = [
        "| Bundle | Skills | Discovery (chars) | Always-on (chars) |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in rows:
        mark = " ⚠" if row.discovery > target else ""
        lines.append(
            f"| {_short(row.name)} | {row.skills} | {row.discovery:,}{mark} | {row.always_on:,} |"
        )
    return "\n".join(lines)


def warnings(rows: Sequence[Size], target: int = TARGET) -> list[str]:
    return [
        f"{_short(r.name)}: skill discovery is {r.discovery:,} characters, "
        f"over the {target:,}-character house target"
        for r in rows
        if r.discovery > target
    ]


def report(plugins: Path) -> tuple[str, list[str]]:
    """The table and the over-target warnings for every bundle under `plugins`."""
    sizes = [
        measure(b)
        for b in sorted(plugins.iterdir())
        if (b / ".claude-plugin" / "plugin.json").is_file()
    ]
    rows = [*sizes, *combinations(sizes)]
    return table(rows), warnings(rows)
